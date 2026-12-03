# Base de Conhecimento — Lume Tally

## Dados Utilizados

Os arquivos da pasta `data/` simulam o cenário completo de entrada do **Lume Tally**, cobrindo tanto documentos enviados pelo usuário (faturas, contas e comprovante de renda extraídos de PDF/imagem) quanto o relato manual digitado diretamente no chat.

| Arquivo | Formato | Utilização no Agente |
| :--- | :--- | :--- |
| `perfil_usuario.json` | JSON | Definir renda líquida, meta de economia, objetivo principal e preferências de tom |
| `contas_fixas.csv` | CSV | Mapear despesas recorrentes mensais e calcular o comprometimento fixo da renda |
| `fatura_cartao.csv` | CSV | Categorizar gastos variáveis, identificar excessos e sugerir cortes específicos |
| `holerite_extraido.txt` | TXT | Simular a extração de texto de um PDF de comprovante de renda (salário líquido) |
| `conta_luz_ocr.txt` | TXT | Simular a leitura via OCR de uma imagem/PDF de conta de consumo avulsa |
| `entrada_manual_chat.txt` | TXT | Testar o fluxo alternativo em que o usuário digita seus gastos sem enviar arquivos |

---

## Adaptações nos Dados


* **Cenário realista de déficit:** os valores foram calibrados para gerar um saldo negativo de **-R$ 121,30** no mês (renda de R$ 4.800,00 contra R$ 4.921,30 em gastos), permitindo testar a capacidade do agente de diagnosticar gargalos e propor metas de corte sem julgamento.
* **Múltiplas fontes de entrada:** foram incluídos arquivos `.txt` simulando a saída de extratores de PDF e OCR (`holerite_extraido.txt` e `conta_luz_ocr.txt`), refletindo o fluxo real do usuário no Streamlit.
* **Gabarito de validação:** todas as categorias possuem somas exatas pré-calculadas para auditar se o modelo local (Ollama) apresenta alucinações matemáticas.

---

## Estratégia de Integração

### Como os dados são carregados?
1. **Upload de arquivos (PDF/Imagem) ou carga mockada:** na interface **Streamlit**, o usuário envia seus documentos (ou seleciona o modo de demonstração com a pasta `data/`). Um módulo em Python realiza a extração de texto/OCR e converte os dados para estruturas padronizadas (DataFrames/dicionários).
2. **Entrada manual:** caso o usuário prefira digitar os gastos no chat, o texto é capturado diretamente na sessão do Streamlit.
3. **Pré-processamento determinístico:** antes de acionar o LLM, um script Python soma os valores, calcula os percentuais por categoria e apura o saldo mensal. Isso evita erros de aritmética comuns em modelos menores rodando localmente.

### Como os dados são usados no prompt?
* **System Prompt (fixo):** contém apenas a persona do **Lume Tally**, o tom de voz acolhedor, as regras de formatação e os guardrails anti-alucinação.
* **Contexto dinâmico da sessão (injetado a cada turno):** o resumo estruturado com a renda, os totais pré-calculados por categoria e os lançamentos relevantes é injetado dinamicamente no bloco de contexto junto à mensagem do usuário.
* **Privacidade local:** como todo o processamento ocorre via **Ollama** na máquina do usuário, os dados financeiros nunca saem do ambiente local e são descartados ao encerrar a sessão.

---

## Exemplo de Contexto Montado

Abaixo está o formato exato do bloco de contexto injetado no prompt do **Lume Tally** antes de gerar a resposta:

```text
=== RESUMO FINANCEIRO DA SESSÃO (DADOS VERIFICADOS) ===

Perfil do Usuário:
- Nome: Lucas Mendes
- Renda líquida mensal: R$ 4.800,00 (Fonte: holerite_extraido.txt)
- Objetivo principal: Montar uma reserva de emergência de R$ 10.000,00
- Meta de economia mensal: R$ 500,00

Balanço do Mês (Nov/2026):
- Total de Contas Fixas: R$ 2.655,30 (55,3% da renda)
- Total Fatura do Cartão: R$ 2.266,00 (47,2% da renda)
- Total Geral de Gastos: R$ 4.921,30 (102,5% da renda)
- Saldo Final: -R$ 121,30 (Déficit)

Gastos por Categoria (Ordenado do maior para o menor):
1. Moradia: R$ 1.865,40 (38,9%) — Aluguel, Luz, Água, Internet
2. Transporte: R$ 940,50 (19,6%) — Financiamento, Posto Shell, Uber
3. Alimentação (Supermercado): R$ 735,40 (15,3%)
4. Delivery (iFood): R$ 495,30 (10,3%) — 6 pedidos no mês
5. Lazer (Bares): R$ 335,00 (7,0%)
6. Compras Online: R$ 219,80 (4,6%) — Shopee, Mercado Livre
7. Saúde: R$ 188,30 (3,9%) — Academia, Farmácia
8. Assinaturas: R$ 141,60 (3,0%) — Netflix, Spotify, Amazon Prime, Disney+

Principais lançamentos de atenção (Delivery e Lazer):
- 03/11: iFood - Burger House — R$ 68,90
- 07/11: iFood - Sushi Express — R$ 84,50
- 08/11: Bar do Zé — R$ 195,00
- 15/11: iFood - Pizzaria Bella — R$ 92,00
- 22/11: Bar e Petiscaria — R$ 140,00
- 27/11: iFood - Outback — R$ 110,00
```
