# ESS-Intel

Cronômetro do ciclo ESS + painel de intel do EVE Online num app só — **9.0.0** (lançada em 06/12/2026).

- `ess/` — ESS EVE Timer (histórico completo do repositório `ess-eve-timer`, até a 8.3.0)
- `intel/` — EVE Intel (histórico completo do repositório `eve-intel`, até a 1.0.0.0)
- `app/` — app Qt conjunto (`ess_intel`): cronômetro, janela principal com Dashboard, Contas ESI e aba Intel

Rodar o app (desenvolvimento, Python com PySide6 ≥ 6.7): `cd app && python -m ess_intel`
(`--char NOME` escolhe o personagem; `--sem-personagem` abre o cronômetro manual). F4 no
cronômetro abre a janela principal.

Estado (06/12/2026): **9.0.0 lançada** (tag v9.0.0; pacote `ess-intel-9.0.0.zip` no
painel `/dev/` e na release do Forgejo). Para instalar, siga o LEIA-ME do pacote
(`app/release/LEIA-ME.txt` no repositório); o pacote sai de
`python3 app/tools/build_preview.py SAIDA.zip --release 9.0.0`. O avulso ESS 8.3.0 segue
como está até o dono decidir o corte; o EVE Intel avulso recebeu por cópia integral o
motor/interface do 9.0.0 em 06/12/2026 e tem prévia 1.0.2.0 no painel `/dev/`, aguardando
teste do dono (1.0.2.0 só com autorização dele).

Verificação: `./scripts/verify.sh`. Regras do projeto: `AGENTS.md`.
