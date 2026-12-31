import base64
import json
import os
import re
import secrets
import subprocess
import sys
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
        jars = folder / ('target' if name[0].isupper() else 'build/libs')
        jar, = jars.glob('*.jar')
        output = folder / 'startup.log'
        self.logs[name] = output
        # Spring AMQP 2.4 anonymous queues use queue_master_locator, rejected by RabbitMQ 4.4.
        # The bus broadcasts configuration changes, so each instance needs its own group.
        options = (*options, f'--spring.cloud.stream.bindings.springCloudBusInput.group={name}-{port}')
        with output.open('wb') as log:
            jvm = ['java', '-Xmx384m', '-XX:ActiveProcessorCount=2']
            if name == 'msa-user-service':
                jvm.append(f"-Djavax.net.ssl.trustStore={os.environ['RUNNER_TEMP']}/smtp/trust.jks")
            process = subprocess.Popen([*jvm, '-jar',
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
            if 'queue_master_locator' in log:
                print(name, 'deprecated RabbitMQ queue_master_locator rejected')
            for failure in set(re.findall(r'Caused by: ([\w.]+(?:Exception|Error))', log)):
                print(name, 'cause:', failure)
            print(name, 'exit:', self.apps[name].poll(), 'started:', bool(re.search(r'Started \w+Application in', log)),
                  'errors:', sorted(set(errors))[:20])
            for pattern in (r"Table '([\w.]+)' doesn't exist", r"Unknown column '([\w.]+)'", r"Column '([\w.]+)' cannot be null",
                            r'at ([\w.]+\(CheckReservation.java:\d+\))', r'SQL Error: ([0-9]+, SQLState: \w+)',
                            r'Could not resolve placeholder \'([\w.\-]+)\'', r'Failed to bind properties under \'([\w.\-]+)\'',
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
        for app, port in [('EgovMain', 9101), ('EgovLogin', 9102), ('GatewayServer', 9000)]:
            self.start(app, port, '--eureka.instance.hostname=127.0.0.1', '--eureka.instance.ip-address=127.0.0.1')
        self.registry({('EGOVMAIN', 9101), ('EGOVLOGIN', 9102), ('GATEWAYSERVER', 9000)})
        print('EurekaServer: EgovMain, EgovLogin, GatewayServer UP on expected ports')
        for path, target in [('/', '/main/'), ('/main/', '/uat/uia/loginView')]:
            self.wait(9000, path, lambda r, _: r.status == 302 and urlsplit(r.getheader('Location')).path == target, html=True)
        self.wait(9000, '/uat/uia/loginView', lambda r, b: r.status == 200 and b'id="loginForm"' in b, html=True)
        chrome = ['google-chrome', '--headless', '--disable-gpu', '--lang=ko-KR', '--window-size=1440,1024']
        url = 'http://127.0.0.1:9000/'
        dom = subprocess.check_output([*chrome, '--dump-dom', url], timeout=60)
        assert b'id="loginForm"' in dom
        subprocess.run([*chrome, '--screenshot=landing.png', url], check=True, timeout=60)
        print('GatewayServer: / -> /main/ -> /uat/uia/loginView, Chrome rendered login form')

    def gradle(self):
        self.env.update(SPRING_SECURITY_USER_NAME=self.user, SPRING_SECURITY_USER_PASSWORD=self.password,
                        SPRING_RABBITMQ_HOST='127.0.0.1', SPRING_RABBITMQ_USERNAME=os.environ['RABBITMQ_DEFAULT_USER'],
                        SPRING_RABBITMQ_PASSWORD=os.environ['RABBITMQ_DEFAULT_PASS'])
        self.start('msa-discovery', 8761)
        self.start('msa-config', 8888)
        self.registry(set(), authenticated=True)
        print('msa-discovery: authenticated Eureka API returned empty application list')
        self.health(8888)
        self.config('board-service', 'test', 'spring.datasource.driver-class-name', 'org.h2.Driver')
        self.config('board-service', 'default', 'spring.datasource.driver-class-name', 'com.mysql.cj.jdbc.Driver')
        connections = subprocess.check_output(['docker', 'exec', 'broker', 'rabbitmqctl', '-q',
                                               'list_connections', 'state'], text=True)
        assert 'running' in connections.splitlines(), 'No running RabbitMQ connection'
        print('msa-config: UP, RabbitMQ connected, board-service test and default configuration verified')

    def check_bus(self, expected):
        queues = json.loads(subprocess.check_output(['docker', 'exec', 'broker', 'rabbitmqctl', '-q',
                                                     'list_queues', 'name', 'consumers', '--formatter', 'json']))
        consumers = {q['name']: q['consumers'] for q in queues if q['name'].startswith('springCloudBus.')}
        groups = {f'springCloudBus.msa-{name.lower()}-{port}': 1 for name, port in expected}
        groups['springCloudBus.msa-config-8888'] = 1
        assert consumers == groups, consumers

    def portal(self):
        from portal import portal
        portal(self)

    def reservations(self):
        from reservations import seed, events, mysql

        seed()
        self.gradle()
        self.env.update(EUREKA_USERNAME=self.user, EUREKA_PASSWORD=self.password,
                        SPRING_PROFILES_ACTIVE='verify', SPRING_CLOUD_CONFIG_FAIL_FAST='true',
                        DB_USERNAME=os.environ['MYSQL_USER'], DB_PASSWORD=os.environ['MYSQL_PASSWORD'])
        expected = set()
        for port, kind in enumerate(['item', 'request', 'check'], 9110):
            name = f'reserve-{kind}-service'
            self.config(name, 'verify', 'egov.message', 'reservation-verify')
            self.start('msa-' + name, port, '--eureka.instance.hostname=127.0.0.1')
            expected.add((name.upper(), port))
        for name, port in sorted(expected):
            self.health(port)
            self.wait(port, '/actuator/health-info', lambda r, b: r.status == 200
                      and b'reservation-verify' in b and str(port).encode() in b, html=True)
            print('RESERVE:', name, port, 'health UP, verify profile')
        self.registry(expected, authenticated=True)
        print('RESERVE: all three services registered in Eureka')
        self.check_bus(expected)
        print('RESERVE: dedicated Spring Cloud Bus queues with one consumer each')
        events()

        log = Path('msa-reserve-check-service/readback.log')
        self.logs['readback'] = log
        with log.open('wb') as output:
            process = subprocess.Popen(['java', '-Xmx512m', '-XX:ActiveProcessorCount=2', '-cp',
                                        os.environ['CHECK_CLASSPATH'], 'CheckReservation', '--server.port=0',
                                        '--spring.cloud.stream.bindings.springCloudBusInput.group=reserve-readback'],
                                       env=self.env, cwd='msa-reserve-check-service', stdout=output, stderr=subprocess.STDOUT)
        self.apps['readback'] = process
        self.stack.callback(self.stop, process)
        result = process.wait(timeout=150)
        for line in log.read_text(errors='replace').splitlines():
            if line.startswith('RESERVE:') or 'java.lang.AssertionError:' in line:
                print(line)
        if result:
            raise RuntimeError('Reservation database check failed')
        assert mysql('SELECT reserve_id, reserve_status_id FROM reservation.reserve ORDER BY reserve_id') == 'first\tcancel\nlast\tapprove'
        print('RESERVE: MySQL independently confirmed cancelled and approved rows')


with ExitStack() as stack:
    runtime = Runtime(stack)
    try:
        {'maven': runtime.maven, 'gradle': runtime.gradle, 'reservations': runtime.reservations,
         'portal': runtime.portal}[sys.argv[1]]()
    except Exception:
        runtime.diagnostics()
        raise
