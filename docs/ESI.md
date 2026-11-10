
## ESI opcional — primeira etapa: somente leitura

A tela **Dashboard → Contas ESI** oferece login oficial com PKCE e permissão
mínima `esi-wallet.read_character_wallet.v1`, seleção de personagens pelo
**Character ID** verificado na assinatura JWT do SSO, consulta ao Wallet Journal
e exibição dos lançamentos financeiros de bounty. **Não ajusta F6 nem timer; F11 foi descontinuado.**

1. Registre seu aplicativo em https://developers.eveonline.com/ como
   **public/native OAuth PKCE application**, sem segredo embutido no cliente.
2. Configure a URI de retorno **exatamente**
   `http://localhost:8182/callback` no portal da CCP.
3. Instale os módulos opcionais com `py -m pip install -r requirements-esi.txt`.
4. No Dashboard clique **Contas ESI**, informe o *Client ID* (público),
   e clique **Conectar personagem**. Complete a autorização no navegador.
5. Selecione o personagem autorizado e clique **Consultar Wallet**.
   Para removê-lo localmente, use **Desconectar**; revogação da autorização
   no servidor é realizada na página de terceiros do EVE.

Os tokens de acesso e refresh ficam **exclusivamente no Windows Credential
Manager** via `keyring`; não são incluídos em arquivos JSON do aplicativo.
O arquivo `~/.evetimer/config.json` guarda apenas o Client ID público e
os Character IDs/nome dos personagens autorizados. O sistema recusa gravar
tokens se não encontrar o backend seguro do Windows.

O cache do Wallet Journal respeita `Expires` e faz requisições condicionais
com `ETag` após o vencimento. A ESI não serve como relógio instantâneo do
payout; a leitura permanece observacional e o cronômetro não é sincronizado
pela API nesta etapa. A tela indica quando não há dados ou uma autorização
está expirada. Valide o login real no seu Windows com a aplicação cadastrada;
testes automatizados usam apenas dados simulados.

A aplicação **ESS TIMER** foi configurada com Client ID público como padrão na interface e callback `http://localhost:8182/callback`. O Client Secret não é utilizado pelo fluxo PKCE nem deve ser distribuído. Se ele tiver sido divulgado, regenere-o no portal CCP.
