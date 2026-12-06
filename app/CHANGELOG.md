# Changelog — ESS-Intel

Formato inspirado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Datas em UTC.

## [Não lançado]

### Adicionado
- **Release 9.0.0 (F5):** o pacote único vira candidato a release. A versão do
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
