# Helpdesk: da integração frágil à arquitetura resiliente

## Visão geral

O helpdesk preserva as quatro capacidades do starter e passa a chamá-las por nome lógico. O gateway traduz OpenAI e Anthropic e mantém as credenciais, os limites e as políticas de resiliência fora da aplicação. Se o primário falha transitoriamente, o gateway repete de forma limitada e usa um modelo equivalente de outro provider; só usa mini nas três capacidades em que a degradação é aceitável.

Classificação e extração são síncronas, a sugestão chega por SSE e o relatório mensal fica disponível via consulta assíncrona.

## Diagnóstico da v1

Os comandos, medições e causas do starter estão registrados em [Diagnóstico e evidências](docs/diagnostico.md). O quadro abaixo é o mapa das quatro dores:

| Dor | Origem |
|---|---|
| Relatório mensal não chega ao cliente | `report.py` processa 34 lotes sequenciais; a borda encerra depois de 30 s sem bytes. |
| Sugestão só aparece ao fim | `suggestion.py` usa uma chamada sem streaming e `main.py` só devolve o corpo integral. |
| Parte do helpdesk para quando um fornecedor falha | `llm.py` instancia clientes físicos sem destino alternativo e usa os retries padrão dos SDKs. |
| Trocar modelo exige rebuild | `config.py` fixa o modelo, a feature consome essa constante e o Dockerfile copia o código para a imagem. |

- Classificação: HTTP 200 em 1.084s; extração: HTTP 200 em 1.234s.
- Sugestão: HTTP 200 em 15.956s, com o primeiro byte só no fim.
- Anthropic em falha: sugestão HTTP 500 em 1.420s; classificação HTTP 200 em 1.085s.
- Relatório mensal: HTTP 504 em 30.014s. O provider continuou a receber chamadas depois que a borda encerrou.

## Como rodar

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://localhost:8000/health
python tests/acceptance.py
python -m unittest discover -s metrics -v
python metrics/measure.py app/helpdesk main
```

Nos checkouts `v1-coupled` e `v2-decoupled`, o teste do contrato síncrono histórico é `python tests/characterization/check.py`. Na main, use o teste `tests/acceptance.py` para os fluxos novos. A suíte de caracterização fica mantida sem alteração para facilitar comparação. A suíte nova provoca falhas só nos simuladores locais e deve rodar numa instância de teste sem outros clientes; para repetir o teste de governança antes de 60 s, reinicie o gateway.

## Métrica

- [v1](metrics/results/v1-coupled.svg): `llm` está na zona de dor (Ca 4, Ce 1, I 0,20, D 0,80); ele recebe chamadas de várias features e conhece detalhes físicos.
- [v2](metrics/results/v2-decoupled.svg): o adaptador único tem Ca 1, Ce 2, I 0,67, D 0,33. O único dependente é `main`; as dependências do adaptador são a configuração e o contrato de falhas da porta.
- [main](metrics/results/main.svg): `jobs` (I 0,75) orquestra o relatório sem reintroduzir SDKs ou dependência das features para o cliente HTTP. As exceções `config` e `schemas` são discutidas no [ADR 0006](docs/adr/0006.md). A abstração `ports` tem A 0,50 e não é exceção.
- [Plano e piloto](docs/refactoring-plan.md). Recalcule a v1 com `git worktree add ../v1 v1-coupled` e `python metrics/measure.py ../v1/app/helpdesk v1-coupled` a partir da main.

## Tabela de capacidades

| Capacidade | Feature | Primário | Equivalente | Mini | Tentativas máximas P/T/M |
|---|---|---|---|---|---|
| classification | F1 | gpt-fake-large | claude-fake-large | gpt-fake-mini | 2/1/1 |
| suggestion | F2 | claude-fake-large | gpt-fake-large | claude-fake-mini | 2/1/1 |
| topics | F3 | claude-fake-large | gpt-fake-large | claude-fake-mini | 2/1/1 |
| extraction | F4 | gpt-fake-large | claude-fake-large | proibido | 2/1/0 |

Os retries transitórios têm backoff de 0,2 s. Os destinos de F1 e F4 têm prazo de 2,7 s por tentativa; F2 usa 3 s de espera por atividade; F3 tem prazo por tentativa definido no gateway e prazo total do trabalho de 55 s. Nunca há retry no meio de um stream que já emitiu texto.

## Tabela de fallback

| Sem large | Resultado |
|---|---|
| F1 | Mini, HTTP 200 se a classificação é válida; 503 se indisponível. |
| F2 | Mini antes do primeiro trecho; HTTP 200 e evento `end` quando conclui, ou evento `error` no stream quando não conclui. |
| F3 | Mini por lote; 202 seguido de 303 para o relatório completo, ou estado `failed` com motivo. |
| F4 | HTTP 503; não dispara troca a partir de resultado fraco. |

## Fluxos

```sh
E=http://localhost:8000
T='{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou, urgente"}'
curl -s -H 'Content-Type: application/json' -d "$T" "$E/tickets/classification"
curl -sN -H 'Content-Type: application/json' -d "$T" "$E/tickets/reply-suggestion"
curl -s -H 'Content-Type: application/json' -d "$T" "$E/tickets/extraction"
curl -si -H 'Content-Type: application/json' -d '{"start":"2026-08-01","end":"2026-08-31"}' "$E/reports/topics"
# Copie o Location da resposta 202; quando retornar 303, -L segue para o relatório.
curl -siL "$E/reports/topics/status/<id>"
```

## Troca de modelo

Em `gateway/config.json`, por exemplo em `capabilities.classification.routes[0]`, selecione o par `provider: anthropic` e `model: claude-fake-large`, e ajuste o equivalente para o outro provider. Execute `docker compose restart gateway` sem reconstruir a app. Faça nova classificação e veja o modelo chamado em `curl -s http://localhost:8090/admin/calls`. Use `docker compose ps app` antes e depois para conferir que o contêiner da app permaneceu ativo.

## Roteiro de governança

```sh
G=http://localhost:8070/generate
BODY='{"capability":"classification","message":"TASK: classify\nMeu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s http://localhost:8090/admin/calls
curl -si -H 'Authorization: Bearer helpdesk-budget-local' -H 'Content-Type: application/json' -d "$BODY" "$G"
curl -s http://localhost:8090/admin/calls    # igual ao anterior (429 budget_exhausted)
curl -si -H 'Authorization: Bearer helpdesk-rate-local' -H 'Content-Type: application/json' -d "$BODY" "$G"
curl -s http://localhost:8090/admin/calls    # uma chamada nova
curl -si -H 'Authorization: Bearer helpdesk-rate-local' -H 'Content-Type: application/json' -d "$BODY" "$G"
curl -s http://localhost:8090/admin/calls    # sem nova chamada (429 rate_limit_exhausted)
```

## Mapa de decisões

| ADR | Nível | Decisão |
|---|---|---|
| [0001](docs/adr/0001.md) | solução | Gateway à frente dos providers. |
| [0002](docs/adr/0002.md) | software | Quatro nomes lógicos e mapa editável. |
| [0003](docs/adr/0003.md) | solução | Síncrono, SSE e pedido assíncrono conforme o consumidor. |
| [0004](docs/adr/0004.md) | solução | Fallback técnico e degradação seletiva. |
| [0005](docs/adr/0005.md) | corporativa | Governança de consumo por chave. |
| [0006](docs/adr/0006.md) | software | Régua AST e exceções estáveis. |
