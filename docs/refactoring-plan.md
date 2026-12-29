# Plano de refatoração

## Critério de pronto

Caracterização HTTP idêntica nas duas tags; nenhum modelo ou credencial física em app na v2; um único cliente concreto no ponto de composição. Na main, nenhum componente ativo na zona de dor. Três medições comparáveis com a mesma régua. Antes de entregar, repetir os cenários pela borda num clone limpo.

## Alvos

| Componente da v1 | Estratégia |
|---|---|
| llm | Inversão: porta estrutural e adaptador HTTP; só a raiz monta o cliente. |
| classification, extraction, suggestion e report | Composição: modelo entra por parâmetro, mantendo regras e esquemas. |
| config | Remover modelos e credenciais físicas; manter configurações estáveis de integração e dados. |
| tickets, schemas | Preservar a leitura e os formatos; não introduzir dependências artificiais para melhorar a métrica. |

## Piloto e revisão

O piloto isolou a classificação, substituindo dependências de configuração e SDK por uma porta de modelo; o restante da v1 ficou intacto na cópia de medição. Na classificação: Ca 1→1, Ce 3→2, I 0,75→0,67, A 0→0, D 0,25→0,33. A dependência em nomes físicos saiu da feature. Os CSVs v1 e piloto registram a mudança nas arestas. O piloto mostrou que reduzir dependências concretas não garante redução de D em toda feature; com um único consumidor, a classificação perde uma aresta de saída. A revisão do plano remove a meta de reduzir D individualmente: passa a exigir que as dependências remanescentes sejam justificadas e que nenhum componente ativo entre na zona de dor.

## Handoff

Os trabalhos independentes foram entregues a agentes de IA por escopo: régua AST e SVG; caracterização e diagnóstico; gateway e simulador. A integração recebeu o código-base, o contrato do gateway e os critérios do enunciado. Validação: comparar os CSVs, conservar a mesma suíte entre as duas tags e aceitar a evolução de contrato somente na main.
