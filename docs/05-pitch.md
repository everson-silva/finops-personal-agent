# Pitch (3 minutos) — Lume Tally

## 1. O Problema (30 seg)
Muitas pessoas querem começar a organizar suas finanças pessoais, mas esbarram em planilhas complexas, falta de visibilidade sobre pequenos gastos recorrentes (como delivery) e medo de errar ao dar os primeiros passos nos investimentos por não entenderem siglas como Selic, CDI, CDB ou LCI/LCA.

## 2. A Solução (1 min)
O **Lume Tally** é um assistente financeiro **100% local-first** com arquitetura **Multi-Agente**, **PostgreSQL + `pgvector`** e **Ollama (`qwen2.5:7b` + `nomic-embed-text`)**. Ele combina precisão matemática determinística em SQL para controlar receitas, despesas e metas com busca semântica vetorial alimentada diariamente por dados oficiais do **Banco Central**, **Tesouro Direto** e **Open Finance Brasil** para ensinar finanças sem recomendar ativos.

## 3. Demonstração (1 min)
- Cadastro multiusuário persistente no PostgreSQL e lançamento automático de gastos em linguagem natural no chat;
- Upload de faturas/comprovantes em PDF ou imagem com OCR e vetorização no `pgvector`;
- Roteador inteligente alternando entre o **Gestor de Orçamento** e o **Educador de Investimentos**, exibindo latência e consumo de tokens em tempo real.

## 4. Diferencial e Impacto (30 seg)
Privacidade total (nenhum dado financeiro sai da máquina do usuário), zero custo de APIs externas e educação financeira acessível ancorada em taxas reais do mercado brasileiro.
