# Relatório de Uso de Inteligência Artificial — Entrega 2
## Apoio aos testes e à correção de falhas

### 1. Objetivo

Este relatório documenta o uso do ChatGPT como ferramenta de apoio técnico durante a **execução dos testes, a identificação de erros e a correção de falhas** no projeto de Sistema Distribuído de Venda de Ingressos.

A atuação da inteligência artificial concentrou-se na interpretação das mensagens de erro, na sugestão de ajustes de código, na orientação dos procedimentos de teste e na análise dos resultados obtidos. Este documento **não abrange a criação inicial da arquitetura nem a implementação original do sistema**.

### 2. Identificação e correção de falhas

#### 2.1. Erro na criação do esquema do PostgreSQL

**Problema identificado:** na inicialização do banco de dados, uma restrição definida no arquivo `schema.sql` referenciava incorretamente uma coluna:

```sql
CHECK(initial >= 0)
```

A coluna do esquema, porém, chamava-se `inicial`.

**Auxílio da IA:** o ChatGPT identificou a divergência entre os identificadores e indicou a correção:

```sql
CHECK(inicial >= 0)
```

**Procedimento adotado:** a restrição foi corrigida e os volumes de teste foram recriados para reaplicar o esquema.

**Resultado:** o PostgreSQL passou a inicializar o esquema corretamente, permitindo prosseguir com os testes.

#### 2.2. Falha na validação da publicação no RabbitMQ

**Problema identificado:** durante os testes, a API lançava uma exceção de publicação não confirmada por interpretar o retorno da chamada `basic_publish()` como um valor booleano obrigatório:

```python
ok = channel.basic_publish(...)
if not ok:
    raise RuntimeError('Publicação não confirmada pelo RabbitMQ')
```

**Auxílio da IA:** o ChatGPT explicou que essa verificação booleana podia classificar incorretamente uma publicação como falha. Foi sugerida a retirada da condição e a manutenção da confirmação de publicação por meio de:

```python
channel.confirm_delivery()
```

**Procedimento adotado:** a verificação inadequada foi removida, mantendo-se o mecanismo de confirmação do canal.

**Resultado:** a exceção decorrente da avaliação incorreta do retorno deixou de bloquear o fluxo. A validação completa exigiu ainda corrigir a outbox, conforme a seção seguinte.

#### 2.3. Reprocessamento de pedidos por registros pendentes na outbox

**Problema identificado:** após o ajuste anterior, o teste de concorrência ainda apresentava demora e repetição de publicações. A consulta ao PostgreSQL revelou registros da tabela `outbox` sem a data de publicação preenchida. O dispatcher, portanto, continuava selecionando mensagens já enviadas.

**Auxílio da IA:** com base nas saídas e no código da função `dispatch()`, o ChatGPT identificou a ausência da atualização de `publicado_em` após a publicação e orientou a restaurar a instrução:

```sql
UPDATE outbox
SET publicado_em = NOW()
WHERE id = %s
```

Também foi mantida a seleção transacional de registros com `FOR UPDATE SKIP LOCKED`, evitando que seleções concorrentes trabalhassem sobre as mesmas linhas bloqueadas.

**Procedimento adotado:** a função `dispatch()` da API foi corrigida; a imagem da API foi reconstruída e o ambiente de teste foi reinicializado.

**Resultado:** o teste com cinco clientes foi concluído com sucesso e a consulta posterior identificou **zero registros pendentes de publicação** na outbox.

### 3. Validação das correções com teste de concorrência

Após as correções, o ChatGPT orientou a ampliar o ensaio para **100 clientes concorrentes** e verificar os resultados da compra, a conservação do estoque e as pendências de publicação.

O teste retornou:

| Indicador | Resultado |
|---|---:|
| Clientes simulados | 100 |
| Estoque inicial | 50 ingressos |
| Vendas confirmadas | 50 |
| Solicitações sem estoque | 50 |
| Duração | 5,227 s |
| Invariante do estoque | Preservada |
| Registros pendentes na outbox | 0 |

