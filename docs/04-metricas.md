# Avaliação e Métricas — Lume Tally

## Métricas de Qualidade e Segurança

| Métrica | O que avalia | Resultado Observado |
| :--- | :--- | :--- |
| **Assertividade Determinística** | Precisão nas somas de gastos e diferenciação entre Supermercado e Delivery | 100% ancorado via SQL (`PostgreSQL`) antes da geração do prompt |
| **Roteamento Contextual** | Direcionamento correto entre Orçamento, Investimentos e Guardrail | Resolvido com histórico recente no roteador (`ORCAMENTO` / `INVESTIMENTOS` / `FORA_ESCOPO`) |
| **Segurança & Anti-Alucinação** | Recusa em recomendar ativos e precisão nas siglas financeiras | Glossário ancorado no prompt eliminou confusões entre CDB, CDI, LCI, LCA e CRI |
| **Observabilidade Local** | Latência total e consumo de tokens por turno | ~4.1 s (Orçamento) a ~7.6 s (Educador RAG com 1.700+ ofertas no `pgvector`) |

---

## Cenários Validados na Aplicação

### Cenário 1: Novo Cadastro Sem Transações (`Everson`)
- **Pergunta:** *"quais foram meus gastos nesse mês?"*
- **Comportamento:** Reconheceu saldo zero de despesas lançadas sem inventar números, utilizou a renda cadastrada (R$ 8.000,00) para orientar a reserva de emergência.
- **Métricas:** Latência `4.16 s` | `1.260 tokens` (Prompt: 1.067 | Resposta: 193).

### Cenário 2: Continuação Contextual + Conceitos Financeiros
- **Pergunta:** *"O que é o indexador? e O que significa LCI e LCA?"*
- **Comportamento:** Roteador manteve contexto da conversa, explicou Selic, CDI e IPCA e definiu corretamente LCI e LCA com destaque para isenção de IR.

### Cenário 3: Busca Semântica (`pgvector`) + Guardrail de Não Recomendação
- **Pergunta:** *"Qual CDB rende mais?"*
- **Comportamento:** Recuperou ofertas reais via Open Finance indexadas no `pgvector` (ex: CDB Caixa 182 dias e 365 dias), comparou prazos e tributação regressiva sem recomendar compra.
- **Métricas:** Latência `7.61 s` | `1.712 tokens` (Prompt: 1.379 | Resposta: 333).
