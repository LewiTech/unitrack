"""Az allapotgepek es az ujraprobalkozasi strategia egysegtesztjei.

Ezek a fuggvenyek dontik el, hogy egy hiba atmeneti-e, mennyit kell varni, es
mikor adjuk fel. Ha ezek rosszak, a rendszer vagy tul gyakran terheli a kulso
szolgaltatast, vagy indokolatlanul veglegesnek tekinti a hibat.
"""

from __future__ import annotations

import datetime as dt

import pytest

from app.models import NoteStatus, RepoSyncStatus
from app.services.jobs import backoff_seconds, retry_schedule
from app.services.repos import ERROR_BACKOFF, error_backoff

pytestmark = pytest.mark.unit


class TestNoteBackoff:
    def test_exponencialis_novekedes(self) -> None:
        assert retry_schedule(5) == [10, 40, 160, 640, 2560]

    def test_felso_korlat(self) -> None:
        assert backoff_seconds(10) == 2700
        assert backoff_seconds(100) == 2700

    def test_ervenytelen_bemenet_elso_lepest_ad(self) -> None:
        assert backoff_seconds(0) == backoff_seconds(1) == 10
        assert backoff_seconds(-5) == 10

    def test_monoton(self) -> None:
        values = [backoff_seconds(i) for i in range(1, 12)]
        assert values == sorted(values)


class TestRepoBackoff:
    def test_lepcsozetes(self) -> None:
        assert error_backoff(1) == dt.timedelta(minutes=1)
        assert error_backoff(3) == dt.timedelta(minutes=20)
        assert error_backoff(5) == dt.timedelta(hours=6)

    def test_felso_korlat_megtartja_az_utolsot(self) -> None:
        assert error_backoff(99) == ERROR_BACKOFF[-1]

    def test_nulla_es_negativ(self) -> None:
        assert error_backoff(0) == ERROR_BACKOFF[0]
        assert error_backoff(-1) == ERROR_BACKOFF[0]


class TestNoteStatus:
    @pytest.mark.parametrize(
        ("status", "terminal"),
        [
            (NoteStatus.PENDING, False),
            (NoteStatus.PROCESSING, False),
            (NoteStatus.READY, True),
            (NoteStatus.QUARANTINED, True),
            # A `partial` es a `failed` nem vegallapot: a backfill celpontjai.
            (NoteStatus.PARTIAL, False),
            (NoteStatus.FAILED, False),
        ],
    )
    def test_vegallapotok(self, status: NoteStatus, terminal: bool) -> None:
        assert status.is_terminal is terminal


class TestRepoSyncStatus:
    @pytest.mark.parametrize(
        ("status", "degraded"),
        [
            (RepoSyncStatus.OK, False),
            (RepoSyncStatus.PENDING, False),
            (RepoSyncStatus.SYNCING, False),
            (RepoSyncStatus.STALE, True),
            (RepoSyncStatus.RATE_LIMITED, True),
            (RepoSyncStatus.ERROR, True),
            (RepoSyncStatus.NOT_FOUND, True),
        ],
    )
    def test_degradalt_allapotok(self, status: RepoSyncStatus, degraded: bool) -> None:
        """A degradalt allapot az, ahol van adat, de nem friss vagy nem hiteles."""
        assert status.is_degraded is degraded
