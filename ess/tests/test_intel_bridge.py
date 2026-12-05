"""Testes do leitor da ponte de alertas do EVE Intel (services.intel_bridge)."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from evetimer.services import intel_bridge as bridge


# JSON real gerado por eve_intel/bridge.py: event_id e inteiro.
REAL_BRIDGE = (
    '{"schema":1,"written_at":"2026-12-04T19:00:00Z","home":"P-UCRP",'
    '"alerts":[{"event_id":123,"system":"X-ABC1","jumps":2,'
    '"class":"sighting","text":"X-ABC1 +3 nv",'
    '"occurred_at":"2026-12-04T18:59:41Z"},'
    '{"event_id":118,"system":"Y-DEF2","jumps":4,'
    '"class":"direction","text":"Y-DEF2 -> X-ABC1",'
    '"occurred_at":"2026-12-04T18:58:10Z"}]}'
)

NOW = datetime(2026, 12, 4, 19, 0, 10)  # UTC ingênuo, como _utc_now()


def _alert(event_id=1, system="X-ABC1", jumps=2, klass="sighting",
           text="alerta", occurred_at="2026-12-04T18:59:41Z"):
    return {
        "event_id": event_id,
        "system": system,
        "jumps": jumps,
        "class": klass,
        "text": text,
        "occurred_at": occurred_at,
    }


def _payload(written_at="2026-12-04T19:00:00Z", alerts=None, schema=1,
             home="P-UCRP"):
    return {
        "schema": schema,
        "written_at": written_at,
        "home": home,
        "alerts": [] if alerts is None else alerts,
    }


class IntelBridgeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="evetimer-intel-")
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "ess-bridge.json")

    def _write(self, content):
        with open(self.path, "w", encoding="utf-8") as handle:
            if isinstance(content, str):
                handle.write(content)
            else:
                json.dump(content, handle)

    def test_real_payload_reads_two_int_events(self):
        self._write(REAL_BRIDGE)
        state, alerts, home = bridge.read_bridge(self.path, now=NOW)
        self.assertEqual(state, "ok")
        self.assertEqual(home, "P-UCRP")
        self.assertEqual([a["event_id"] for a in alerts], [123, 118])
        self.assertTrue(all(type(a["event_id"]) is int for a in alerts))
        self.assertEqual([a["system"] for a in alerts], ["X-ABC1", "Y-DEF2"])
        self.assertEqual([a["jumps"] for a in alerts], [2, 4])
        self.assertEqual([a["class"] for a in alerts], ["sighting", "direction"])
        self.assertEqual(alerts[0]["text"], "X-ABC1 +3 nv")

    def test_missing_file_is_off(self):
        self.assertEqual(bridge.read_bridge(self.path, now=NOW),
                         ("off", [], None))

    def test_broken_json_is_off(self):
        self._write("{isto nao e json")
        self.assertEqual(bridge.read_bridge(self.path, now=NOW),
                         ("off", [], None))

    def test_schema_two_is_off_with_empty_alerts(self):
        self._write(_payload(schema=2, alerts=[_alert()]))
        self.assertEqual(bridge.read_bridge(self.path, now=NOW),
                         ("off", [], None))

    def test_old_written_at_is_stale_but_alerts_survive(self):
        self._write(_payload(written_at="2026-12-04T18:58:59Z",
                             alerts=[_alert(), _alert(event_id=2, jumps=4)]))
        state, alerts, home = bridge.read_bridge(self.path, now=NOW)
        self.assertEqual(state, "stale")
        self.assertEqual([a["event_id"] for a in alerts], [1, 2])
        self.assertEqual(home, "P-UCRP")

    def test_exactly_sixty_seconds_is_still_ok(self):
        self._write(_payload(written_at="2026-12-04T18:59:10Z"))
        self.assertEqual(bridge.read_bridge(self.path, now=NOW)[0], "ok")

    def test_unreadable_written_at_is_stale(self):
        self._write(_payload(written_at="ontem"))
        self.assertEqual(bridge.read_bridge(self.path, now=NOW)[0], "stale")

    def test_malformed_alerts_are_ignored(self):
        valid = _alert(event_id=7, system="Z-ZZZ9", jumps=0, klass="direction")
        self._write(_payload(alerts=[
            _alert(event_id="123"),                 # event_id string
            _alert(event_id=True),                  # event_id bool
            _alert(jumps=True),                     # jumps bool
            _alert(jumps=-1),                       # jumps negativo
            _alert(klass="unknown"),                # classe desconhecida
            _alert(system=""),                      # system vazio
            _alert(occurred_at=""),                 # occurred_at vazia
            _alert(text=3),                         # text nao e str
            "nao e dict",
            valid,
        ]))
        state, alerts, _ = bridge.read_bridge(self.path, now=NOW)
        self.assertEqual(state, "ok")
        self.assertEqual([a["event_id"] for a in alerts], [7])
        self.assertEqual(alerts[0]["system"], "Z-ZZZ9")

    def test_empty_text_is_valid(self):
        self._write(_payload(alerts=[_alert(text="")]))
        state, alerts, _ = bridge.read_bridge(self.path, now=NOW)
        self.assertEqual(state, "ok")
        self.assertEqual(alerts[0]["text"], "")

    def test_alerts_keep_file_order(self):
        self._write(_payload(alerts=[
            _alert(event_id=9, jumps=5),
            _alert(event_id=3, jumps=1),
            _alert(event_id=5, jumps=3),
        ]))
        _, alerts, _ = bridge.read_bridge(self.path, now=NOW)
        self.assertEqual([a["event_id"] for a in alerts], [9, 3, 5])

    def test_nearest_alert_uses_lowest_jumps_and_first_on_tie(self):
        alerts = [
            _alert(event_id=1, jumps=5),
            _alert(event_id=2, jumps=2),
            _alert(event_id=3, jumps=8),
            _alert(event_id=4, jumps=2),
        ]
        self.assertEqual(bridge.nearest_alert(alerts)["event_id"], 2)
        self.assertIsNone(bridge.nearest_alert([]))
        self.assertIsNone(bridge.nearest_alert(None))

    def test_nearest_alert_skips_malformed_items(self):
        alerts = [
            _alert(event_id=1, jumps=True),
            _alert(event_id=2, jumps=4),
            "nao e dict",
        ]
        self.assertEqual(bridge.nearest_alert(alerts)["event_id"], 2)

    def test_config_path_wins_over_default(self):
        with patch.object(bridge, "_load_config",
                          return_value={"intel_bridge_path": self.path}):
            self.assertEqual(bridge.bridge_path(), self.path)

    def test_empty_config_path_uses_default(self):
        with patch.object(bridge, "_load_config",
                          return_value={"intel_bridge_path": "  "}):
            self.assertEqual(bridge.bridge_path(), bridge.default_bridge_path())

    def test_read_bridge_without_path_uses_config(self):
        self._write(REAL_BRIDGE)
        with patch.object(bridge, "_load_config",
                          return_value={"intel_bridge_path": self.path}):
            self.assertEqual(bridge.read_bridge(now=NOW)[0], "ok")

    def test_eve_intel_home_is_respected(self):
        with patch.dict(os.environ, {"EVE_INTEL_HOME": self._tmp.name},
                        clear=True):
            self.assertEqual(
                bridge.default_bridge_path(),
                os.path.join(self._tmp.name, "ess-bridge.json"))

    def test_xdg_config_home_is_respected(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": self._tmp.name},
                        clear=True), \
                patch.object(bridge.sys, "platform", "linux"):
            self.assertEqual(
                bridge.default_bridge_path(),
                os.path.join(self._tmp.name, "eve-intel", "ess-bridge.json"))

    def test_windows_uses_appdata_and_eve_intel_case(self):
        with patch.dict(os.environ, {"APPDATA": self._tmp.name}, clear=True), \
                patch.object(bridge.sys, "platform", "win32"):
            self.assertEqual(
                bridge.default_bridge_path(),
                os.path.join(self._tmp.name, "EVE-Intel", "ess-bridge.json"))

    def test_read_bridge_never_raises(self):
        self.assertEqual(bridge.read_bridge(object(), now=NOW),
                         ("off", [], None))


class ParseBridgeTest(unittest.TestCase):
    """``parse_bridge``: mesmo contrato do ``read_bridge``, direto no payload."""

    def test_ok_payload_reads_alerts_and_home(self):
        state, alerts, home = bridge.parse_bridge(
            json.loads(REAL_BRIDGE), now=NOW)
        self.assertEqual(state, "ok")
        self.assertEqual(home, "P-UCRP")
        self.assertEqual([a["event_id"] for a in alerts], [123, 118])

    def test_old_written_at_is_stale_but_alerts_survive(self):
        state, alerts, home = bridge.parse_bridge(
            _payload(written_at="2026-12-04T18:58:59Z",
                     alerts=[_alert(), _alert(event_id=2, jumps=4)]),
            now=NOW)
        self.assertEqual(state, "stale")
        self.assertEqual([a["event_id"] for a in alerts], [1, 2])
        self.assertEqual(home, "P-UCRP")

    def test_invalid_payload_is_off(self):
        for payload in ("nao e dict", [1], None, _payload(schema=2),
                        _payload(schema=True), _payload(schema="1")):
            with self.subTest(payload=payload):
                self.assertEqual(bridge.parse_bridge(payload, now=NOW),
                                 ("off", [], None))

    def test_malformed_alerts_are_ignored(self):
        valid = _alert(event_id=7, system="Z-ZZZ9", jumps=0, klass="direction")
        state, alerts, _ = bridge.parse_bridge(_payload(alerts=[
            _alert(event_id="123"),
            _alert(event_id=True),
            _alert(jumps=-1),
            _alert(klass="unknown"),
            "nao e dict",
            valid,
        ]), now=NOW)
        self.assertEqual(state, "ok")
        self.assertEqual([a["event_id"] for a in alerts], [7])

    def test_never_raises_on_bad_now(self):
        self.assertEqual(bridge.parse_bridge(json.loads(REAL_BRIDGE),
                                             now=object()),
                         ("off", [], None))


class IntelLineTest(unittest.TestCase):
    def test_ok_uses_nearest_alert_by_lowest_jumps(self):
        alerts = [
            _alert(event_id=1, jumps=4, system="Y-DEF2",
                   occurred_at="2026-12-04T18:58:10Z"),
            _alert(event_id=2, jumps=2, system="X-ABC1"),
        ]
        text, level = bridge.format_intel_line("ok", alerts, now=NOW)
        self.assertEqual(text, "Intel: hostil a 2 jumps - X-ABC1 (ha 0 min)")
        self.assertEqual(level, "alerta")

    def test_zero_jumps_says_no_home(self):
        text, level = bridge.format_intel_line(
            "ok", [_alert(jumps=0, system="P-UCRP")], now=NOW)
        self.assertEqual(text, "Intel: hostil no home - P-UCRP (ha 0 min)")
        self.assertEqual(level, "alerta")

    def test_ok_without_alerts_shows_nothing(self):
        self.assertEqual(bridge.format_intel_line("ok", [], now=NOW),
                         ("", "nada"))

    def test_stale_shows_no_signal_even_with_alerts(self):
        self.assertEqual(
            bridge.format_intel_line("stale", [_alert()], now=NOW),
            ("Intel: sem sinal", "aviso"))

    def test_off_shows_nothing(self):
        self.assertEqual(bridge.format_intel_line("off", [_alert()], now=NOW),
                         ("", "nada"))
        self.assertEqual(bridge.format_intel_line("off", [], now=NOW),
                         ("", "nada"))

    def test_minutes_are_whole_and_never_negative(self):
        text, _ = bridge.format_intel_line(
            "ok", [_alert(occurred_at="2026-12-04T18:57:41Z")], now=NOW)
        self.assertTrue(text.endswith("(ha 2 min)"), text)
        text, _ = bridge.format_intel_line(
            "ok", [_alert(occurred_at="2026-12-04T19:05:00Z")], now=NOW)
        self.assertTrue(text.endswith("(ha 0 min)"), text)
        text, _ = bridge.format_intel_line(
            "ok", [_alert(occurred_at="ontem")], now=NOW)
        self.assertTrue(text.endswith("(ha 0 min)"), text)

    def test_aware_now_is_accepted(self):
        aware = NOW.replace(tzinfo=timezone.utc)
        text, level = bridge.format_intel_line(
            "ok", [_alert(occurred_at="2026-12-04T18:57:41Z")], now=aware)
        self.assertEqual(level, "alerta")
        self.assertTrue(text.endswith("(ha 2 min)"), text)


class NewEventIdsTest(unittest.TestCase):
    def test_returns_only_unseen_valid_ids(self):
        alerts = [
            _alert(event_id=1),
            _alert(event_id=2),
            _alert(event_id=2),
            _alert(event_id=True),
            _alert(event_id="3"),
            "nao e dict",
        ]
        self.assertEqual(bridge.new_event_ids({1}, alerts), {2})

    def test_no_seen_or_no_alerts(self):
        self.assertEqual(bridge.new_event_ids(None, [_alert(event_id=5)]), {5})
        self.assertEqual(bridge.new_event_ids({5}, None), set())


class IntelMonitorTest(unittest.TestCase):
    def test_first_read_is_silent_and_marks_existing_as_seen(self):
        monitor = bridge.IntelMonitor()
        self.assertEqual(
            monitor.register([_alert(event_id=1), _alert(event_id=2)]), set())
        self.assertTrue(monitor.primed)
        self.assertEqual(monitor.seen, {1, 2})
        self.assertEqual(
            monitor.register([_alert(event_id=1), _alert(event_id=2),
                              _alert(event_id=3)]), {3})
        self.assertEqual(
            monitor.register([_alert(event_id=1), _alert(event_id=2),
                              _alert(event_id=3)]), set())

    def test_empty_first_read_still_primes(self):
        monitor = bridge.IntelMonitor()
        self.assertEqual(monitor.register([]), set())
        self.assertEqual(monitor.register([_alert(event_id=7)]), {7})


if __name__ == "__main__":
    unittest.main()
