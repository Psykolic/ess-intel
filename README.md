# ESS-Intel

Cronômetro do ciclo ESS + painel de intel do EVE Online num app só — candidata **9.0.0**.

- `ess/` — ESS EVE Timer (histórico completo do repositório `ess-eve-timer`, até a 8.3.0)
- `intel/` — EVE Intel (histórico completo do repositório `eve-intel`, até a 1.0.0.0)
- `app/` — app Qt conjunto (`ess_intel`): cronômetro, janela principal com Dashboard, Contas ESI e aba Intel

Rodar o app (desenvolvimento, Python com PySide6 ≥ 6.7): `cd app && python -m ess_intel`
(`--char NOME` escolhe o personagem; `--sem-personagem` abre o cronômetro manual). F4 no
cronômetro abre a janela principal.

Estado (06/12/2026): F4 aprovada pelo dono; F5 em andamento com a candidata 9.0.0. O
README do usuário final fica em `app/release/LEIA-ME.txt`; o pacote de release sai de
`python3 app/tools/build_preview.py SAIDA.zip --release 9.0.0`. O ESS 8.3.0 e o EVE Intel
1.0.0.0 seguem como versões em uso até o corte.

Verificação: `./scripts/verify.sh`. Regras do projeto: `AGENTS.md`.
