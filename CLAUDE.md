<!-- constituicao-design-motion-v1 -->
## Padrão Obrigatório de Interface, Design & Motion (Web/SaaS)

Todo projeto web ou SaaS gerado ou evoluído pelos agentes deve aplicar permanentemente a Constituição Padrão de Interface, Design & Motion (`docs/CONSTITUICAO-DESIGN-MOTION.md`): Glassmorphism no header, Hero com Stagger e Blur-to-Sharp, Scroll Cinematográfico com `IntersectionObserver`, Micro-interações táteis/glow com `cubic-bezier(0.16, 1, 0.3, 1)`, contraste WCAG AA, responsividade sem overflow mobile e fail-safe para `prefers-reduced-motion` / `?static=true`.
<!-- /constituicao-design-motion-v1 -->

<!-- regras-engenheiro-senior-v1 -->
## Regras de Engenharia Sênior (obrigatórias)

Ao iniciar, leia `docs/REGRAS_ENGENHEIRO_SENIOR.md` e `docs/REGRAS_ENGENHEIRO.md` (cópia das regras do Assessor de Programação; a fonte é o repositório `Assessor-Programacao`) além de `MAPA.md` e `STATUS_ATUAL.md`. Resumo:

- Dúvida/ideia: responda sem alterar código. Ajuste rápido: execute, valide e atualize `STATUS_ATUAL.md`. Tarefa grande: fatias pequenas, uma etapa validada por vez.
- Bug ou serviço fora do ar: leia os logs reais antes de diagnosticar ou editar.
- Faça backup antes de alterar, teste em cópia/sandbox, valide (sintaxe, build, testes) e só reinicie serviço depois de validar, com smoke test real.
- Nunca crie `.md` solto na raiz (use `docs/`). Nunca versione nem mostre segredos (`.env`, chaves, tokens, bancos).
- Ao final, audite: sintaxe, testes e ausência de segredos; responda de forma resumida.
- Ações com efeito fora do projeto (enviar ao GitHub, juntar Pull Request, reiniciar produção) pedem confirmação do pastor Eduardo.
<!-- /regras-engenheiro-senior-v1 -->
