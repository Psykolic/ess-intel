# CLAUDE.md — ess/ (subprojeto do ESS-Intel)

> Você abriu a subpasta `ess/` do monorepo ESS-Intel. **Leia primeiro o
> `../CLAUDE.md`** (briefing completo: estado da migração F0–F5, decisões do
> dono, como rodar e verificar). Este arquivo só evita a confusão de cópias.
> Vale também a Regra de atuação da pasta-mãe (`../../CLAUDE.md`): assumir
> a gestão **ou** verificar o andamento e apontar soluções, declarando a
> postura numa frase.

- Esta é a cópia do ESS EVE Timer **8.3.0 dentro do monorepo** — a canônica
  para o desenvolvimento atual (motor do ciclo desacoplado do Tk na F1/F1b;
  Dashboard/cronômetro Qt consomem `core/` + `services/` daqui).
- Não confundir com a cópia legada em `../../ess/ess-eve-timer/` (8.2.6,
  snapshot de 22/11, diffs só de CRLF) — **não desenvolva aqui**, use esta.
- Regras locais completas: `AGENTS.md` desta pasta. Resumo que não muda:
  `ess/` é **só stdlib** (nada de PySide6/tkinter em `core/`/`services/`);
  regras fixas 60/40, taxa de 10% sobre o payout, saque do ESS de 70%;
  Wallet ESI **observacional** — nunca se soma ao Gamelog nem reancora o
  ciclo; intel nunca mexe no ciclo.
- Verificar: `./scripts/verify.sh` daqui (unittest + GUI Xvfb), ou
  `./scripts/verify.sh` da raiz do monorepo para os três subprojetos.
- Nunca `git push`, nunca tag, nunca `.forgejo/` (raiz do monorepo é o repo).
