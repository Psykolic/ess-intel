"""EVE SSO OAuth2 PKCE for a native desktop application.

No Client Secret is needed or supported. Refresh/access tokens are never
written to config.json; Windows Credential Manager stores them via keyring.
"""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from evetimer.config.storage import _load_config, mutate_config

SCOPE = "esi-wallet.read_character_wallet.v1"
AUTH_URL = "https://login.eveonline.com/v2/oauth/authorize"
TOKEN_URL = "https://login.eveonline.com/v2/oauth/token"
JWKS_URL = "https://login.eveonline.com/oauth/jwks"
CALLBACK = "http://localhost:8182/callback"
KEYRING_SERVICE = "Ess Software EVE Timer ESI"


def pkce_pair():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(client_id, challenge, state, redirect_uri=CALLBACK):
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id,
        "redirect_uri": redirect_uri, "scope": SCOPE, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def _request_json(url, form=None, headers=None):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "EssSoftware-EVETimer/1.0")
    data = None if form is None else urllib.parse.urlencode(form).encode("utf-8")
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def verify_access_token(access_token, client_id):
    """Verify signature, issuer, audience, expiry, scopes and character ID."""
    try:
        import jwt
    except ImportError as exc:
        raise RuntimeError("Instale as dependências: pip install -r requirements-esi.txt") from exc
    jwks = jwt.PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)
    signing_key = jwks.get_signing_key_from_jwt(access_token)
    claims = jwt.decode(access_token, signing_key.key, algorithms=["RS256", "ES256"],
                        audience=client_id,
                        issuer=["login.eveonline.com", "https://login.eveonline.com", "https://login.eveonline.com/"],
                        # Relógios de desktop podem estar alguns segundos atrás do
                        # ESI; sem folga, o token recém-emitido falha como "iat"
                        # no futuro (ImmatureSignatureError) e o login é perdido.
                        leeway=60,
                        options={"require": ["exp", "iss", "sub", "aud"]})
    if "EVE Online" not in claims.get("aud", []):
        raise ValueError("Audience EVE Online ausente.")
    if claims.get("azp", client_id) != client_id:
        raise ValueError("Token de outro aplicativo ESI.")
    scopes = claims.get("scp", [])
    if isinstance(scopes, str):
        scopes = scopes.split()
    if SCOPE not in scopes:
        raise ValueError("A autorização não contém permissão para ler a Wallet.")
    subject = claims["sub"]
    if not isinstance(subject, str) or not subject.startswith("CHARACTER:EVE:"):
        raise ValueError("Identidade de personagem inválida.")
    character_id = int(subject.rsplit(":", 1)[-1])
    if character_id <= 0:
        raise ValueError("Character ID inválido.")
    return {"character_id": character_id, "name": str(claims.get("name", character_id)),
            "owner": claims.get("owner")}


def _keyring():
    try:
        import keyring
    except ImportError as exc:
        raise RuntimeError("Instale as dependências: pip install -r requirements-esi.txt") from exc
    # Fail closed rather than storing plaintext if the Windows credential backend is absent.
    import sys
    if sys.platform != "win32":
        raise RuntimeError("Armazenamento seguro ESI disponível somente no Windows.")
    backend = keyring.get_keyring()
    if not backend.__class__.__module__.startswith("keyring.backends.Windows"):
        raise RuntimeError("Windows Credential Manager indisponível; armazenamento inseguro bloqueado.")
    return keyring


def save_credentials(character_id, credentials):
    _keyring().set_password(KEYRING_SERVICE, str(int(character_id)),
                            json.dumps(credentials, separators=(",", ":")))


def load_credentials(character_id):
    raw = _keyring().get_password(KEYRING_SERVICE, str(int(character_id)))
    return json.loads(raw) if raw else None


def remove_credentials(character_id):
    kr = _keyring()
    try:
        kr.delete_password(KEYRING_SERVICE, str(int(character_id)))
    except kr.errors.PasswordDeleteError:
        pass


def list_characters():
    entries = _load_config().get("esi_characters", [])
    if not isinstance(entries, list):
        return []
    return [dict(x) for x in entries if isinstance(x, dict)
            and isinstance(x.get("character_id"), int) and x.get("name")]


def store_character(identity, credentials):
    # Credentials are stored first. Public ID/name metadata only in config.json.
    cid = identity["character_id"]
    save_credentials(cid, credentials)
    def _merge(cfg):
        entries = [x for x in cfg.get("esi_characters", [])
                   if isinstance(x, dict) and x.get("character_id") != cid]
        entries.append({"character_id": cid, "name": identity["name"]})
        cfg["esi_characters"] = sorted(entries, key=lambda x: x["name"].lower())
    mutate_config(_merge)


