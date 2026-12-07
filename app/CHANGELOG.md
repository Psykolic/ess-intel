# Changelog — ESS-Intel

Formato inspirado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Datas em UTC.

## [Não lançado]

## [9.0.1] — 2026-12-07

### Corrigido
- **Sistema marcado com `*` volta a virar evento (PR #66):** o canal de intel
  marca o sistema com asterisco (`OE-4HB* Nazgylka`, `30-D5G* 9+`, `A1RR-M*`)
  e o `find_tokens` só aceitava o token puro, então a mensagem inteira era
  descartada como sem sistema. O parser agora remove marcadores/pontuação
  colados ao token só na hora de reconhecer o sistema, sem mexer no texto
  normalizado, no schema nem no formato do bridge. A versão do app passa a
  `9.0.1` e o cabeçalho da janela principal a mostra.

## [9.0.0] — 2026-12-06

### Adicionado
- **Release 9.0.0 (F5):** o pacote único foi publicado (tag `v9.0.0`; pacote
  `ess-intel-9.0.0.zip` no painel `/dev/` e na release do Forgejo). A versão do
  app é `9.0.0` (sem `.dev0`) e o cabeçalho da janela principal a mostra.
  `app/release/LEIA-ME.txt` é o README curto do usuário final (requisitos,
  instalação, primeiro uso, onde ficam os dados, atualização e problemas
  comuns). `app/tools/build_preview.py --release 9.0.0` monta o pacote com
  raiz `ESS-Intel-9.0.0`, o lançador `.pyw` na raiz, o `LEIA-ME.txt` e só os
  arquivos de runtime — inclusive os módulos da CLI do intel (`app.py`,
  `__main__.py`, `sde/importer.py`, `sde/parsers.py` e o zKill) — sem
  `tests/`, `verify.sh`, `AGENTS.md`, `CHANGELOG`, `pyproject.toml` ou
  workflows. Testes novos conferem o conteúdo do pacote e a ausência dos
  arquivos de desenvolvimento.

### Corrigido
- **Teste do pacote de release (PR 58):** a auditoria do zip extraído não
  isenta mais os namespaces `ess_intel`, `eve_intel` e `evetimer`: todo módulo
  deles carregado tem de vir da pasta extraída, mesmo que uma instalação não
  editável esteja em `site-packages` (antes ela podia suprir um pacote ausente
  do zip e o teste passava). O subprocesso agora importa o app inteiro (as
  janelas puxam o `evetimer`) e um teste negativo remove `ess/evetimer` ou
  `intel/eve_intel/zkill` do zip de teste, simula a instalação no ambiente e
  comprova o fallback (com a trava desligada o módulo vem mesmo da cópia
  instalada) antes de exigir que a auditoria falhe apontando o módulo e a
  origem externa. A auditoria também percorre os caminhos de `__path__` de
  pacotes namespace, e o `--help` confere a origem de `eve_intel.__main__`
  antes de executá-lo (o `runpy` não o deixa em `sys.modules`).
- **Pacote de release (PR 57):** o `LEIA-ME.txt` vai ao zip com fim de linha
  CRLF e o teste compara por linhas, então o CI do Windows para de divergir;
  `--release` só aceita números separados por ponto com sufixo opcional
  `-rc.N`/`-beta.N` (recusa `9.0.0-rc.`, barras e espaços, com mensagem); o
  teste do pacote extrai o zip e importa os módulos num subprocesso isolado
  (sem a árvore do repositório, sem reusar o grafo do empacotador, com o site
  desligado — `-S` — e as dependências externas explícitas no `PYTHONPATH`,
  sem `.pth` de instalação editável), audita todos os módulos carregados e roda
  `python -m eve_intel --help` com a mesma auditoria; o `LEIA-ME` explica o
  redirecionamento do `%APPDATA%` (inclusive o caminho do log) quando o Python
  é o da Microsoft Store.
- **Confirmação Sim/Não das Contas ESI:** a caixa de desconexão é descartada
  logo depois do uso (`deleteLater`), em vez de ficar como filha do diálogo e
  acumular um `QMessageBox` a cada desconexão. Testes novos conferem que Sim
  autoriza, Não e fechar cancelam, e que a caixa é destruída.
