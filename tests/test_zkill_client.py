"""Cliente R2Z2: User-Agent, 404 na ponta, erros e cadência (sem rede)."""

from __future__ import annotations

import json
import unittest

from eve_intel.zkill import ZKillClient, ZKillHTTPError


def fetcher_ok(status: int, payload):
    def fetch(url, headers):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, body

    return fetch


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_client(fetch, **kwargs):
    clock = FakeClock()
    params = dict(fetcher=fetch, clock=clock, sleep=clock.sleep)
    params.update(kwargs)
    return ZKillClient(**params), clock


class FetchSequenceTest(unittest.TestCase):
    def test_number_payload(self) -> None:
        client, _clock = make_client(fetcher_ok(200, 4242))
        self.assertEqual(client.fetch_sequence(), 4242)

    def test_mapping_payload(self) -> None:
        client, _clock = make_client(fetcher_ok(200, {"sequence": "777"}))
        self.assertEqual(client.fetch_sequence(), 777)

    def test_http_error_raises(self) -> None:
        client, _clock = make_client(fetcher_ok(500, {"erro": True}))
        with self.assertRaises(ZKillHTTPError):
            client.fetch_sequence()

    def test_invalid_json_raises(self) -> None:
        client, _clock = make_client(fetcher_ok(200, b"nao e json"))
        with self.assertRaises(ZKillHTTPError):
            client.fetch_sequence()

    def test_user_agent_is_sent(self) -> None:
        seen = {}

        def fetch(url, headers):
            seen.update(headers)
            return 200, b'{"sequence": 1}'

        client, _clock = make_client(fetch)
        client.fetch_sequence()
        self.assertIn("User-Agent", seen)
        self.assertIn("eve-intel", seen["User-Agent"])

    def test_sequence_url_is_called(self) -> None:
        urls = []

        def fetch(url, headers):
            urls.append(url)
            return 200, b"99"

        client, _clock = make_client(fetch)
        client.fetch_sequence()
        self.assertEqual(urls, ["https://r2-z2.zkillboard.com/ephemeral/sequence.json"])


class FetchPackageTest(unittest.TestCase):
    def test_list_payload(self) -> None:
        client, _clock = make_client(fetcher_ok(200, [{"killmail_id": 1}]))
        self.assertEqual(client.fetch_package(5), [{"killmail_id": 1}])

    def test_404_returns_none(self) -> None:
        client, _clock = make_client(fetcher_ok(404, b""))
        self.assertIsNone(client.fetch_package(5))

    def test_http_error_raises(self) -> None:
        client, _clock = make_client(fetcher_ok(503, b"indisponivel"))
        with self.assertRaises(ZKillHTTPError):
            client.fetch_package(5)

    def test_invalid_json_raises(self) -> None:
        client, _clock = make_client(fetcher_ok(200, b"{quebrado"))
        with self.assertRaises(ZKillHTTPError):
            client.fetch_package(5)

    def test_non_list_json_is_empty(self) -> None:
        client, _clock = make_client(fetcher_ok(200, {"a": 1}))
        self.assertEqual(client.fetch_package(5), [])

    def test_package_url_format(self) -> None:
        urls = []

        def fetch(url, headers):
            urls.append(url)
            return 200, b"[]"

        client, _clock = make_client(fetch)
        client.fetch_package(1234)
        self.assertEqual(urls, ["https://r2-z2.zkillboard.com/1234.json"])


class CadenceTest(unittest.TestCase):
    def test_min_interval_between_requests(self) -> None:
        client, clock = make_client(fetcher_ok(200, []), min_interval_s=1.0)
        client.fetch_package(1)
        self.assertEqual(clock.now, 1000.0)
        client.fetch_package(2)  # deve dormir ~1s antes
        self.assertEqual(clock.now, 1001.0)
        client.fetch_package(3)  # e mais 1s
        self.assertEqual(clock.now, 1002.0)

    def test_no_wait_on_first_request(self) -> None:
        client, clock = make_client(fetcher_ok(200, []), min_interval_s=5.0)
        client.fetch_package(1)
        self.assertEqual(clock.now, 1000.0)

    def test_tip_cooldown_after_404(self) -> None:
        client, clock = make_client(fetcher_ok(404, b""), tip_cooldown_s=6.0)
        client.fetch_package(9)  # 404: nada a esperar agora
        self.assertEqual(clock.now, 1000.0)
        client.fetch_package(10)  # cooldown de 6s antes do próximo pedido
        self.assertEqual(clock.now, 1006.0)

    def test_cooldown_and_min_interval_take_the_longest(self) -> None:
        client, clock = make_client(
            fetcher_ok(404, b""), min_interval_s=1.0, tip_cooldown_s=6.0
        )
        client.fetch_package(9)
        client.fetch_package(10)
        self.assertEqual(clock.now, 1006.0)

    def test_success_does_not_trigger_tip_cooldown(self) -> None:
        # dois 200 seguidos: só o intervalo mínimo (1 s), nunca o cooldown de 6 s
        client, clock = make_client(fetcher_ok(200, []), tip_cooldown_s=6.0)
        client.fetch_package(9)
        client.fetch_package(10)
        self.assertEqual(clock.now, 1001.0)


if __name__ == "__main__":
    unittest.main()