def disconnect_character(character_id):
    remove_credentials(character_id)
    def _drop(cfg):
        cfg["esi_characters"] = [
            x for x in cfg.get("esi_characters", [])
            if isinstance(x, dict)
            and isinstance(x.get("character_id"), int) and x.get("name")
            and x["character_id"] != character_id]
    mutate_config(_drop)


def _token_bundle(token_response, old=None):
    access = token_response["access_token"]
    refresh = token_response.get("refresh_token") or (old or {}).get("refresh_token")
    if not refresh:
        raise ValueError("SSO não forneceu refresh token.")
    return {"access_token": access, "refresh_token": refresh,
            "expires_at": time.time() + int(token_response["expires_in"])}


# O SSO rotaciona o refresh token: duas renovações simultâneas (timer e
# dashboard, por exemplo) usariam o mesmo token e a segunda falharia com
# invalid_grant. Uma trava por personagem serializa a renovação; a segunda
# thread reaproveita o token recém-gravado.
_REFRESH_LOCKS = {}
_REFRESH_LOCKS_GUARD = threading.Lock()


def _refresh_lock(character_id):
    key = int(character_id)
    with _REFRESH_LOCKS_GUARD:
        lock = _REFRESH_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock(); _REFRESH_LOCKS[key] = lock
        return lock


def refresh_access_token(client_id, character_id):
    with _refresh_lock(character_id):
        return _refresh_access_token_locked(client_id, character_id)


def _refresh_access_token_locked(client_id, character_id):
    old = load_credentials(character_id)
    if not old:
        raise RuntimeError("Personagem sem credenciais seguras; conecte-o novamente.")
    if old.get("expires_at", 0) > time.time() + 60:
        return old["access_token"]
    response = _request_json(TOKEN_URL, form={"grant_type": "refresh_token",
                       "refresh_token": old["refresh_token"], "client_id": client_id})
    bundle = _token_bundle(response, old)
    # O SSO pode rotacionar o refresh token. Persistir antes de validar evita
    # perder a credencial se a verificação falhar (ex.: diferença de relógio).
    save_credentials(character_id, bundle)
    identity = verify_access_token(bundle["access_token"], client_id)
    if identity["character_id"] != int(character_id):
        raise ValueError("Identidade do refresh token diverge do personagem autorizado.")
    return bundle["access_token"]


class _Loopback(ThreadingHTTPServer):
    allow_reuse_address = True


def browser_login(client_id, callback=CALLBACK, timeout=240):
    """Blocking operation: call from a worker thread, never from Tk mainloop."""
    parsed = urllib.parse.urlsplit(callback)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.path != "/callback":
        raise ValueError("Callback precisa apontar para loopback /callback.")
    if not client_id or not client_id.strip():
        raise ValueError("Informe o Client ID do portal da CCP.")
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    result = {}
    event = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed_path = urllib.parse.urlsplit(self.path)
            if parsed_path.path != "/callback":
                self.send_error(404)
                return
            params = urllib.parse.parse_qs(parsed_path.query, keep_blank_values=True)
            if not secrets.compare_digest(params.get("state", [""])[0], state):
                self.send_error(400, "OAuth state incorreto")
                return
            result.update({"code": params.get("code", [""])[0],
                           "error": params.get("error", [""])[0]})
            body = b"Autorizacao recebida. Retorne ao EVE Timer; pode fechar esta aba."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            event.set()
        def log_message(self, *args):
            pass  # do not print or log OAuth codes

    with _Loopback((parsed.hostname, parsed.port), Handler) as server:
        server.timeout = 0.5
        url = authorization_url(client_id.strip(), challenge, state, callback)
        if not webbrowser.open(url):
            raise RuntimeError("Não foi possível abrir o navegador para o EVE SSO.")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not event.is_set():
            server.handle_request()
    if not event.is_set():
        raise TimeoutError("Autorização ESI não concluída dentro do prazo.")
    if result.get("error"):
        raise RuntimeError("Autorização recusada ou cancelada no EVE SSO.")
    if not result.get("code"):
        raise ValueError("Código de autorização ausente.")
    response = _request_json(TOKEN_URL, form={
        "grant_type": "authorization_code", "code": result["code"],
        "client_id": client_id.strip(), "code_verifier": verifier,
    })
    identity = verify_access_token(response["access_token"], client_id.strip())
    store_character(identity, _token_bundle(response))
    return identity
