# Fatias: refinador, seletor e QA (Programador Sênior)

As três ligações **reaproveitam** o que o Programador Sênior já tem (`arquiteto`, `block_queue`, `seletor`, `guardiao`, `qa_seal`). O código novo está em `app/fatias.py` e só orquestra.

## 1. Refinador de prompt
- Pedido **numerado** e grande, ou **ideia aberta** longa (com `OPENAI_API_KEY`): como já era, vira até 6 (numerado) ou 4 (aberto) etapas.
- **Novo:** pedido grande **sem numeração e sem chave da OpenAI** (≥ 900 caracteres, ≥ 2 parágrafos com ação de construir/alterar) vira até 4 etapas, **sem gastar IA** (`fatiar_offline`).
- **Novo:** pedido **vago** ("melhora o app", "arruma isso") sem nada concreto (arquivo, tela, função…) vira **plano com 2 a 3 interpretações** e botões, e **não altera nada**. O Arquiteto trata esses pedidos como "conversa" e mandaria ao modelo local; agora o plano usa pelo menos o modelo equilibrado.

## 2. Seletor por fatia
Cada etapa chama `arquiteto.classify` (complexidade, 0 token) e `seletor.escolher` (custo, orçamento do dia, circuito de falhas). Etapa simples vai ao ajudante **rápido**; etapa pesada ao **forte**; construção nunca vai ao modelo local. O custo de cada etapa é registrado (`seletor.registrar`) e a escolha vai para o log. **Orçamento esgotado = a fila para antes de gastar.**

## 3. QA entre fatias
Depois de cada etapa roda `guardiao.validar_projeto_pos_edicao` (sintaxe dos arquivos alterados, 0 token). **Reprovou = a fila para** e a resposta diz qual etapa e por quê. Para rodar também os testes do projeto em cada etapa: `STUDIO_QA_FATIA=testes` (usa `qa_seal.run_real_qa`, até 90 s por etapa). Projeto sem testes e falha da própria ferramenta de QA **não** barram a fila.

## Na tela
Cada etapa aparece em português: "Bloco 2/3 — … Executando (ajudante forte)…", "Conferindo a etapa…", "Conferido (38 s)". No resultado: ajudante usado e quantos arquivos foram conferidos.

## Testes
`tests/test_fatias.py` (puros, rodam no CI) e `tests/test_fatias_pipeline.py` (pipeline completo, precisa da biblioteca Assessor-Programacao).
