"""Migrate and exercise the v4.3.2 MSA Common Components release in a temporary directory.

Requires Python 3.11+, Maven, JDK 17 and local RabbitMQ and Redis services.
Use RABBITMQ_PORT and REDIS_PORT to override their default ports.
"""
import argparse
import base64
from contextlib import contextmanager, ExitStack
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile


CLOUD = {'4.1.4': '2025.1.6', '4.2.1': '2026.0.1'}
SHA256 = '759b6aa9276307e4034a863ea7fa6059d1278bc3ac67c0bf8b5316665e111b3d'
MAVEN = 'http://maven.apache.org/POM/4.0.0'
ET.register_namespace('', MAVEN)
NS = {'': MAVEN}


def element(parent, name, text=None):
    child = ET.SubElement(parent, f'{{{MAVEN}}}{name}')
    child.text = text
    return child


def migrate_pom(path, boot):
    tree = ET.parse(path)
    project = tree.getroot()
    parent = project.find('parent', NS)
    parent.find('groupId', NS).text = 'org.springframework.boot'
    parent.find('artifactId', NS).text = 'spring-boot-starter-parent'
    parent.find('version', NS).text = boot
    props = project.find('properties', NS)
    if props is None:
        props = element(project, 'properties')
    # Use Boot's managed HTTP components, Jakarta APIs and Java 17 toolchain.
    for prop in list(props):
        if prop.tag.split('}')[1] in ('httpclient5.version', 'httpcore5.version', 'jakarta.json-api.version', 'java.version'):
            props.remove(prop)
    element(props, 'java.version', '17')
    element(props, 'maven.compiler.release', '17')
    repos = project.find('repositories', NS)
    if repos is not None:
        central = ET.Element(f'{{{MAVEN}}}repository')
        element(central, 'id', 'central')
        element(central, 'url', 'https://repo.maven.apache.org/maven2/')
        repos.insert(0, central)

    # Replace Boot 2 / Java 8 overrides with the matching Spring Cloud release train.
    managed = project.find('dependencyManagement', NS)
    if managed is None:
        managed = element(project, 'dependencyManagement')
    managed.clear()
    bom = element(element(managed, 'dependencies'), 'dependency')
    element(bom, 'groupId', 'org.springframework.cloud')
    element(bom, 'artifactId', 'spring-cloud-dependencies')
    element(bom, 'version', CLOUD[boot])
    element(bom, 'type', 'pom')
    element(bom, 'scope', 'import')

    deps = project.find('dependencies', NS)
    for dep in list(deps):
        artifact = dep.find('artifactId', NS)
        name = artifact.text
        if name in ('javax.annotation-api', 'mockito-inline'):
            deps.remove(dep)  # Jakarta annotations and inline Mockito are now provided by the starters.
        elif name == 'hsqldb':
            dep.remove(dep.find('classifier', NS))
        elif name == 'spring-boot-starter-web':
            artifact.text = 'spring-boot-starter-webmvc'
        elif name == 'spring-cloud-starter-gateway':
            artifact.text = 'spring-cloud-starter-gateway-server-webflux'
        elif name == 'querydsl-jpa':
            element(dep, 'classifier', 'jakarta')
            element(dep, 'version', '${querydsl.version}')
        elif name.startswith('org.egovframe.'):
            if name.endswith('.spring.boot.starter'):
                artifact.text = 'egovframe-boot-starter-' + name.split('.')[2]
            else:
                artifact.text = name.removeprefix('org.').replace('.', '-')
            element(dep, 'version', '5.1.0')
            if name == 'org.egovframe.security.spring.boot.starter':
                # Security 7 split out the metadata API used by the eGov starter.
                access = element(deps, 'dependency')
                element(access, 'groupId', 'org.springframework.security')
                element(access, 'artifactId', 'spring-security-access')
        elif name == 'springdoc-openapi-ui':
            artifact.text = 'springdoc-openapi-starter-webmvc-ui'
            props.find('springdoc.version', NS).text = '3.3.1'
        elif name in ('httpclient5', 'httpcore5', 'httpcore5-h2', 'jakarta.json-api'):
            dep.remove(dep.find('version', NS))

    compiler = project.find("build/plugins/plugin[artifactId='maven-compiler-plugin']/configuration", NS)
    if compiler is not None:
        for processor in compiler.findall('annotationProcessorPaths/path', NS):
            group = processor.find('groupId', NS)
            if group.text == 'com.querydsl':
                processor.find('classifier', NS).text = 'jakarta'
                processor.find('version', NS).text = '${querydsl.version}'
            elif group.text.startswith('javax.'):
                group.text = group.text.replace('javax.', 'jakarta.')
                processor.find('artifactId', NS).text = group.text + '-api'
                processor.find('version', NS).text = '${' + group.text.replace('.', '-') + '.version}'
        compiler.remove(compiler.find('compilerArgs', NS))
    elif deps.find("dependency[artifactId='lombok']", NS) is not None:
        # Java 23+ needs an explicit processor path even without Querydsl.
        plugin = element(project.find('build/plugins', NS), 'plugin')
        element(plugin, 'artifactId', 'maven-compiler-plugin')
        paths = element(element(plugin, 'configuration'), 'annotationProcessorPaths')
        processor = element(paths, 'path')
        element(processor, 'groupId', 'org.projectlombok')
        element(processor, 'artifactId', 'lombok')
        element(processor, 'version', '${lombok.version}')
    ET.indent(tree, space='    ')
    tree.write(path, encoding='utf-8', xml_declaration=True)


