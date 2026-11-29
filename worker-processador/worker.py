"""Consumidor RabbitMQ; o ACK ocorre depois da persistência do resultado.

Tratamento de falhas:
- erro temporário (estoque fora do ar, timeout, 5xx): NACK -> fila de retry (TTL 2 s) -> volta à fila principal;
- após MAX_RETRIES tentativas, ou em erro permanente (4xx, mensagem malformada), a mensagem vai para a
  quarentena durável pedidos.dlq.v1 e o pedido é marcado como 'erro'. Nenhuma mensagem é descartada.
"""
import json
import logging
import os
import time
import pika
import requests
from psycopg.types.json import Jsonb
from shared.db import connection
from shared.rabbit import connect, declare, QUEUE, DLQ

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s worker %(message)s')
log = logging.getLogger('worker')
STOCK = os.environ.get('STOCK_URL', 'http://gerenciador-estoque:8001')
TOKEN = os.environ.get('INTERNAL_TOKEN','dev-internal-token')
DELAY = float(os.environ.get('PAYMENT_DELAY_SECONDS','0.04'))
MAX_RETRIES = int(os.environ.get('MAX_RETRIES', '5'))
ERROS_PERMANENTES = (400, 403, 404, 409, 422)

session = requests.Session()

def call(route, data):
    response = session.post(STOCK+route,json=data,headers={'X-Internal-Token':TOKEN},timeout=12)
    response.raise_for_status()
    return response.json()


def process(pedido_id):
    # O endpoint interno valida o tipo do pedido e controla a idempotência.
    try:
        return call('/interno/reservar',{'pedido_id':pedido_id})
    except requests.HTTPError as e:
        if e.response.status_code != 404:
            raise
    prep = call('/interno/preparar-confirmacao',{'pedido_id':pedido_id})
    if prep['terminal']:
        return prep
    # Gateway SIMULADO. Decisão determinística por identificador, sem cobrança real.
    # Um retry após falha não produz dois resultados diferentes.
    time.sleep(DELAY)
    return call('/interno/finalizar-confirmacao', {'pedido_id': pedido_id, 'aprovado': True})


def tentativas_anteriores(properties):
    """Quantas vezes a mensagem já foi rejeitada pela fila principal (cabeçalho x-death do RabbitMQ)."""
    for death in (properties.headers or {}).get('x-death', []):
        if death.get('queue') == QUEUE and death.get('reason') == 'rejected':
            return int(death.get('count', 0))
    return 0


def marcar_erro(pedido_id, motivo):
    """Melhor esforço: o cliente deixa de ver 'pendente' para sempre. Só altera pedidos ainda pendentes."""
    if not pedido_id:
        return
    try:
        with connection() as db:
            db.execute("""UPDATE pedidos SET status='erro', resultado=%s, atualizado_em=now()
                          WHERE id=%s AND status='pendente'""", (Jsonb({'erro': motivo}), pedido_id))
    except Exception:
        log.exception('não foi possível marcar pedido=%s como erro', pedido_id)


def quarentena(channel, method, properties, body, pedido_id, motivo):
    """Publica na DLQ (com confirmação do broker) e só então confirma a mensagem original."""
    headers = dict(properties.headers or {})
    headers['x-motivo-quarentena'] = motivo
    channel.basic_publish(exchange='', routing_key=DLQ, body=body,
        properties=pika.BasicProperties(delivery_mode=2, content_type='application/json', headers=headers))
    marcar_erro(pedido_id, motivo)
    channel.basic_ack(delivery_tag=method.delivery_tag)
    log.error('pedido=%s enviado para quarentena %s: %s', pedido_id, DLQ, motivo)


def falha_temporaria(channel, method, properties, body, pedido_id):
    tentativa = tentativas_anteriores(properties) + 1
    if tentativa >= MAX_RETRIES:
        quarentena(channel, method, properties, body, pedido_id, f'{tentativa} tentativas sem sucesso')
        return
    log.warning('erro temporário pedido=%s (tentativa %s de %s); mensagem enviada à fila de retry',
                pedido_id, tentativa, MAX_RETRIES)
    channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)


def on_message(channel, method, properties, body):
    pedido_id = None
    try:
        pedido_id = json.loads(body)['pedido_id']
    except (ValueError, KeyError, TypeError):
        quarentena(channel, method, properties, body, None, 'mensagem malformada')
        return
    try:
        answer = process(pedido_id)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status in ERROS_PERMANENTES:
            quarentena(channel, method, properties, body, pedido_id, f'erro permanente HTTP {status}')
        else:
            log.exception('falha ao processar pedido=%s', pedido_id)
            falha_temporaria(channel, method, properties, body, pedido_id)
        return
    except Exception:
        log.exception('falha ao processar pedido=%s', pedido_id)
        falha_temporaria(channel, method, properties, body, pedido_id)
        return
    log.info('processado pedido=%s resultado=%s', pedido_id, answer)
    channel.basic_ack(delivery_tag=method.delivery_tag)


def run():
    while True:
        conn = None
        try:
            conn = connect()
            ch = conn.channel()
            declare(ch)
            ch.confirm_delivery()  # publicações na quarentena aguardam confirmação do broker
            ch.basic_qos(prefetch_count=1)
            log.info('consumidor conectado: %s (MAX_RETRIES=%s)', QUEUE, MAX_RETRIES)
            ch.basic_consume(queue=QUEUE,on_message_callback=on_message,auto_ack=False)
            ch.start_consuming()
        except Exception:
            log.exception('desconectado; tentando restabelecer conexão')
            time.sleep(2)
        finally:
            if conn and conn.is_open:
                try: conn.close()
                except Exception: pass

if __name__=='__main__':
    run()
