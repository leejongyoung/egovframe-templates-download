import json
import os
from pathlib import Path
import subprocess
import time


def mysql(query):
    return subprocess.check_output(['docker', 'exec', '-i', 'database', 'sh', '-c',
        'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql --default-character-set=utf8mb4 -N -B -u "$MYSQL_USER"'],
        input=query, text=True).strip()


def seed():
    resource = 'msa-reserve-{}-service/src/main/resources/schema.sql'
    item = Path(resource.format('item')).read_text()
    request = Path(resource.format('request')).read_text()
    assert request == Path(resource.format('check')).read_text()
    mysql('USE reservation;\n' + request + '\nUSE msaportal;\n' + item + '''
        INSERT INTO location(location_id,location_name) VALUES(1,'강의실');
        INSERT INTO reserve_item(reserve_item_id,reserve_item_name,location_id,category_id,total_qty,inventory_qty,
                                 request_start_date,request_end_date)
        VALUES(51,'교육 과정',1,'education',3,3,NOW() - INTERVAL 3 DAY,NOW() + INTERVAL 3 DAY);
    ''')


def exercise(channel, key, quantity, approved, remaining):
    import pika
    mysql(f'''INSERT INTO reservation.reserve(reserve_id,reserve_item_id,location_id,category_id,reserve_qty,
                reserve_purpose_content,reserve_start_date,reserve_end_date,reserve_status_id)
              VALUES('{key}',51,1,'education',{quantity},'교육 신청','2027-01-11 09:00:00','2027-01-11 11:00:00','request');''')
    channel.queue_declare(queue=key, durable=True)
    channel.queue_bind(queue=key, exchange='success-or-not.direct', routing_key=key)
    payload = {'reserveId': key, 'reserveItemId': 51, 'reserveQty': quantity, 'reserveStatusId': 'request'}
    channel.basic_publish(exchange='reserve-request.topic', routing_key='reserve-request.topic',
                          properties=pika.BasicProperties(content_type='application/json'),
                          body=json.dumps(payload).encode(), mandatory=True)
    delivery, _, reply = next(channel.consume(key, inactivity_timeout=40, auto_ack=True))
    channel.cancel()
    assert delivery is not None and json.loads(reply) is approved, f'{key}: unexpected reservation result {reply!r}'
    # The reply and R2DBC write are asynchronous; require both, not just queue delivery.
    status = 'approve' if approved else 'deleted'
    end = time.monotonic() + 30
    while True:
        actual = mysql(f'''SELECT inventory_qty, COALESCE((SELECT reserve_status_id FROM reservation.reserve
                         WHERE reserve_id='{key}'),'deleted') FROM msaportal.reserve_item WHERE reserve_item_id=51;''')
        if actual == f'{remaining}\t{status}':
            break
        if time.monotonic() >= end:
            raise AssertionError(f'{key}: stock and reservation state {actual!r}')
        time.sleep(0.5)
    print(f'RESERVE: {key} qty={quantity} result={status} stock={remaining}')


def events():
    import pika
    login = pika.PlainCredentials(os.environ['RABBITMQ_DEFAULT_USER'], os.environ['RABBITMQ_DEFAULT_PASS'])
    with pika.BlockingConnection(pika.ConnectionParameters('127.0.0.1', credentials=login)) as connection:
        channel = connection.channel()
        channel.confirm_delivery()
        channel.exchange_declare(exchange='success-or-not.direct', exchange_type='direct', durable=True)
        exercise(channel, 'first', 2, True, 1)
        exercise(channel, 'over-limit', 2, False, 1)
        exercise(channel, 'last', 1, True, 0)
        exercise(channel, 'sold-out', 1, False, 0)
    assert mysql('SELECT reserve_id, reserve_qty FROM reservation.reserve ORDER BY reserve_id') == 'first\t2\nlast\t1'
