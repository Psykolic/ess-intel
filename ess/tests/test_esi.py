"""Tests for optional SSO/ESI with mocked API calls and no credentials."""
import io
import json
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from unittest.mock import patch
from evetimer.services import esi_auth as a, esi_wallet as w


class TestESI(unittest.TestCase):
    def test_registered_oauth_callback_matches(self):
        self.assertEqual(a.CALLBACK, "http://localhost:8182/callback")
        from urllib.parse import parse_qs, urlsplit
        url = a.authorization_url("client", "challenge", "state")
        self.assertEqual(parse_qs(urlsplit(url).query)["redirect_uri"], [a.CALLBACK])


    def test_pkce_uses_s256_and_minimum_scope(self):
        from urllib.parse import urlsplit, parse_qs
        v, challenge = a.pkce_pair()
        self.assertGreaterEqual(len(v), 43)
        args = parse_qs(urlsplit(a.authorization_url("test-client", challenge, "randomstate")).query)
        self.assertEqual(args["scope"], ["esi-wallet.read_character_wallet.v1"])
        self.assertEqual(args["code_challenge_method"], ["S256"])
        self.assertNotIn("client_secret", args)

    def test_credentials_isolated_from_config(self):
        stored = {}
        class Vault:
            def set_password(self, service, key, value): stored[key] = value
            def get_password(self, service, key): return stored.get(key)
            def delete_password(self, service, key): stored.pop(key)
        written = {}
        def fake_mutate(mutator):
            cfg = {}
            result = mutator(cfg)
            if isinstance(result, dict): cfg = result
            written.update(cfg)
            return dict(cfg)
        with patch.object(a, "_keyring", return_value=Vault()), \
             patch.object(a, "mutate_config", side_effect=fake_mutate):
            a.store_character({"character_id": 17, "name": "Ratter"}, {
                "access_token": "fake-token", "refresh_token": "fake-refresh", "expires_at": 100})
            self.assertEqual(written["esi_characters"],
                             [{"character_id": 17, "name": "Ratter"}])
            self.assertNotIn("fake-token", str(written))
            self.assertEqual(a.load_credentials(17)["refresh_token"], "fake-refresh")

    def test_refresh_identity_and_rotation(self):
        old = {"refresh_token": "old", "expires_at": 1}
        data = {"access_token": "new-access", "refresh_token": "rotated", "expires_in": 1200}
        with patch.object(a, "load_credentials", return_value=old), \
             patch.object(a, "_request_json", return_value=data), \
             patch.object(a, "verify_access_token", return_value={"character_id": 77}), \
             patch.object(a, "save_credentials") as save:
            self.assertEqual(a.refresh_access_token("client", 77), "new-access")
            self.assertEqual(save.call_args.args[1]["refresh_token"], "rotated")
        with patch.object(a, "load_credentials", return_value=old), \
             patch.object(a, "_request_json", return_value=data), \
             patch.object(a, "verify_access_token", return_value={"character_id": 99}), \
             patch.object(a, "save_credentials") as save:
            with self.assertRaises(ValueError):
                a.refresh_access_token("client", 77)
            # O token rotacionado é preservado mesmo quando a identidade não
            # confere; a chamada continua falhando e o usuário é avisado.
            self.assertEqual(save.call_args.args[1]["refresh_token"], "rotated")

    def test_wallet_cache_expires_and_etag_conditional(self):
        class Response:
            def __init__(self, obj, headers):
                self.headers = headers
                self.payload = obj
            def read(self, *args): return json.dumps(self.payload).encode()
            def __enter__(self): return self
            def __exit__(self, *args): pass
        w._CACHE.clear()
        h = {"ETag": '"v1"', "Expires": "Wed, 11 Nov 2099 00:00:00 GMT", "X-Pages": "1"}
        result = Response([{"id": 4, "ref_type": "bounty_prizes", "amount": 100}], h)
        with patch.object(w, "refresh_access_token", return_value="no-real-token"), \
             patch.object(w.urllib.request, "urlopen", return_value=result) as get:
            fresh = w.get_wallet_journal("client", 77)
            cached = w.get_wallet_journal("client", 77)
            self.assertEqual(fresh["source"], "esi")
            self.assertEqual(cached["source"], "cache")
            self.assertEqual(get.call_count, 1)
        with patch.object(w, "refresh_access_token", return_value="no-real-token"), \
             patch.object(w.urllib.request, "urlopen", return_value=Response([], h)) as get:
            w._CACHE[(77, 1)]["expires"] = 0
            w.get_wallet_journal("client", 77)
            self.assertEqual(get.call_args.args[0].get_header("If-none-match"), '"v1"')
        self.assertEqual(w.wallet_bounty_entries([{"id": 5, "ref_type": "bounty_prizes", "amount": 10},
            {"id": 6, "ref_type": "insurance", "amount": 2}])[0]["amount"], 10)

    def test_no_timer_mutation_by_esi_modules(self):
        import inspect
        from evetimer.ui.timer import TimerFrame
        for module in (a, w):
            source = inspect.getsource(module)
            self.assertNotIn("_apply_anchor(", source)
            self.assertNotIn("_new_cycle_payout(", source)
        self.assertTrue(callable(TimerFrame._new_cycle_payout))
        self.assertFalse(hasattr(TimerFrame, "_on_time_input"))


if __name__ == "__main__":
    unittest.main()
