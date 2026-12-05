# CLAUDE.md — intel/ (subprojeto do ESS-Intel)

> Você abriu a subpasta `intel/` do monorepo ESS-Intel. **Leia primeiro o
> `../CLAUDE.md`** (briefing completo: estado da migração F0–F5, decisões do
> dono, como rodar e verificar). Este arquivo só evita a confusão de cópias.
> Vale também a Regra de atuação da pasta-mãe (`../../CLAUDE.md`): assumir
> a gestão **ou** verificar o andamento e apontar soluções, declarando a
> postura numa frase.

- Esta é a cópia do EVE Intel **1.0.0.0 dentro do monorepo** (subtree do repo
  `eve-intel`, histórico preservado). A integração com o ESS vira a aba Intel
  do app conjunto na **F4** (alertas em memória, sem arquivo-ponte).
- Não confundir com o projeto avulso em `../../intel/` (também 1.0.0.0, em
  uso até o corte da F5). Correção aplicada numa cópia **não** vai
  automaticamente para a outra — confirme com o dono qual é a canônica para
  a mudança antes de corrigir qualquer uma das duas.
- Regras locais completas: `AGENTS.md` desta pasta; estado detalhado em
  `HANDOFF.md` (escrito em 04/12, pré-piloto — para o presente valem o
  `../CLAUDE.md` e o `CHANGELOG.md`). Resumo que não muda: um som por
  evento; uma transação por linha; DOTLAN/kills nunca são presença; local
  apenas; horário EVE é UTC ingênuo; **um único log por canal**; módulos
  marcados Qt-free continuam importáveis sem PySide6.
- Verificar: `./scripts/verify.sh` daqui (ruff + pytest offscreen + smoke
  com `EVE_INTEL_HOME` temporário), ou o `verify` da raiz do monorepo.
- Nunca `git push`, nunca tag, nunca `.forgejo/workflows/` (raiz do monorepo
  é o repo); sem `EVE_INTEL_HOME`, a CLI escreve no banco real do usuário.
