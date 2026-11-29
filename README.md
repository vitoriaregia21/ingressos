# Sistema Distribuído de Venda de Ingressos — FCCPD

Projeto da disciplina **Fundamentos de Computação Concorrente, Paralela e Distribuída (FCCPD)**, da **CESAR School**. O sistema simula reservas e compras de ingressos de um show com setor `pista` e estoque inicial de **50 unidades**. Esta documentação descreve a **Entrega 2**.

**Equipe:** Felipe Menelau, Fátima Beatriz, Tomás de Aquino e Vitória Silva.

**ENTREGA 1** - [pasta de arquitetura e uso de IA no Google Drive](https://drive.google.com/drive/folders/1AGvT_I1axotGDDgVN57LAH5KPqU83lJ7?usp=sharing).

**ENTREGA 2** - O diagrama está presente no README e a documentação do uso de IA está no arquivo `Log_Uso_IA.md`.

## 1. Visão geral

A API recebe pedidos HTTP de **reserva** e **confirmação** e os grava no PostgreSQL, junto com registros da *transactional outbox*. Um dispatcher publica os identificadores dos pedidos no RabbitMQ. Um ou mais workers consomem as mensagens, invocam os endpoints internos do gerenciador de estoque e confirmam a mensagem com `ack` **após** o resultado ter sido persistido. O PostgreSQL aplica transações e restrições que impedem estoque negativo ou vendas além do limite.

O pagamento é **simulado e aprovado** no worker; **não** existe integração com gateway financeiro real.

### Arquitetura

```mermaid
flowchart TD
    C[Clientes / Scripts de teste] -->|HTTP :8000| A[API de Vendas - FastAPI]
    A -->|Pedido + outbox na mesma transação| DB[(PostgreSQL 16)]
    A -->|Dispatcher / mensagens persistentes| MQ[(RabbitMQ 3.13)]
    MQ -->|Fila pedidos.v1| W[Workers de processamento - N instâncias]
    W -->|HTTP interno + token| E[Gerenciador de estoque - FastAPI]
    E -->|Transações e locks SQL| DB
    MQ <-->|DLX + TTL 2 s| R[Fila pedidos.retry.v1]
    W -->|Após MAX_RETRIES ou erro permanente| Q[Fila de quarentena pedidos.dlq.v1]
    C -->|Consulta de pedidos e estoque| A
```

| Serviço | Responsabilidade |
|---|---|
| `api-vendas` | Endpoints públicos; grava `pedidos` e `outbox` atomicamente; dispatcher publica no broker e registra `publicado_em` após confirmação. |
| `rabbitmq` | Filas duráveis `pedidos.v1`, `pedidos.retry.v1` e `pedidos.dlq.v1`; entrega assíncrona, reentregas por fila de retry e quarentena. |
| `worker-processador` | Consome mensagens com `prefetch_count=1`, executa operações pelo serviço interno e emite `ack` após persistência; limita as tentativas com `MAX_RETRIES`. |
| `gerenciador-estoque` | Reserva, preparação e finalização da compra; expiração de reservas; idempotência de processamento baseada no estado do pedido. |
| `db` | PostgreSQL com tabelas `estoque`, `reservas`, `pedidos` e `outbox`; aplica a invariante de estoque. |

**Consistência:** `inicial = disponivel + reservado + vendido`, com `CHECK` no banco. Reservas e vendas usam transações SQL; a conclusão dos pedidos é **eventual**, devido ao consumo assíncrono. A seleção da outbox utiliza `FOR UPDATE SKIP LOCKED`. As requisições públicas admitem `Idempotency-Key` para evitar criar pedidos distintos com a mesma chave e conteúdo.

**Reserva:** expira após `RESERVATION_TTL_SECONDS` (padrão: 180 s), quando ainda está em `em_reserva`; o reaper a devolve ao estoque. Uma reserva no estado `confirmando` não é expirada por essa rotina.

## 2. Requisitos

- Docker Desktop com Docker Compose.
- Python **3.10+** no computador para executar os scripts de teste; no Windows, usar `py` caso `python` não esteja no PATH.
- Portas disponíveis: **8000** (API) e **15672** (console RabbitMQ, vinculado a `127.0.0.1`).
- Arquivo `.env` com credenciais de laboratório. **Não versionar `.env` nem utilizar credenciais padrão em produção.**

## 3. Execução no Windows / PowerShell

Abra o terminal na pasta que contém `docker-compose.yml`:

```powershell
# Apenas se ainda não houver arquivo .env:
Copy-Item .env.example .env

docker compose up --build -d --scale worker-processador=2
docker compose ps
```

Endereços úteis:

- **API interativa:** http://localhost:8000/docs
- **Estoque:** http://localhost:8000/estoque
- **Saúde da API:** http://localhost:8000/health
- **RabbitMQ:** http://localhost:15672 (credenciais `RABBITMQ_USER` e `RABBITMQ_PASSWORD` do `.env`)

Verificar erros:

```powershell
docker compose logs --tail 100 api-vendas worker-processador gerenciador-estoque
```

Parar mantendo os volumes:

```powershell
docker compose down
```

**Cuidado:** `docker compose down -v` apaga os volumes de PostgreSQL e RabbitMQ, eliminando os dados locais de testes e mensagens ainda guardadas.

### Compra manual

A API retorna HTTP `202 Accepted` ao criar o pedido; isso **não significa que a compra já foi concluída**.

1. Em `/docs`, execute `POST /reservar` com `{"cliente":"Ana","setor":"pista","quantidade":1}`.
2. Copie o `pedido_id` e consulte `GET /pedidos/{pedido_id}` até `status = concluido`.
3. Do campo `resultado`, copie `reserva_id`.
4. Execute `POST /confirmar` com `{"reserva_id":"UUID_COPIADO"}`.
5. Consulte o **novo** `pedido_id` até `concluido` e confirme `resultado.estado = vendido`.
6. Confira `GET /estoque`: uma compra de uma unidade reduz `disponivel` para 49 e aumenta `vendido` para 1.

## 4. Estrutura do projeto

```text
.
├── api-vendas/
│   ├── app.py                 # API HTTP + dispatcher da outbox
│   ├── Dockerfile
│   └── requirements.txt
├── gerenciador-estoque/
│   ├── estoque.py             # Regras de reserva, confirmação e expiração
│   ├── Dockerfile
│   └── requirements.txt
├── worker-processador/
│   ├── worker.py              # Consumidor RabbitMQ (retry + quarentena)
│   ├── geracao_ingressos.py   # Benchmark real de geração de QR Codes
│   ├── Dockerfile
│   └── requirements.txt
├── shared/
│   ├── db.py                 # Conexão com PostgreSQL
│   ├── rabbit.py             # Conexão e declaração das filas
│   ├── schema.sql            # Tabelas, restrições e estoque inicial
│   └── __init__.py
├── testes/
│   ├── teste_concorrencia.py  # Clientes simultâneos, reservas e vendas
│   ├── benchmark.py          # Medição HTTP, append em CSV
│   ├── benchmark_paralelo.py # SHA-256 sintético seq. vs. paralelo
│   ├── teste_paralelismo.py  # Verifica que a versão paralela (SHA-256) iguala a sequencial
│   ├── teste_falhas.py       # Retomada de pedidos após parada de workers
│   ├── resultados_http.csv   # Medições do benchmark HTTP
│   └── resultados_paralelo.csv # Medição do benchmark SHA-256
├── resultados/                # Evidências textuais e logs dos testes (UTF-8)
├── saidas/                    # benchmark_qr.json (PNGs em seq/ e par/ não são versionados)
├── docker-compose.yml
├── .env.example
├── INICIO_RAPIDO_WINDOWS.md  # Guia passo a passo para Windows
├── Log_Uso_IA.md             # Relatório de uso de IA
└── README.md
```

O arquivo `testes/pedidos_falha.json` é gerado pelo ensaio de falhas e não é versionado. Os Dockerfiles copiam os módulos de serviço para `/app/service`; por isso alguns comandos **dentro do container** usam `service/geracao_ingressos.py`, embora o arquivo no host esteja em `worker-processador/geracao_ingressos.py`.

## 5. Testes reproduzíveis

**Atenção:** as instruções com `down -v` devem ser utilizadas **somente em ambiente de testes**, após salvar as evidências. Para comparar cenários, é necessário começar com o mesmo estoque de 50 ingressos.

### 5.1 Concorrência e consistência

```powershell
docker compose down -v
docker compose up -d --scale worker-processador=2
py -u .\testes\teste_concorrencia.py --clientes 100
```

Resultado esperado no cenário padrão: **50 vendidos, 50 `sem_estoque`, `invariante_ok: true`**. A carga usa 24 threads de clientes por padrão e um fluxo completo de reserva + confirmação para cada compra aceita.

Verificar pendências de publicação:

```powershell
docker compose exec db psql -U ingressos -d ingressos -c "SELECT COUNT(*) AS pendentes FROM outbox WHERE publicado_em IS NULL;"
```

O resultado observado após a execução validada foi **zero** pendências.

### 5.2 Benchmark HTTP com 1, 2 e 4 workers

Repita **cinco vezes para cada cenário**, reinicializando o banco entre as execuções. Exemplo com **2 workers**:

```powershell
docker compose down -v
docker compose up -d --scale worker-processador=2
py -u .\testes\benchmark.py --clientes 100 --workers 2
```

Troque **tanto** `--scale worker-processador=N` **quanto** `--workers N` para `1` ou `4`. O parâmetro `--workers` do script é **somente um rótulo** no CSV; ele não configura os containers. O script adiciona uma linha a `testes/resultados_http.csv`.

**Medições registradas em `testes/resultados_http.csv` (primeiras cinco de cada cenário; saídas completas em `resultados/workerN_testeM.txt`):**

| Workers | Tempos das 5 execuções (s) | Mediana (s) | Vazão calculada (clientes/s) | Speedup vs. 1 worker |
|---|---|---:|---:|---:|
| 1 | 8,582 · 7,825 · 7,819 · 8,328 · 10,138 | 8,328 | 12,01 | 1,00× |
| 2 | 4,924 · 4,895 · 4,836 · 5,239 · 4,826 | 4,895 | 20,43 | 1,70× |
| 4 | 3,647 · 3,482 · 3,709 · 3,861 · 3,527 | 3,647 | 27,42 | 2,28× |

**Vazão:** `100 / mediana do tempo`, em **clientes/s**, porque cada cliente executa um fluxo de compra. No CSV, a coluna histórica `vazao_pedidos_s` usa a mesma fórmula; o nome do campo **não corresponde necessariamente ao número de mensagens internas/s**. Existe uma sexta linha adicional para 2 workers no CSV (4,779 s), não incluída na comparação padronizada de cinco repetições.

### 5.3 Paralelismo real: geração de QR Codes

Após realizar **50 vendas**, execute:

```powershell
docker compose run --rm worker-processador python service/geracao_ingressos.py --processos 4 --repeticoes 5
```

O script consulta as **vendas reais persistidas** em `reservas`, gera os mesmos PNGs sequencialmente e com `ProcessPoolExecutor`, compara os hashes SHA-256 dos arquivos e grava:

- `saidas/seq/` — imagens sequenciais;
- `saidas/par/` — imagens paralelas;
- `saidas/benchmark_qr.json` — medianas e speedup.

**Resultados registrados** (50 ingressos, cinco repetições, quatro processos):

| Execução | Mediana sequencial (s) | Mediana paralela (s) | Speedup | Evidência |
|---|---:|---:|---:|---|
| 1ª | 3,5166 | 1,1981 | 2,935× | `resultados/paralelismo_qr.txt` (saída completa, com os tempos de cada repetição) |
| 2ª | 3,4688 | 1,1958 | 2,901× | `saidas/benchmark_qr.json` (sobrescrito a cada execução) |

As duas execuções, com os mesmos parâmetros, ficaram a cerca de 1% uma da outra; o ganho é de ~66% menos tempo.

### 5.4 Paralelismo sintético: SHA-256

```powershell
py -u .\testes\benchmark_paralelo.py --lotes 24 --iteracoes 50000 --processos 4 --repeticoes 5
```

Compara lotes **fictícios e determinísticos**, validando a igualdade dos hashes, e salva `testes/resultados_paralelo.csv`. É um teste complementar; a tarefa real do sistema é a geração de QR Codes (5.3).

**Resultado registrado** (`resultados/paralelismo_sha256.txt`): mediana sequencial **0,4169 s**, paralela **0,1762 s**, **speedup 2,366×** com 4 processos. Ambiente: notebook Linux (kernel 6.8), Intel Core i7-1255U, 12 CPUs lógicas, 16 GB de RAM, Python 3.10, fora do Docker. **Atenção:** esse ambiente difere do usado nos benchmarks HTTP e de QR Codes (Windows + Docker Desktop), portanto os números não devem ser comparados diretamente.

O teste `py .\testes\teste_paralelismo.py` confirma que a execução com `ProcessPoolExecutor` devolve exatamente os mesmos hashes da execução sequencial.

### 5.5 Recuperação após indisponibilidade dos consumidores

Com **estoque limpo** e dois workers configurados:

```powershell
docker compose stop worker-processador
py -u .\testes\teste_falhas.py --criar 10
# Opcional: observe as mensagens em http://localhost:15672
docker compose start worker-processador
py -u .\testes\teste_falhas.py --verificar
```

**Resultado registrado:** dez reservas processadas após o retorno dos workers; estoque final com **40 disponíveis, 10 reservados e 0 vendidos**, `invariante_ok: true`.

### 5.6 Continuidade com falha de um consumidor

Com dois workers, estoque limpo e a carga de 100 clientes em andamento, interrompa **um** deles em outro terminal:

```powershell
docker compose ps -a
docker kill ingressos-worker-processador-1
```

O nome do container pode variar; confira antes com `docker compose ps -a`. Ao final, verifique `/estoque` e os logs. No experimento registrado, o worker interrompido apareceu como `Exited (137)`, o outro permaneceu ativo e o ensaio terminou em **7,617 s**, com **50 vendas, 50 sem estoque e invariante preservada**.

**Limites da comprovação:** os resultados demonstram recuperação após indisponibilidade e continuidade com consumidor interrompido, **mas não comprovam diretamente a reentrega de uma mensagem recebida e não confirmada antes do `ack`**. A arquitetura do compose também **não oferece failover automático de PostgreSQL ou RabbitMQ**.

### 5.7 Benchmark de escala: cenários × workers

```powershell
py -u .\testes\benchmark_estoque.py --cenarios 50:100 300:1000 --workers 1 2 4 --repeticoes 3
```

Cada cenário é um par `ingressos:clientes`. Para cada quantidade de workers, o script executa `docker compose up -d --scale worker-processador=N`, espera os N consumidores aparecerem conectados à fila `pedidos.v1` no RabbitMQ e, para cada cenário, apaga pedidos, reservas e outbox, define o estoque e roda o teste de concorrência. Uma linha por execução vai para `testes/resultados_estoque.csv`. Ao final, o sistema volta para 50 ingressos e 2 workers (`--restaurar`, `--restaurar-workers`). **Apaga os pedidos existentes: use só em ambiente de teste.**

**Resultado registrado** (`resultados/benchmark_escala.txt`; mediana de 3 repetições; Ubuntu 22.04, Intel Core i7-1255U com 12 CPUs lógicas, 16 GB de RAM, Docker Engine 28.1.1):

| Cenário | 1 worker | 2 workers | 4 workers |
|---|---:|---:|---:|
| 50 ingressos / 100 clientes | 11,097 s | 6,043 s (1,84×) | 3,729 s (2,98×) |
| 300 ingressos / 1000 clientes | 79,342 s | 40,685 s (1,95×) | 27,242 s (2,91×) |

**Interpretação:** de 1 para 2 workers o ganho é quase linear (1,84× e 1,95×), o que indica que o consumo da fila era o gargalo. Com 4 workers o speedup fica em ~2,9× (eficiência de ~73%): o gargalo passa para outro componente. A hipótese, ainda não verificada, é o gerenciador de estoque (um único processo uvicorn) e a atualização da mesma linha `pista` do PostgreSQL por todas as reservas. No cenário pequeno o custo fixo de cada compra (polling do cliente e publicação da outbox) pesa mais, por isso o ganho com 2 workers é menor que no cenário de 1000 clientes. Este ambiente (Linux) difere do usado em 5.2 (Windows + Docker Desktop), o que explica a diferença de tempos absolutos entre as duas tabelas.

## 6. Operação, segurança e limitações

- **Não há pagamento financeiro real:** o worker simula a aprovação de pagamentos.
- **Não há reserva de assentos numerados:** o estoque é por setor e quantidade.
- **Não há deploy distribuído entre duas máquinas nesta versão:** o arquivo `docker-compose.yml` executa os serviços em containers separados de uma mesma máquina.
- **Credenciais de laboratório:** altere senhas e `INTERNAL_TOKEN` antes de qualquer exposição a outra rede.
- **Banco e broker como pontos únicos de falha:** o compose não configura replicação ou failover.
- **Tentativas e quarentena:** em erro temporário (estoque indisponível, timeout, HTTP 5xx) o worker faz `nack` e a mensagem passa pela fila de retry durável (TTL de 2 s) antes de voltar à fila principal. O número de tentativas é lido do cabeçalho `x-death` do RabbitMQ; ao atingir `MAX_RETRIES` (padrão: 5), ou em erro permanente (HTTP 4xx ou mensagem malformada), a mensagem é publicada com confirmação na fila durável `pedidos.dlq.v1`, o pedido é marcado com `status = erro` e só então a original recebe `ack`. **Nenhuma mensagem é descartada.** As mensagens em quarentena podem ser inspecionadas no console do RabbitMQ, com o motivo no cabeçalho `x-motivo-quarentena`.
- **Validade de reserva:** padrão de 180 segundos; expiradas antes da confirmação retornam ao estoque.
- **Observabilidade:** consulte `docker compose logs`, a API, a página RabbitMQ e os artefatos em `resultados/`.

## 7. Evidências e uso de IA

Todas as evidências estão em UTF-8:

| Arquivo | O que comprova | Seção |
|---|---|---|
| `resultados/worker{1,2,4}_teste{1..5}.txt` | Saída completa das 15 execuções de 100 clientes: 50 vendidos, 50 sem estoque, invariante preservada | 5.1, 5.2 |
| `testes/resultados_http.csv` | Tempos do benchmark HTTP com 1, 2 e 4 workers | 5.2 |
| `resultados/paralelismo_qr.txt`, `saidas/benchmark_qr.json` | Geração de QR Codes sequencial × 4 processos, com o tempo de cada repetição | 5.3 |
| `resultados/paralelismo_sha256.txt`, `testes/resultados_paralelo.csv` | Benchmark sintético SHA-256 | 5.4 |
| `resultados/logs_recuperacao.txt`, `resultados/estoque_recuperacao.json`, `resultados/outbox_recuperacao.txt` | Pedidos criados com os workers parados e processados depois da retomada; outbox sem pendências | 5.5 |
| `resultados/logs_falha_worker.txt`, `resultados/containers_falha.txt`, `resultados/estoque_falha.json` | Worker morto durante a carga (`Exited (137)`), o outro continuou; estoque final correto | 5.6 |
| `resultados/benchmark_escala.txt`, `testes/resultados_estoque.csv` | Cenários 50/100 e 300/1000 com 1, 2 e 4 workers | 5.7 | As imagens PNG dos QR Codes são geradas localmente em `saidas/seq/` e `saidas/par/` e não são versionadas.

O uso de IA (ChatGPT e Claude Code) na **depuração dos testes, correções de código e atualização documental** está documentado em [`Log_Uso_IA.md`](Log_Uso_IA.md).
