"""Teste unitário sem dependências externas: a versão paralela devolve o mesmo resultado da sequencial.
Execução: python testes/teste_paralelismo.py   (ou: python -m pytest testes/teste_paralelismo.py)
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import benchmark_paralelo as module  # noqa: E402


def test_paralelo_igual_sequencial():
    jobs = [(i, 100) for i in range(8)]
    seq = list(map(module.processar_lote, jobs))
    with ProcessPoolExecutor(max_workers=4) as pool:
        par = list(pool.map(module.processar_lote, jobs))
    assert seq == par, 'resultado paralelo diferente do sequencial'
    assert len(set(seq)) == len(jobs), 'lotes distintos deveriam gerar hashes distintos'


if __name__ == '__main__':
    test_paralelo_igual_sequencial()
    print('PASSOU: execução paralela igual à sequencial')