A execução terminou sem *overselling*, mantendo a igualdade `inicial = disponível + reservado + vendido`.

**Papel da IA:** recomendar comandos de verificação, interpretar as respostas da aplicação e confirmar, com base nas saídas apresentadas, que o cenário testado já não reproduzia as falhas identificadas.

### 4. Apoio à execução e à análise dos benchmarks

O ChatGPT orientou a avaliação do desempenho em configurações com **1, 2 e 4 workers**, com cinco repetições em cada cenário e reinicialização do estoque entre os ensaios. Também sugeriu o uso de `Tee-Object` no PowerShell para salvar separadamente as saídas dos testes.

| Configuração | Tempo mediano | Vazão estimada |
|---|---:|---:|
| 1 worker | 8,328 s | 12,01 clientes/s |
| 2 workers | 4,895 s | 20,43 clientes/s |
| 4 workers | 3,647 s | 27,42 clientes/s |

**Papel da IA:** orientar a coleta organizada dos dados, esclarecer a diferença entre `clientes/s`, `pedidos/s` e `vendas/s`, interpretar as medianas e calcular os ganhos relativos de desempenho.

Essas medições foram produzidas pelos testes executados no ambiente local; a IA apenas auxiliou na interpretação. **Não foram necessárias novas correções de código nessa etapa.**

### 5. Apoio ao teste de paralelismo

O ChatGPT orientou a execução do teste de geração de **50 ingressos com QR Code**, comparando execução sequencial com quatro processos paralelos, em cinco repetições.

Durante a execução, o PowerShell exibiu mensagens do Docker classificadas como `NativeCommandError`, além de caracteres acentuados com codificação incorreta.

**Papel da IA:** explicar que a classificação de mensagens enviadas ao `stderr` não significava, por si só, falha do programa; orientar a conferência do resultado final e do arquivo JSON gerado.

Os resultados apresentados foram:

| Métrica | Valor |
|---|---:|
| Ingressos gerados | 50 |
| Repetições | 5 |
| Processos paralelos | 4 |
| Tempo sequencial mediano | 3,5166 s |
| Tempo paralelo mediano | 1,1981 s |
| Speedup | 2,935× |

O teste foi concluído com sucesso, **sem alteração do código de geração de QR Codes** durante essa etapa.

### 6. Apoio aos testes de tolerância a falhas

#### 6.1. Recuperação após interrupção dos consumidores

Sob orientação do ChatGPT, os dois workers foram interrompidos, dez pedidos de reserva foram enviados e, em seguida, os consumidores foram reativados. O script de verificação retornou:

```text
PASSOU: mensagens recebidas após retomada sem quebrar o estoque
```

| Indicador | Resultado |
|---|---:|
| Pedidos enviados | 10 |
| Ingressos disponíveis | 40 |
| Ingressos reservados | 10 |
| Ingressos vendidos | 0 |
| Invariante do estoque | Preservada |

**Papel da IA:** fornecer a sequência de comandos, interpretar o resultado e esclarecer que os ingressos estavam **reservados**, não vendidos.

#### 6.2. Interrupção de um worker durante um cenário de carga

Em outro experimento, dois workers estavam disponíveis inicialmente e um deles foi interrompido. A inspeção posterior apresentou o primeiro container como `Exited (137)` e o segundo como ativo (`Up`). O teste concluiu 100 solicitações em **7,617 segundos**, com **50 vendas** e **50 recusas por falta de estoque**, preservando a invariante.

**Papel da IA:** orientar os comandos de inspeção dos containers e do estoque e ajudar na interpretação dos registros. Foi esclarecido que o resultado demonstra continuidade do processamento após indisponibilidade de um consumidor, mas **não comprova, isoladamente, a reentrega de uma mensagem interrompida antes do `ack`**.

Não foram realizadas novas correções de código durante os testes de tolerância a falhas.

### 7. Síntese das contribuições da IA

