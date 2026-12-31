import os
from pathlib import Path

from reservations import mysql, seed


def portal(runtime):
    seed()
    mysql('''USE msaportal;
        CREATE TABLE message (
            message_id VARCHAR(255) PRIMARY KEY,
            message_ko_name VARCHAR(2000) NOT NULL,
            message_en_name VARCHAR(2000),
            message_description VARCHAR(500),
            created_by VARCHAR(100), created_date DATETIME,
            modified_by VARCHAR(100), modified_date DATETIME
        ) CHARACTER SET utf8mb4;
        INSERT INTO message(message_id, message_ko_name, message_en_name) VALUES
            ('welcome', '포털에 오신 것을 환영합니다', 'Welcome to the portal'),
            ('notice', '새 소식', NULL);
    ''')
    runtime.gradle()
    runtime.config('user-service', 'verify', 'spring.mail.host', '127.0.0.1')
    runtime.config('application', 'verify', 'egov.message', 'portal-routing-verify')
    runtime.env.update(EUREKA_USERNAME=runtime.user, EUREKA_PASSWORD=runtime.password,
                       SPRING_PROFILES_ACTIVE='verify', SPRING_CLOUD_CONFIG_FAIL_FAST='true',
                       DB_USERNAME=os.environ['MYSQL_USER'], DB_PASSWORD=os.environ['MYSQL_PASSWORD'])
    services = {'portal-service': 9120, 'user-service': 9121, 'board-service': 9122,
                'reserve-item-service': 9123, 'reserve-request-service': 9124, 'reserve-check-service': 9125}
    registry = set()
    for service, port in services.items():
        runtime.start('msa-' + service, port, '--eureka.instance.hostname=127.0.0.1',
                      '--eureka.instance.ip-address=127.0.0.1')
        registry.add((service.upper(), port))
        # The three JPA services share the same empty test schema. Serialize schema updates.
        if not service.startswith('reserve-'):
            runtime.health(port)
            print('PORTAL:', service, 'health UP')
    for service, port in services.items():
        if service.startswith('reserve-'):
            runtime.health(port)
    runtime.registry(registry, authenticated=True)
    runtime.start('msa-apigateway', 8000, '--eureka.instance.hostname=127.0.0.1')
    runtime.health(8000)
    registry.add(('APIGATEWAY', 8000))
    runtime.registry(registry, authenticated=True)
    print('PORTAL: six business services and gateway UP in Eureka')

    runtime.check_bus(registry)
    print('PORTAL: eight dedicated bus queues with one consumer each')

    for service, port in services.items():
        def identity(response, body):
            return (response.status == 200 and f'local.server.port :{port}'.encode() in body
                    and b'egov.message :portal-routing-verify' in body)
        runtime.wait(8000, f'/{service}/actuator/health-info', identity, html=True)
        print(f'ROUTE: {service} -> {port} verified')

    files = Path(os.environ['PORTAL_FILES']) / 'messages'
    for suffix in ('', '_ko', '_en'):
        assert (files / f'messages{suffix}.properties').stat().st_size > 0
    messages = [('welcome', 'ko', '포털에 오신 것을 환영합니다'),
                ('welcome', 'en', 'Welcome to the portal'), ('notice', 'en', '새 소식')]
    for path in ('', '/portal-service', '/user-service'):
        for key, lang, expected in messages:
            def translated(response, body):
                assert response.status == 200 and body.decode('utf-8') == expected, (path, key, lang, response.status)
                return True
            runtime.wait(8000, f'{path}/api/v1/messages/{key}/{lang}', translated, html=True)
        print('MESSAGES:', path or '/gateway', 'Korean, English and Korean fallback verified')
