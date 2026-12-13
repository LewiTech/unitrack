"""
UUIDv7 azonositok, monoton sorrenddel.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_COUNTER_BITS = 12
_COUNTER_MAX = (1 << _COUNTER_BITS) - 1

_lock = threading.Lock()
_last_ms = -1
_counter = 0


def uuid7() -> uuid.UUID:
    """Idorendezett, ugyanazon milliszekundumon belul is monoton UUID.

    Felepites (128 bit):
        48 bit  unix idobelyeg (ms)
         4 bit  verzio (7)
        12 bit  szamlalo az adott milliszekundumon belul
         2 bit  variant (RFC 4122)
        62 bit  veletlen
    """
    global _last_ms, _counter

    with _lock:
        now_ms = time.time_ns() // 1_000_000
        if now_ms == _last_ms:
            _counter += 1
            if _counter > _COUNTER_MAX:
                # A szamlalo betelt ebben a milliszekundumban: varunk a
                # kovetkezore. Igy a monotonitas garantalt marad.
                while now_ms <= _last_ms:
                    now_ms = time.time_ns() // 1_000_000
                _counter = 0
        elif now_ms < _last_ms:
            # Visszalepo rendszerora (NTP korrekcio): a logikai idot nem
            # engedjuk visszafele, kulonben serulne a sorrend.
            _counter += 1
            now_ms = _last_ms
            if _counter > _COUNTER_MAX:
                now_ms = _last_ms + 1
                _counter = 0
        else:
            _counter = 0
        _last_ms = now_ms
        counter = _counter

    value = (now_ms & 0xFFFF_FFFF_FFFF) << 80
    value |= 0x7 << 76
    value |= (counter & _COUNTER_MAX) << 64
    value |= 0x2 << 62
    value |= int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    return uuid.UUID(int=value)


def new_id() -> uuid.UUID:
    return uuid7()
