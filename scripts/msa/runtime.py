import base64
import json
import os
import re
import secrets
import subprocess
import time
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit


class Runtime:
    def __init__(self, stack):
        self.stack = stack
        self.apps = {}
        self.logs = {}
        self.env = dict(os.environ, SERVER_ADDRESS='127.0.0.1')
        self.user = 'runner'
        self.password = secrets.token_hex(20)

    def start(self, name, port, *options):
        folder = Path(name)
        jar, = (folder / 'target').glob('*.jar')
        output = folder / 'startup.log'
        self.logs[name] = output
        # EgovSearch loads the 440 MB ONNX model during bean initialization.
        heap = '-Xmx2g' if name == 'EgovSearch' else '-Xmx320m'
        with output.open('wb') as log:
            process = subprocess.Popen(['java', heap, '-XX:ActiveProcessorCount=2', '-jar',
                                        str(jar.relative_to(folder)), f'--server.port={port}', *options],
                                       cwd=folder, env=self.env, stdout=log, stderr=subprocess.STDOUT)
        self.apps[name] = process
        self.stack.callback(self.stop, process)

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def diagnostics(self):
        for name, path in self.logs.items():
            log = path.read_text(errors='replace')
            errors = re.findall(r'\b[\w.]+(?:Error|Exception)\b', log)
            print(name, 'exit:', self.apps[name].poll(), 'started:', bool(re.search(r'Started \w+Application in', log)),
                  'errors:', sorted(set(errors))[:20])
            for pattern in (r'Could not resolve placeholder \'([\w.\-]+)\'', r'Failed to bind properties under \'([\w.\-]+)\'',
                            r'Unsupported class file major version (\d+)', r'No qualifying bean of type \'([\w.]+)\''):
                for value in set(re.findall(pattern, log)):
                    print(name, value)

    def wait(self, port, path, check, *, authenticated=False, html=False):
        headers = {'Accept': 'text/html' if html else 'application/json'}
        if authenticated:
            login = base64.b64encode(f'{self.user}:{self.password}'.encode()).decode()
            headers['Authorization'] = 'Basic ' + login
        end = time.monotonic() + 120
        while True:
            for name, process in self.apps.items():
                if process.poll() is not None:
                    raise RuntimeError(f'{name} exited before runtime checks finished')
            connection = HTTPConnection('127.0.0.1', port, timeout=8)
            try:
                connection.request('GET', path, headers=headers)
                response = connection.getresponse()
                status = response.status
                body = response.read()
                if status in (200, 302) and check(response, body):
                    return
                if status not in (200, 404, 502, 503):
                    raise RuntimeError(f'{port}{path}: unexpected status {status}')
            except (ConnectionError, TimeoutError):
                status = 'not ready'
            finally:
                connection.close()
            if time.monotonic() >= end:
                raise TimeoutError(f'{port}{path}: last status {status}')
            time.sleep(2)

    def health(self, port, authenticated=False):
        self.wait(port, '/actuator/health', lambda _, b: json.loads(b)['status'] == 'UP', authenticated=authenticated)

    def config(self, app, profile, prop, expected, *, authenticated=False):
        def loaded(response, body):
            data = json.loads(body)
            assert data['name'] == app and profile in data['profiles']
            sources = [p['source'] for p in data['propertySources'] if prop in p['source']]
            assert sources and sources[0][prop] == expected, f'{app}/{profile} did not supply {prop}'
            return True
        self.wait(8888, f'/{app}/{profile}', loaded, authenticated=authenticated)

    def registry(self, expected, *, authenticated=False):
        def registered(response, body):
            apps = json.loads(body)['applications']['application']
            actual = {(app['name'], int(instance['port']['$'])) for app in apps
                      for instance in app['instance'] if instance['status'] == 'UP'}
            return actual == expected
        self.wait(8761, '/eureka/apps', registered, authenticated=authenticated)

    def maven(self):
        self.env.update(CONFIG_SERVER_USERNAME=self.user, CONFIG_SERVER_PASSWORD=self.password,
                        DB_USERNAME='SA', DB_PASSWORD=secrets.token_hex(16), REDIS_HOST='127.0.0.1',
                        RABBITMQ_HOST='127.0.0.1', RABBITMQ_USERNAME=os.environ['RABBITMQ_DEFAULT_USER'],
                        RABBITMQ_PASSWORD=os.environ['RABBITMQ_DEFAULT_PASS'],
                        OPENSEARCH_HOST='127.0.0.1', OPENSEARCH_USERNAME=self.user,
                        OPENSEARCH_PASSWORD=secrets.token_hex(20),
                        JWT_ACCESS_SECRET=secrets.token_hex(32), JWT_REFRESH_SECRET=secrets.token_hex(32),
                        GATEWAY_INTERNAL_SECRET=secrets.token_hex(32),
                        EUREKA_URL='http://127.0.0.1:8761/eureka/', CONFIG_SERVER_URL='http://127.0.0.1:8888')
        self.start('EurekaServer', 8761)
        self.start('ConfigServer', 8888)
        self.health(8888, authenticated=True)
        self.config('GatewayServer', 'local', 'jpa.hibernate.ddl-auto', 'none', authenticated=True)
        self.registry(set())
        subprocess.run(['java', '-cp', os.environ['HSQL_JAR'], str(Path(__file__).with_name('CheckDatabase.java'))],
                       env=self.env, check=True)
        print('ConfigServer: native local profile and HSQL verified')
        services = {'EgovMain': 9101, 'EgovLogin': 9102, 'GatewayServer': 9000,
                    'EgovAuthor': 9103, 'EgovBoard': 9104, 'EgovCmmnCode': 9105,
                    'EgovLoginPolicy': 9106, 'EgovQuestionnaire': 9107, 'EgovSearch': 9108}
        search_config = (Path.home() / 'EgovSearch-Config/config/searchConfig.json').resolve(strict=True)
        for app, port in services.items():
            options = ['--eureka.instance.hostname=127.0.0.1', '--eureka.instance.ip-address=127.0.0.1']
            if app == 'EgovSearch':
                options.append(f'--app.search-config-path={search_config}')
            self.start(app, port, *options)
        self.registry({(name.upper(), port) for name, port in services.items()})
        print('EurekaServer: all nine clients registered UP on expected ports')
        for name, port in services.items():
            if name in ('EgovMain', 'EgovLogin', 'GatewayServer'):
                continue
            # Direct requests without the gateway must go to the forbidden page, not expose health JSON.
            self.wait(port, '/actuator/health', lambda r, _: r.status == 302 and
                      urlsplit(r.getheader('Location')).path == '/error/403.html')
            print(f'COMPONENT: {name} on {port} redirected to /error/403.html')
        search_log = self.logs['EgovSearch'].read_text()
        assert 'Failed to load search config' not in search_log and '설정 파일이 존재하지 않음' not in search_log
        assert 'Started EgovSearchApplication in' in search_log
        print('EgovSearch: started with packaged search configuration and external model')
        queues = json.loads(subprocess.check_output(['docker', 'exec', 'broker', 'rabbitmqctl', '-q',
                                                     'list_queues', 'name', 'consumers', '--formatter', 'json']))
        assert any(q['name'] == 'board-topic.search-service' and q['consumers'] == 1 for q in queues), queues
        print('RabbitMQ: board-topic.search-service has one consumer')
        for path, target in [('/', '/main/'), ('/main/', '/uat/uia/loginView')]:
            self.wait(9000, path, lambda r, _: r.status == 302 and urlsplit(r.getheader('Location')).path == target, html=True)
        self.wait(9000, '/uat/uia/loginView', lambda r, b: r.status == 200 and b'id="loginForm"' in b, html=True)
        chrome = ['google-chrome', '--headless', '--disable-gpu', '--lang=ko-KR', '--window-size=1440,1024']
        url = 'http://127.0.0.1:9000/'
        dom = subprocess.check_output([*chrome, '--dump-dom', url], timeout=60)
        assert b'id="loginForm"' in dom
        subprocess.run([*chrome, '--screenshot=landing.png', url], check=True, timeout=60)
        print('GatewayServer: / -> /main/ -> /uat/uia/loginView, Chrome rendered login form')


with ExitStack() as stack:
    runtime = Runtime(stack)
    try:
        runtime.maven()
    except Exception:
        runtime.diagnostics()
        raise
