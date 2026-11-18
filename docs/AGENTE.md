Fluxo autônomo do agente ESS:

1. Issue com label `ess-agent` gera worktree `agent/issue-N` a partir de `main`.
2. O modelo implementa: Console gratuito primeiro; modelo pago só como fallback.
3. Roda `make check` (lint + testes + GUI) e os comandos do bloco de aceite da issue.
4. Revisor automático read-only: cópia em `/tmp`, agente `plan` emite `APPROVE` ou `REJECT`.
5. O PR abre com CI de 4 pernas; se falhar, `ci-fix.sh` corrige e tenta novamente.
6. Merge só quando pequeno e (docs/testes) ou (código com teste + APPROVE) ou (`tools/` + APPROVE).
7. Labels de estado: `agent-done`, `agent-needs-review`, `agent-blocked`.
