# Base de Conhecimento — Lume Tally

## Dados Utilizados

Os arquivos da pasta `data/` combinam a base estática do agente (perfil, histórico e conceitos financeiros para ensino) com os documentos financeiros da sessão do usuário (faturas, contas e comprovante de renda extraídos de PDF/imagem ou digitados no chat).

| Arquivo | Formato | Para que serve no Lume Tally? |
| :--- | :--- | :--- |
| `perfil_usuario.json` | JSON | Personalizar as explicações, definir renda líquida, meta de economia, objetivo principal e tom de atendimento |
| `contas_fixas.csv` | CSV | Mapear despesas recorrentes mensais e calcular o comprometimento fixo da renda |
| `fatura_cartao.csv` | CSV | Analisar o padrão de gastos variáveis do usuário, identificar excessos e usar os números de forma didática |
| `historico_interacoes.csv` | CSV | Contextualizar interações anteriores, dar continuidade às metas combinadas e gerar ideias personalizadas |
| `conceitos_financeiros.json` | JSON | Base educativa com conceitos básicos (reserva de emergência, regra 50-30-20, Tesouro Selic, CDB, FIIs) para explicar quando o usuário tiver dúvidas, sem recomendar investimentos |
| `holerite_extraido.txt` | TXT | Simular a extração de texto de um PDF de comprovante de renda (salário líquido) |
| `conta_luz_ocr.txt` | TXT | Simular a leitura via OCR de uma imagem/PDF de conta de consumo avulsa |
| `entrada_manual_chat.txt` | TXT | Testar o fluxo alternativo em que o usuário digita seus gastos sem enviar arquivos |

---

## Adaptações nos Dados

Os dados mockados foram adaptados para refletir o uso real do **Lume Tally** e facilitar a validação das respostas:

* **Foco em orçamento + educação:** em vez de atuar como consultor de carteira, o catálogo de produtos (`conceitos_financeiros.json`) traz apenas conceitos fundamentais que domino e consigo auditar facilmente (como Reserva de Emergência, Tesouro Selic, CDB Liquidez Diária e Fundo Imobiliário — FII), usados exclusivamente para fins educativos.
* **Cenário realista de déficit:** os valores das contas fixas e da fatura foram calibrados para gerar um saldo negativo de **-R$ 121,30** no mês (renda de R$ 4.800,00 contra R$ 4.921,30 em gastos), testando a capacidade do agente de diagnosticar gargalos sem julgamento.
* **Memória de continuidade (`historico_interacoes.csv`):** registros de sessões anteriores com metas já combinadas permitem que o agente compare o mês atual com acordos passados e proponha novas ideias sem repetir dicas antigas.
* **Simulação de PDF e OCR:** arquivos `.txt` reproduzem a saída bruta de extratores de PDF e OCR antes da estruturação dos dados.

---

## Estratégia de Integração

### Como os dados são carregados?
Existem duas formas de carregar a base: injetando os dados diretamente no prompt durante testes rápidos, ou carregando-os dinamicamente via Python na aplicação **Streamlit** (combinando os arquivos da pasta `data/` com o texto extraído dos uploads de PDF/imagem do usuário):

```python
import json
import pandas as pd

# 1. Carga da base persistente (perfil, histórico e conceitos educativos)
with open("./data/perfil_usuario.json", encoding="utf-8") as f:
    perfil = json.load(f)

with open("./data/conceitos_financeiros.json", encoding="utf-8") as f:
    conceitos_educativos = json.load(f)

historico = pd.read_csv("./data/historico_interacoes.csv")

# 2. Carga dos gastos e rendimentos (via upload PDF/OCR na sessão ou mockados)
contas_fixas = pd.read_csv("./data/contas_fixas.csv")
fatura_cartao = pd.read_csv("./data/fatura_cartao.csv")
```

Antes de acionar o LLM local (**Ollama**), um pré-processamento em Python soma os valores por categoria e calcula os percentuais sobre a renda, garantindo precisão matemática.

### Como os dados são usados no prompt?
* **System Prompt (fixo):** contém a persona do **Lume Tally**, o tom de voz acolhedor/didático e os guardrails anti-alucinação (incluindo a proibição de recomendar investimentos).
* **Contexto dinâmico da sessão:** os dados são injetados dinamicamente no prompt a cada turno. Para otimizar o consumo de tokens (especialmente importante em modelos rodando localmente via Ollama) sem perder precisão, o agente recebe os dados **sintetizados e agrupados** em vez de despejar dezenas de linhas brutas.

---

## Exemplo de Contexto Montado

O contexto abaixo sintetiza os dados brutos em um resumo estruturado — reduzindo o consumo de tokens no Ollama enquanto mantém todas as informações necessárias para cálculos, geração de ideias e explicações didáticas:

```text
DADOS DO CLIENTE (data/perfil_usuario.json + holerite_extraido.txt):
- Nome: Lucas Mendes
- Renda líquida mensal: R$ 4.800,00
- Objetivo principal: Montar reserva de emergência de R$ 10.000,00
- Meta de economia mensal: R$ 500,00

BALANÇO DO MÊS - NOV/2026 (contas_fixas.csv + fatura_cartao.csv):
- Contas Fixas: R$ 2.655,30 (55,3% da renda)
- Fatura do Cartão: R$ 2.266,00 (47,2% da renda)
- Total de Gastos: R$ 4.921,30 (102,5% da renda)
- Saldo Final: -R$ 121,30 (Déficit)

RESUMO DE GASTOS POR CATEGORIA:
- Moradia: R$ 1.865,40 (38,9%) — Aluguel, Luz, Água, Internet
- Transporte: R$ 940,50 (19,6%) — Financiamento, Combustível, Uber
- Alimentação (Supermercado): R$ 735,40 (15,3%)
- Delivery (iFood): R$ 495,30 (10,3%) — 6 pedidos no mês
- Lazer (Bares): R$ 335,00 (7,0%)
- Compras Online: R$ 219,80 (4,6%)
- Saúde: R$ 188,30 (3,9%)
- Assinaturas: R$ 141,60 (3,0%)

HISTÓRICO DE INTERAÇÕES ANTERIORES (data/historico_interacoes.csv):
- [15/09/2026] Diagnóstico Inicial: Excesso em assinaturas e delivery. Meta: cancelar 2 streamings.
- [12/10/2026] Educação Financeira: Explicada reserva de emergência e regra 50-30-20. Meta: guardar R$ 200,00 no dia do pagamento.
- [04/11/2026] Revisão de Metas: Dificuldade com delivery no fim de semana. Meta: teto de R$ 250,00/mês em delivery (status atual: R$ 495,30 — acima do combinado).

CONCEITOS DISPONÍVEIS PARA ENSINO - SEM RECOMENDAÇÃO (data/conceitos_financeiros.json):
- Reserva de Emergência (liquidez imediata, 6 meses de custos fixos)
- Regra 50-30-20 (divisão prática entre necessidades, desejos e objetivos)
- Tesouro Selic (renda fixa, risco baixo, aporte mínimo ~R$ 30,00 — usado para reserva)
- CDB Liquidez Diária (renda fixa, risco baixo, rendimento atrelado ao CDI)
- Fundo Imobiliário - FII (renda variável, risco médio, foco em dividendos mensais)
```