def migrate_sources(module):
    for source in (module / 'src/main/java').rglob('*.java'):
        text = source.read_text(encoding='utf-8')
        updated = re.sub(r'\bjavax\.(annotation|persistence|servlet|transaction|validation)\.', r'jakarta.\1.', text)
        updated = (updated.replace('org.thymeleaf.spring5.', 'org.thymeleaf.spring6.')
                   .replace('${spring.redis.', '${spring.data.redis.')
                   .replace('import org.springframework.boot.context.properties.ConstructorBinding;\n', '')
                   .replace('@ConstructorBinding\n', '')
                   .replace('boot.web.servlet.server.CookieSameSiteSupplier', 'boot.web.server.servlet.CookieSameSiteSupplier')
                   .replace('new CookieLocaleResolver();\n        localeResolver.setCookieName("EGOV_LANG");',
                            'new CookieLocaleResolver("EGOV_LANG");'))
        if source.name == 'EgovLoginApplication.java':
            updated = (updated.replace('import org.springframework.context.annotation.ComponentScan;',
                                       'import org.egovframe.boot.security.EgovSecurityConfiguration;')
                       .replace('@SpringBootApplication', '@SpringBootApplication(exclude = EgovSecurityConfiguration.class)')
                       .replace('@ComponentScan(basePackages = {"egovframework.com","org.egovframe.boot"})\n', ''))
            shutil.copyfile(Path(__file__).with_name('boot_common_security.java'),
                            source.parent / 'config/LoginSecurityConfiguration.java')
        if source.name == 'OwnershipInterceptor.java':
            updated = updated.replace('com.fasterxml.jackson.databind.ObjectMapper', 'tools.jackson.databind.ObjectMapper')
        if text != updated:
            source.write_text(updated, encoding='utf-8')
    config = module / 'src/main/resources/application.yml'
    if module.name in ('GatewayServer', 'EgovLogin'):
        text = config.read_text(encoding='utf-8')
        if module.name == 'GatewayServer':
            start, end = '    gateway:\n', '\nlogging:'
            prefix, routes = text.split(start)
            routes, suffix = routes.split(end)
            text = prefix + start + '      server:\n        webflux:\n' + re.sub(r'(?m)^ +', r'    \g<0>', routes) + end + suffix
        else:
            text = text.replace('excludeList:', 'permitAllList:')
            text = re.sub(r'(?m)^  redis:\n((?:    .+\n)+)',
                          lambda match: '  data:\n' + re.sub(r'(?m)^ +', r'  \g<0>', match[0]), text)
        config.write_text(text, encoding='utf-8')


def prepare(archive, root, boot):
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != SHA256:
            raise SystemExit('Expected v4.3.2 egovframe-msa-common-components.zip')
    with ZipFile(archive) as source:
        source.extractall(root)
    # EgovSearch was optional on JDK 8. Make all eleven applications unconditional.
    aggregator = ET.parse(root / 'pom.xml')
    project = aggregator.getroot()
    project.find('modules', NS).extend(project.findall('profiles/profile/modules/module', NS))
    project.remove(project.find('profiles', NS))
    element(element(project, 'properties'), 'maven.compiler.release', '17')
    ET.indent(aggregator, space='    ')
    aggregator.write(root / 'pom.xml', encoding='utf-8', xml_declaration=True)
    modules = [root / item.text for item in project.findall('modules/module', NS)]
    if len(modules) != 11 or {m / 'pom.xml' for m in modules} != set(root.glob('*/pom.xml')):
        raise SystemExit('Expected an aggregator with 11 application modules including EgovSearch')
    for module in modules:
        migrate_pom(module / 'pom.xml', boot)
        migrate_sources(module)
    return modules