| Etapa | Tipo de auxílio | Resultado observado |
|---|---|---|
| Esquema PostgreSQL | Identificação de erro e sugestão de correção SQL | Banco inicializado corretamente |
| Publicação RabbitMQ | Diagnóstico de verificação inadequada de `basic_publish()` | Eliminação da exceção indevida |
| Transactional Outbox | Identificação e correção da atualização de `publicado_em` | Zero publicações pendentes ao final do teste |
| Teste de concorrência | Orientação de execução e validação | 100 clientes, 50 vendas, sem overselling |
| Benchmarks com workers | Organização e interpretação das medições | 15 execuções analisadas |
| Paralelismo de QR Codes | Interpretação de mensagens do terminal e dos resultados | Speedup de 2,935× |
| Recuperação de consumidores | Orientação dos testes e análise do estoque | Dez reservas processadas após retomada |
| Interrupção de um worker | Orientação de inspeção e análise das limitações | Continuidade operacional demonstrada |

### 8. Considerações finais

A inteligência artificial foi utilizada como **apoio à depuração e à validação experimental**, principalmente na correção de uma restrição SQL e de problemas no fluxo de publicação de mensagens da API.

Após esses ajustes, o ChatGPT auxiliou na execução organizada dos testes, no registro das evidências e na interpretação dos resultados de concorrência, desempenho, paralelismo e tolerância a falhas.

As alterações sugeridas foram aplicadas e verificadas por meio de comandos executados no ambiente local, resultados dos scripts, consultas ao PostgreSQL e inspeção dos containers. O uso da IA não substituiu a execução dos experimentos nem a verificação técnica dos resultados.

### 9. Revisão do projeto enviado e atualização da documentação

**Material analisado:** arquivo `projeto-ingresso-distribuido(2).zip`, contendo os serviços da API, worker, gerenciador de estoque, módulos compartilhados, testes, `docker-compose.yml`, `README.md` antigo, resultados CSV/JSON e registros de execução.

**Solicitação à IA:** atualizar o README para corresponder à versão efetivamente entregue, preservando o histórico de ajuda nos testes e nas correções do código. A análise documental **não foi um novo teste de execução dos containers**.

**Problemas documentais identificados:**

- O README original ainda apresentava a arquitetura *single-node* da primeira etapa (`ThreadingHTTPServer`, `queue.Queue`, três threads e `Thread reaper`), enquanto o ZIP recebido contém uma arquitetura com FastAPI, RabbitMQ, PostgreSQL e serviços separados em containers.
- O comando antigo `python concorrencia.py` e as referências a `fila_pedidos.py` não correspondiam aos arquivos Python presentes na versão enviada.
- O guia `INICIO_RAPIDO_WINDOWS.md` incluía referência a arquivos `compose.servidor.yml`, `compose.worker.yml` e `compose.misto.yml`, que **não aparecem no ZIP analisado**.
- A coluna do CSV `vazao_pedidos_s` calcula `clientes / duração`; o README atualizado distingue **vazão de clientes/s** de mensagens internas/s.

**Apoio prestado pela IA:**

1. Conferiu a estrutura e leu os arquivos de código relevantes para descrever o fluxo real de API → outbox → RabbitMQ → workers → gerenciador de estoque → PostgreSQL.
2. Atualizou os comandos do README para os scripts e caminhos presentes no projeto, incluindo a diferença entre caminhos no host e no container Docker.
3. Conferiu o arquivo `testes/resultados_http.csv`, mantendo as primeiras cinco repetições de cada cenário na comparação padronizada de benchmark e identificando uma execução adicional de dois workers.
4. Incorporou o resultado do experimento de QR Codes e os testes de tolerância a falhas já registrados, explicitando as limitações das evidências.
5. Documentou cautelas de segurança e operação, incluindo perda de volumes com `docker compose down -v`, ausência de failover de banco/broker e caráter simulado do pagamento.

