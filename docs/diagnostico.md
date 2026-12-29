## Diagnóstico da v1

A referência é `a1aedd7`, com a aplicação e o simulador originais. As medições de desenvolvimento usaram as dependências fixadas pelo starter e nginx 1.26.3 com a configuração da borda preservada, exceto endpoints locais de teste. Não são medições de uma execução do Docker Compose. A suíte de caracterização separada passou **8/8** pela borda: quatro respostas completas e quatro entradas inválidas.

Comandos equivalentes para repetir em um Compose limpo (o serviço de teste registra as chamadas por ordem mais recente):

```bash
edge=http://localhost:8000
fake=http://localhost:8090
ticket='{"ticket_id":"TK-00042","text":"Meu pedido #481516 de fone de ouvido bluetooth não chegou e está atrasado. Preciso de retorno urgente."}'
ask() {
  curl -sS -N -w '\nHTTP %{http_code} TTFB %{time_starttransfer}s total %{time_total}s\n' \
    -H 'Content-Type: application/json' -d "$2" "$edge/$1"
}
reset() { curl -fsS -X POST "$fake/admin/reset"; }
calls() { curl -fsS "$fake/admin/calls"; }
```

| Dor observada | Comando que a evidencia | Causa |
| --- | --- | --- |
| Relatório do mês não termina na borda | `reset; ask reports/topics '{"start":"2026-08-01","end":"2026-08-31"}'; calls; sleep 10; calls` → HTTP **504 em 30,014 s**. Havia 4 chamadas `topics` registradas ao cair a conexão, 5 após 10 s; os tokens de entrada acumulados passaram de 26.631 para 33.275. | `helpdesk/report.py:15–18` chama o modelo sequencialmente em lotes de 150 e só retorna o relatório depois de agregar todos os resultados; `edge/nginx.conf:21` limita a espera sem dados a 30 s. |
| Sugestão demora sem mostrar texto | `reset; ask tickets/reply-suggestion "$ticket"; calls` → HTTP **200 em 15,956 s**, com o corpo entregue junto aos cabeçalhos. Uma chamada Anthropic `large`, sem stream, 606 tokens de saída. | `helpdesk/suggestion.py:6` recebe o resultado inteiro de uma chamada comum em `helpdesk/llm.py:20`; a rota em `main.py:20–22` devolve um único JSON, sem streaming. |
| Instabilidade deixa parte do helpdesk sem serviço | Injetar `error_500` na Anthropic pelo comando abaixo; rodar sugestão, classificação, e `calls`. A sugestão devolveu **500 em 1,420 s** (três tentativas Anthropic); a classificação continuou em **200 em 1,085 s** pela OpenAI. | Cada feature se prende a um só SDK e modelo. `helpdesk/llm.py:8–9` não define timeout ou retry; os SDKs da v1 têm dois retries e timeout de leitura de 600 s, além de não haver destino alternativo. |
| Não há troca de modelo por configuração em execução | Em uma cópia descartável da v1, rodar classificação e consultar `calls`, editar `CLASSIFICATION_MODEL`, repetir sem reinício, reconstruir/reiniciar a aplicação e repetir. | `helpdesk/config.py:10` grava o modelo em código, importado pela aplicação no início, e o Dockerfile incorpora o pacote na imagem. |

```bash
reset
curl -fsS -H 'Content-Type: application/json' -d '{"provider":"anthropic","mode":"error_500"}' "$fake/admin/failures"
ask tickets/reply-suggestion "$ticket"
ask tickets/classification "$ticket"
calls
reset
```

No teste isolado de troca, a primeira classificação e a chamada depois de editar a cópia **sem reiniciar** registraram `gpt-fake-large`, HTTP 200 e 1.076 ms no provider. Após reiniciar a aplicação da cópia, apareceu `gpt-fake-mini`, HTTP 200 e 374 ms no provider. A alteração foi somente na cópia descartável; o código da referência ficou intacto.

Sem falha, classificação e extração responderam 200 em 1,084 s e 1,234 s nessa mesma passagem pela borda.

### Resultados observados pela borda de desenvolvimento

- Classificação: HTTP 200 em 1.084s; extração: HTTP 200 em 1.234s.
- Sugestão: HTTP 200 em 15.956s, com o primeiro byte só no fim.
- Anthropic em falha: sugestão HTTP 500 em 1.420s; classificação HTTP 200 em 1.085s.
- Relatório mensal: HTTP 504 em 30.014s. O provider continuou a receber chamadas depois que a borda encerrou.
- As [chamadas e resultados completos](diagnostico-v1.json) foram capturados no mesmo ensaio.