def build(root, modules, boot):
    subprocess.run(['mvn', '-B', '-ntp', '-nsu', '-Dmaven.compiler.release=17', 'verify'],
                   cwd=root, check=True)
    for module in modules:
        with ZipFile(module / 'target' / f'{module.name}.jar') as jar:
            jar.getinfo(f'BOOT-INF/lib/spring-boot-{boot}.jar')
            with jar.open(f'BOOT-INF/classes/egovframework/com/{module.name}Application.class') as main:
                if int.from_bytes(main.read(8)[6:], 'big') != 61:
                    raise RuntimeError(f'{module.name}: expected Java 17 bytecode')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def launch(module, env):
    name = module.name
    port = free_port()
    args = ['java', '-XX:TieredStopAtLevel=1', '-Xmx384m', f'-Duser.home={module.parent}',
            '-jar', f'target/{name}.jar', '--server.address=127.0.0.1', f'--server.port={port}',
            '--eureka.instance.hostname=127.0.0.1', '--eureka.instance.ip-address=127.0.0.1',
            '--eureka.instance.prefer-ip-address=true']
    if name == 'EurekaServer':
        env['EUREKA_URL'] = f'http://127.0.0.1:{port}/eureka/'
        args.extend(['--eureka.client.service-url.defaultZone=' + env['EUREKA_URL'],
                     '--eureka.server.use-read-only-response-cache=false'])
    if name == 'ConfigServer':
        env['CONFIG_SERVER_URL'] = f'http://127.0.0.1:{port}'
    log = module / 'boot.log'
    with log.open('wb') as output:
        process = subprocess.Popen(args, cwd=module, env=env, stdout=output, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 120
        with log.open(encoding='utf-8', errors='replace') as lines:
            while process.poll() is None and time.monotonic() < deadline:
                if any(f'Started {name}Application in ' in line for line in lines):
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError(f'{name} exited or failed to start within 120s')
        yield port
        if process.poll() is not None:
            raise RuntimeError(f'{name} exited while running HTTP checks')
        print(f'{name}: startup and HTTP checks passed', flush=True)
    except (RuntimeError, OSError, ValueError, KeyError):
        if process.poll() is not None or name not in ('ConfigServer', 'EurekaServer'):
            print(log.read_text(encoding='utf-8', errors='replace')[-6000:], flush=True)
        raise
    finally:
        process.terminate()
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def get(port, path, status=200, redirect=None, **headers):
    connection = HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        connection.request('GET', path, headers=headers)
        response = connection.getresponse()
        location = response.getheader('Location')
        if response.status != status or (redirect and location not in (redirect, f'http://127.0.0.1:{port}{redirect}')):
            raise RuntimeError(f'GET {port}{path}: unexpected HTTP {response.status}, Location={location}')
        return response.read()
    finally:
        connection.close()


def check_registration(eureka, name, port):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        apps = json.loads(get(eureka, '/eureka/apps', Accept='application/json'))['applications']
        for app in apps['application']:
            if app['name'] == name.upper():
                for instance in app['instance']:
                    if instance['status'] == 'UP' and instance['port']['$'] == port:
                        return
        time.sleep(0.5)
    raise RuntimeError(f'{name} did not register with Eureka on port {port}')


def exercise(root, modules):
    hsql = free_port()
    password = secrets.token_hex(20)
    env = dict(os.environ, HSQL_ADDRESS='127.0.0.1', HSQL_PORT=str(hsql),
               DB_URL=f'jdbc:hsqldb:hsql://127.0.0.1:{hsql}/com',
               CONFIG_SERVER_USERNAME='verify', CONFIG_SERVER_PASSWORD=password,
               REDIS_HOST='127.0.0.1', REDIS_PASSWORD='', RABBITMQ_HOST='127.0.0.1',
               RABBITMQ_USERNAME='guest', RABBITMQ_PASSWORD='guest', SPRINGDOC_ENABLED='true')
    with ExitStack() as stack:
        config = stack.enter_context(launch(root / 'ConfigServer', env))
        auth = base64.b64encode(f'verify:{password}'.encode()).decode()
        response = json.loads(get(config, '/EgovLogin/local', Authorization='Basic ' + auth))
        if not response['propertySources'] or response['profiles'] != ['local']:
            raise RuntimeError('Config Server did not return the local profile')
        eureka = stack.enter_context(launch(root / 'EurekaServer', env))
        if 'applications' not in json.loads(get(eureka, '/eureka/apps', Accept='application/json')):
            raise RuntimeError('Eureka did not return its registry')
        for module in modules:
            if module.name in ('ConfigServer', 'EurekaServer'):
                continue
            with launch(module, env) as port:
                if module.name == 'GatewayServer':
                    get(port, '/', 302, '/main/')
                    get(port, '/uat/uia/validateRefreshToken', 403)
                elif module.name == 'EgovMain':
                    get(port, '/', 302, '/uat/uia/loginView')
                elif module.name == 'EgovLogin':
                    get(port, '/', 302, '/uat/uia/loginView')
                    if b'<form id="loginForm"' not in get(port, '/uat/uia/loginView'):
                        raise RuntimeError('Login page was not rendered')
                elif module.name == 'EgovSearch':
                    print('EgovSearch: checking OpenAPI only; OpenSearch and the external ONNX model are not exercised.')
                    if '/ext/ops/createTextIndex' not in json.loads(get(port, '/v3/api-docs'))['paths']:
                        raise RuntimeError('Search API is missing from OpenAPI')
                else:
                    get(port, '/', 302, '/error/403.html')
                    if b'<title>403 Forbidden</title>' not in get(port, '/error/403.html'):
                        raise RuntimeError(f'{module.name}: missing access-denied page')
                check_registration(eureka, module.name, port)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('boot', choices=CLOUD)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='boot-common-') as directory:
        root = Path(directory)
        modules = prepare(args.archive, root, args.boot)
        build(root, modules, args.boot)
        exercise(root, modules)
