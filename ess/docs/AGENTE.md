Fluxo autônomo do agente ESS:

1. Issue com label `ess-agent` gera worktree `agent/issue-N` a partir de `main`.
2. O modelo implementa: Console gratuito primeiro; modelo pago só como fallback.
3. Roda `make check` (lint + testes + GUI) e os comandos do bloco de aceite da issue.
4. Revisor automático read-only: cópia em `/tmp`, agente `plan` emite `APPROVE` ou `REJECT`.
5. O PR abre com CI de 4 pernas; se falhar, `ci-fix.sh` corrige e tenta novamente.
6. Merge só quando pequeno e (docs/testes) ou (código com teste + APPROVE) ou (`tools/` + APPROVE).
7. Labels de estado: `agent-done`, `agent-needs-review`, `agent-blocked`.

## Operação do agente

- **Como criar uma tarefa:** abrir issue com o template **Tarefa para o agente** (label `ess-agent`).
- **O que o agente faz:** worktree isolado, patch com OpenCode, `make check` (lint + testes + GUI sob Xvfb), PR; merge automático apenas para docs/testes pequenos ou código pequeno aprovado na revisão automática.
- **Onde acompanhar:** painel `/dev/` e labels `agent-done` / `agent-needs-review`.
- O painel em tempo real fica em `/dev/` e mostra o fluxo issue → agente → gate → PR → CI.
- O painel tem o cartão **Alertas do agente**, alimentado por `~/ess-agent/events.jsonl` (eventos done, needs-review e blocked).
- O timer roda a cada 5 minutos e pausa com `systemctl --user stop ess-agent.timer`.

## CI

- **Linux:** runner self-hosted `e52680v3-ess`, matriz 3.10/3.12/3.13, roda `make check` (lint + testes + GUI sob Xvfb) e gera o pacote.
- **Windows:** runner self-hosted `e52680v3-win`, uma VM Windows 11 LTSC (KVM) no mesmo host, Python 3.12, roda a mesma suíte + fingerprints.
- **Release:** tag `v*` publica o ZIP gerado no Linux. O ZIP dos testers é enxuto (sem `tests/` nem estes docs internos); a validação roda a suíte do repositório contra o código extraído.

## Rodar a suíte localmente

```powershell
py -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
py -m unittest discover -s tests -v
```

Estas seções saíram do `README.md` (ver `CHANGELOG.md`) para o pacote dos testers não carregar texto de desenvolvimento.
