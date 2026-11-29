"""Benchmark de escala: cenários (ingressos:clientes) x quantidade de workers.

Para cada quantidade de workers, escala o serviço com docker compose, espera os consumidores
conectarem e, para cada cenário, zera pedidos/reservas/outbox, define o estoque e roda o teste
de concorrência. Grava uma linha por execução em testes/resultados_estoque.csv.
No fim, restaura o estoque (padrão: 50) e a quantidade de workers (padrão: 2).

Uso (com o sistema de pé via docker compose):
  python testes/benchmark_estoque.py --cenarios 50:100 300:1000 --workers 1 2 4 --repeticoes 3

ATENÇÃO: apaga os pedidos e reservas existentes. Use só em ambiente de teste.
"""
import argparse
import contextlib
import csv
import datetime
import io
import pathlib
import statistics
import subprocess
import time
from teste_concorrencia import run

DB = ['docker', 'compose', 'exec', '-T', 'db', 'psql', '-U', 'ingressos', '-d', 'ingressos', '-q', '-c']


def resetar(ingressos):
    sql = ('TRUNCATE outbox, pedidos, reservas; '
           f"UPDATE estoque SET inicial={int(ingressos)}, disponivel={int(ingressos)}, reservado=0, vendido=0 "
           "WHERE setor='pista';")
    subprocess.run(DB + [sql], check=True)


def consumidores():
    """Quantos consumidores estão conectados à fila principal no RabbitMQ."""
    saida = subprocess.run(['docker', 'compose', 'exec', '-T', 'rabbitmq', 'rabbitmqctl', 'list_queues',
                            '-q', 'name', 'consumers'], capture_output=True, text=True).stdout
    for linha in saida.splitlines():
        partes = linha.split()
        if len(partes) == 2 and partes[0] == 'pedidos.v1':
            return int(partes[1])
    return -1


def escalar(workers, limite=90):
    subprocess.run(['docker', 'compose', 'up', '-d', '--scale', f'worker-processador={workers}'],
                   check=True, capture_output=True)
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if consumidores() == workers:
            return
        time.sleep(2)
    raise RuntimeError(f'{workers} workers não conectaram à fila em {limite}s')


def cenario(texto):
    ingressos, clientes = texto.split(':')
    return int(ingressos), int(clientes)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--url', default='http://localhost:8000')
    p.add_argument('--cenarios', type=cenario, nargs='+', default=[(50, 100), (300, 1000)],
                   help='pares ingressos:clientes, ex.: 50:100 300:1000')
    p.add_argument('--workers', type=int, nargs='+', default=[1, 2, 4])
    p.add_argument('--repeticoes', type=int, default=3)
    p.add_argument('--threads', type=int, default=24)
    p.add_argument('--restaurar', type=int, default=50, help='estoque deixado ao final')
    p.add_argument('--restaurar-workers', type=int, default=2, help='workers deixados ao final')
    p.add_argument('--saida', default='testes/resultados_estoque.csv')
    a = p.parse_args()

    dest = pathlib.Path(a.saida)
    novo = not dest.exists()
    campos = ['momento', 'workers', 'ingressos', 'clientes', 'threads_cliente', 'duracao_s',
              'vazao_clientes_s', 'vendidos', 'sem_estoque']
    medianas = {}
    try:
        with dest.open('a', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=campos)
            if novo:
                w.writeheader()
            for workers in a.workers:
                escalar(workers)
                for ingressos, clientes in a.cenarios:
                    tempos = []
                    for r in range(a.repeticoes):
                        resetar(ingressos)
                        with contextlib.redirect_stdout(io.StringIO()):
                            dur, counts = run(a.url, clientes, a.threads)
                        vendidos = counts.get('vendido', 0)
                        assert vendidos == min(ingressos, clientes), f'esperado {ingressos} vendidos, obtido {vendidos}'
                        tempos.append(dur)
                        w.writerow({'momento': datetime.datetime.now().isoformat(), 'workers': workers,
                                    'ingressos': ingressos, 'clientes': clientes, 'threads_cliente': a.threads,
                                    'duracao_s': round(dur, 3), 'vazao_clientes_s': round(clientes / dur, 3),
                                    'vendidos': vendidos, 'sem_estoque': counts.get('sem_estoque', 0)})
                        f.flush()
                        print(f'{workers} worker(s) | {ingressos:>4} ingressos / {clientes:>5} clientes'
                              f' | repetição {r + 1}: {dur:.3f} s', flush=True)
                    medianas[(ingressos, clientes, workers)] = statistics.median(tempos)
    finally:
        resetar(a.restaurar)
        escalar(a.restaurar_workers)
        print(f'\nRestaurado: {a.restaurar} ingressos e {a.restaurar_workers} workers.')

    print(f'\nResumo (mediana de {a.repeticoes} repetições; speedup em relação a {a.workers[0]} worker):')
    print(f'{"cenário":>18} {"workers":>8} {"tempo (s)":>10} {"clientes/s":>11} {"speedup":>8}')
    for ingressos, clientes in a.cenarios:
        base = medianas[(ingressos, clientes, a.workers[0])]
        for workers in a.workers:
            med = medianas[(ingressos, clientes, workers)]
            print(f'{f"{ingressos}/{clientes}":>18} {workers:>8} {med:>10.3f} {clientes / med:>11.2f} {base / med:>7.2f}x')
    print('Resultados salvos em', dest)