**Alterações realizadas nesta etapa:** atualização de documentação (`README.md` e deste `log_uso_ia.md`). **Nenhum arquivo `.py`, SQL ou `docker-compose.yml` foi modificado nesta revisão**, e não foram inventados novos resultados de teste.

**Resultado:** README compatível com o código e com as evidências presentes no arquivo enviado, disponibilizado em Markdown para substituição no repositório.


## Refatoração conservadora dos serviços (27/11/2026)

A IA auxiliou na reorganização do código fornecido, sem modificar deliberadamente os contratos HTTP ou as filas. Foram extraídas funções auxiliares para validar pedidos com bloqueio transacional, atualizar o estoque e publicar lotes da outbox. O worker teve o tratamento de `ack`/`nack` consolidado e imports não usados removidos. O objetivo foi reduzir duplicações e melhorar a legibilidade, preservando o processamento assíncrono, os controles de concorrência e a idempotência.

A refatoração foi submetida a verificações estáticas e testes locais disponíveis. Os testes distribuídos com Docker, RabbitMQ e PostgreSQL devem ser repetidos no ambiente do projeto antes do merge.


## Revisão de conformidade com a rubrica — Claude Code (29/11/2026)

**Ferramenta:** Claude Code (Claude Opus 5.5), executado no terminal com acesso de leitura e escrita ao repositório.

### Prompts enviados

1. *"Essas são as rubricas que o professor disponibilizou [...] Consegue verificar se está tudo em conformidade?"*, acompanhado das 8 rubricas de avaliação e do enunciado da Entrega 2.
2. *"Além disso, é mais seguro ter arquivos com comando para executar o programa né? pensando em segurança e etc?"*
3. *"Antes vamos corrigir o que encontramos."*

### O que a IA identificou (análise estática; o sistema não foi executado nessa etapa)

- O arquivo `dasdas` (saída de `git diff --stat`) tinha sido versionado por engano.
- Os arquivos de `resultados/` estavam em UTF-16 ou UTF-8 com BOM, gerados pelo `Tee-Object` do PowerShell. O GitHub exibia parte deles como binário, e os acentos estavam corrompidos (`Repeti├º├úo`).
- O README afirmava que o worker definia `MAX_RETRIES`, mas a variável não existia: erros temporários eram reprocessados indefinidamente e erros permanentes eram **descartados** com `ack`.
- Os números do benchmark de QR Codes no README (2,935×) divergiam de `saidas/benchmark_qr.json` (2,901×), porque o JSON foi sobrescrito por uma segunda execução.
- `INICIO_RAPIDO_WINDOWS.md` citava arquivos `compose.*.yml` inexistentes.
- `testes/teste_paralelismo.py` comparava a versão sequencial com ela mesma, sem testar paralelismo.
- `testes/modelo_resultados.csv` continha apenas o marcador `EXEMPLO_PREENCHER`, e o benchmark SHA-256 não tinha resultados.
- O `.gitignore` ignorava `*.csv` e `saidas/`, impedindo versionar novos resultados.

### Alterações aceitas e aplicadas

| Alteração | Justificativa |
|---|---|
| Remoção de `dasdas` e `testes/modelo_resultados.csv` | Arquivos sem função no projeto. |
| Conversão de `resultados/` para UTF-8, com recuperação dos acentos (reinterpretação de CP850 → UTF-8) | Permitir que o professor leia as evidências no GitHub. O conteúdo dos logs não foi alterado. |
| `MAX_RETRIES` (padrão 5) e fila de quarentena durável `pedidos.dlq.v1` em `worker.py` e `shared/rabbit.py` | Evitar retry infinito e perda de mensagens com erro permanente. A contagem usa o cabeçalho `x-death` que o RabbitMQ adiciona a cada dead-letter; a publicação na DLQ usa `confirm_delivery()`, e o `ack` da mensagem original só ocorre depois dela. O pedido é marcado como `erro` para o cliente não esperar indefinidamente. |
| `teste_paralelismo.py` passa a comparar `map` sequencial com `ProcessPoolExecutor` | O teste antigo não exercitava a versão paralela. |
| Execução do benchmark SHA-256 (`resultados/paralelismo_sha256.txt`) | Preencher uma seção do README que não tinha números; o ambiente (Linux, i7-1255U) foi documentado por ser diferente do usado nos outros benchmarks. |
| README: tabela com as duas execuções de QR Codes, remoção de termos como "ZIP" e "cópia enviada", link para este arquivo | Manter o README consistente com o repositório. Os números das duas execuções foram mantidos, sem escolher o "melhor". |
| `.gitignore` passa a ignorar só `saidas/seq/` e `saidas/par/` | Permitir versionar CSVs e JSONs de resultados. |

