"""EVE Timer: config.constants."""

import re


TOTAL_SECONDS = 20 * 60
IRREGULAR_SECONDS = 15 * 60


ALERT_AT = 5 * 60 + 55


SESSION_GAP_SECONDS = TOTAL_SECONDS + 300


STALE_SESSION_SECONDS = TOTAL_SECONDS + 60


_MAX_LOG_WINDOW = 64 * 1024 * 1024


PAYOUTS_MAX = 500


BURST_WINDOW_S   = 60


BURST_MIN_WAVES  = 7


BURST_GAP_S      = 15


BURST_WAVE_GAP_S = 2


BURST_DEDUP_S    = 300


_BOUNTY_RE = re.compile(r"added to (?:your )?next bounty payout", re.IGNORECASE)


_TIMESTAMP_RE = re.compile(r"\[\s*(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2})\s*\]")


WIN_START_W, WIN_START_H = 300, 240


WIN_PICK_W, WIN_PICK_H = 360, 440


WIN_TIMER_W, WIN_TIMER_H = 230, 168


WIN_TIMER_COMPACT_W, WIN_TIMER_COMPACT_H = 190, 132


WIN_TIMER_ULTRA_W, WIN_TIMER_ULTRA_H = 210, 58


_BOUNTY_ISK_RE = re.compile(r'color=0xff00aa00>([\d.]+)\s*ISK')


_DEALT_RE = re.compile(
    r'\(combat\).*?0xff00ffff><b>(\d+)</b>.*?to</font>\s*<b><color=0xffffffff>([^<]+)</b>')


_TAKEN_RE = re.compile(
    r'\(combat\).*?0xffcc0000><b>(\d+)</b>.*?from</font>\s*<b><color=0xffffffff>([^<]+)</b>')


_NAMED_OFFICERS = ('Dread Guristas', 'Shadow Serpentis', 'Dark Blood',
                   'True Sansha', 'Domination', 'Dread Pith', 'Guristas Dreadnought')


WINDOW_OPTIONS = [(1, "1h"), (6, "6h"), (24, "24h"), (72, "3d"), (0, "Sessão")]

