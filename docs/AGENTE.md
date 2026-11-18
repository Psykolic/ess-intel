Fluxo autônomo do agente ESS:

1. Issue com label `ess-agent` gera worktree `agent/issue-N` a partir de `main`.
2. ModeloConsole gratuito; pago usado apenas como fallback.
3. Executa `make check` (lint + test + gui) mais os comandos do bloco de aceite da issue.
4. Revisor automático read-only: copia em `/tmp`, agente `plan` emite `APPROVE` ou `REJECT`.
5. PR abre com CI de 4 pernas; se falhar, `ci-fix.sh` corrige e tenta novamente.
6. Merge somente quando pequeno e (docs/testes) ou (código com teste + APPROVE) ou (`tools/` + APPROVE).
7. Labels de estado: `agent-done`, `agent-needs-review`, `agent-blocked`.

<!-- teste de aceite -->
test -f docs/AGENTE.md
wc -l < docs/AGENTE.md
grep -q "agent-needs-review" docs/AGENTE.md
grep -q "ci-fix" docs/AGENTE.md
<!-- /teste de aceite -->