**Verificação:** a nova lógica do worker foi testada dentro da imagem Docker do worker, com um canal RabbitMQ simulado, cobrindo cinco casos: 1ª tentativa com falha → `nack`; 5ª tentativa → quarentena + `ack`; HTTP 409 → quarentena; mensagem malformada → quarentena; sucesso → `ack`. O teste ponta a ponta com RabbitMQ real ainda deve ser repetido pela equipe.

### Sugestões adiadas pela equipe

- Scripts de execução (`scripts/*.ps1`) e ajustes de segurança no `docker-compose.yml` (credenciais obrigatórias em vez de valores padrão e porta da API presa a `127.0.0.1`): a equipe decidiu corrigir primeiro os problemas encontrados.
- Análise de gargalo do benchmark, curva de speedup com 1/2/4/8 processos e demonstração de reentrega de mensagem sem `ack`: dependem de novas execuções no ambiente da equipe.

### Continuação da sessão (29/11/2026)

**Prompts relevantes:** *"mas ta com docker compose ne? quero rodar para testar"*; *"quero que seja assim, 50 ingressos 100 pessoas, 300 ingressos 1000 pessoas [...] para mostrar a eficiência do paralelismo, faz sentido?"*; *"antes de comitar vamos remover tudo que não está sendo usado?"*; além de pedidos de explicação sobre os testes, os números do benchmark e um deck de slides para a apresentação.

| Etapa | O que a IA fez | Decisão da equipe |
|---|---|---|
| Execução com Docker Compose | Subiu o sistema e rodou o teste de 100 clientes (50 vendidos, 50 sem estoque, outbox sem pendências) e os testes de retry (estoque fora por ~6 s: concluiu na 4ª tentativa) e de quarentena (estoque fora por 15 s: `pedidos.dlq.v1`, status `erro`). | Aceito. A equipe repetiu a demo e, ao ver um pedido ir para a quarentena por religar o estoque tarde demais, aumentou `MAX_RETRIES` no `.env` local para a apresentação. |
| Benchmark de escala | A proposta inicial era variar só o tamanho do estoque. A IA observou que isso mede carga, não paralelismo, e sugeriu cruzar os cenários pedidos com 1, 2 e 4 workers. Criou `testes/benchmark_estoque.py`, que escala os workers, espera os consumidores conectarem ao RabbitMQ, zera o banco a cada execução e restaura o estado da demo no fim. | Aceito com o ajuste. Resultado: speedup de 1,95× com 2 workers e 2,91× com 4 no cenário de 1000 clientes (seção 5.7 do README). |
| Interpretação do gargalo | Explicou speedup e eficiência e por que o ganho desacelera com 4 workers. | Mantido como **hipótese** (gerenciador de estoque com um único processo e linha única `pista` no banco). A confirmação com `docker stats` foi oferecida e não realizada. |
| Limpeza de código | `pyflakes` e `vulture` acharam 4 imports não usados, removidos. As funções que o `vulture` marcou como mortas eram rotas FastAPI (falso positivo) e foram mantidas. | Aceito. |
| Apresentação | Gerou um deck de slides e um roteiro em texto. | O deck foi reduzido de 14 para 10 slides a pedido da equipe, e o roteiro em arquivo foi descartado em favor de orientações para uma apresentação em formato de conversa. |
