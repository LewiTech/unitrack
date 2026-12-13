"""Megjelenitesi es urlapertelmezesi egysegtesztek.

A legfontosabb ellenorzes itt az idozona-kezeles: a tarolas UTC-ben tortenik, a
megjelenites es a bevitel `Europe/Budapest` szerint. Ez a naptari funkciok
leggyakoribb rejtett hibaforrasa - ezert kap teli es nyari idoszamitasra is
kulon tesztet.
"""

from __future__ import annotations

import datetime as dt

import pytest

from app.errors import ValidationError
from app.web.filters import (
    filesize,
    hu_date,
    hu_datetime,
    hu_number,
    hu_time,
    note_status_label,
    relative_time,
    truncate_chars,
)
from app.web.forms import (
    clean_text,
    parse_bool,
    parse_date,
    parse_int,
    parse_local_datetime,
    require_text,
)

pytestmark = pytest.mark.unit


class TestIdozona:
    def test_teli_idoszamitas_utc_plusz_egy(self) -> None:
        value = parse_local_datetime("2026-12-13T23:59", "starts_at")
        assert value == dt.datetime(2026, 12, 13, 22, 59, tzinfo=dt.UTC)

    def test_nyari_idoszamitas_utc_plusz_ketto(self) -> None:
        value = parse_local_datetime("2026-07-01T10:00", "starts_at")
        assert value == dt.datetime(2026, 7, 1, 8, 0, tzinfo=dt.UTC)

    def test_megjelenites_visszaalakit_helyi_idore(self) -> None:
        stored = dt.datetime(2026, 12, 13, 22, 59, tzinfo=dt.UTC)
        assert hu_time(stored) == "23:59"
        assert hu_datetime(stored) == "2026. 12. 13. 23:59"

    def test_korbejaras_teli_es_nyari_idoben(self) -> None:
        for text in ("2026-01-15T08:30", "2026-06-15T08:30"):
            stored = parse_local_datetime(text, "x")
            assert stored is not None
            assert hu_time(stored) == "08:30"

    def test_idozona_nelkuli_ertek_utc_nek_szamit(self) -> None:
        naive = dt.datetime(2026, 3, 1, 12, 0)
        assert hu_time(naive) == "13:00"


class TestRelativeTime:
    @pytest.mark.parametrize(
        ("delta", "expected"),
        [
            (dt.timedelta(seconds=10), "most"),
            (dt.timedelta(minutes=12), "12 perccel ezelott"),
            (dt.timedelta(hours=5), "5 oraval ezelott"),
            (dt.timedelta(days=2), "2 nappal ezelott"),
            (dt.timedelta(days=70), "2 honappal ezelott"),
            (dt.timedelta(days=800), "2 evvel ezelott"),
        ],
    )
    def test_multbeli(self, delta: dt.timedelta, expected: str) -> None:
        now = dt.datetime(2026, 6, 1, 12, 0, tzinfo=dt.UTC)
        assert relative_time(now - delta, now) == expected

    def test_jovobeli(self) -> None:
        now = dt.datetime(2026, 6, 1, 12, 0, tzinfo=dt.UTC)
        assert relative_time(now + dt.timedelta(days=3), now) == "3 nap mulva"

    def test_nincs_adat(self) -> None:
        assert relative_time(None) == "nincs adat"


class TestFormazok:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(None, "-"), (0, "-"), (400, "400 B"), (1536, "1,5 kB"), (5_242_880, "5,0 MB")],
    )
    def test_filesize(self, value: int | None, expected: str) -> None:
        assert filesize(value) == expected

    def test_hu_number_ezres_csoportositas(self) -> None:
        # Nem-torheto szokoz (U+00A0) az ezres valaszto.
        assert hu_number(1234567) == "1\u00a0234\u00a0567"

    def test_truncate_chars(self) -> None:
        assert truncate_chars("a" * 100, 20) == "a" * 19 + "…"
        assert truncate_chars("rovid", 20) == "rovid"
        assert truncate_chars(None, 20) == ""

    def test_hu_date_datum_es_idopont_is(self) -> None:
        assert hu_date(dt.date(2026, 1, 5)) == "2026. 01. 05."
        assert hu_date(dt.datetime(2026, 1, 5, 23, 30, tzinfo=dt.UTC)) == "2026. 01. 06."

    def test_allapot_cimkek_magyarul(self) -> None:
        assert note_status_label("processing") == "Feldolgozas alatt"
        assert note_status_label("ismeretlen") == "ismeretlen"


class TestUrlapertelmezes:
    def test_hibas_datum_mezoszintu_hibat_ad(self) -> None:
        with pytest.raises(ValidationError) as excinfo:
            parse_date("2026-13-45", "start_date")
        assert "start_date" in excinfo.value.field_errors

    def test_hianyzo_kotelezo_datum(self) -> None:
        with pytest.raises(ValidationError):
            parse_date("", "start_date")

    def test_opcionalis_datum_uresen_none(self) -> None:
        assert parse_date("", "x", required=False) is None

    @pytest.mark.parametrize("raw", ["1", "true", "on", "igen", "YES"])
    def test_parse_bool_igaz(self, raw: str) -> None:
        assert parse_bool(raw) is True

    @pytest.mark.parametrize("raw", ["", "0", "false", "nem", None])
    def test_parse_bool_hamis(self, raw: str | None) -> None:
        assert parse_bool(raw) is False

    def test_parse_int_tartomany(self) -> None:
        assert parse_int("5", "credits", minimum=0, maximum=30) == 5
        with pytest.raises(ValidationError):
            parse_int("31", "credits", maximum=30)
        with pytest.raises(ValidationError):
            parse_int("-1", "credits", minimum=0)
        with pytest.raises(ValidationError):
            parse_int("nem szam", "credits")

    def test_parse_int_ures_alapertelmezest_ad(self) -> None:
        assert parse_int("", "credits", default=3) == 3

    def test_require_text(self) -> None:
        assert require_text("  cim  ", "title", "A cim") == "cim"
        with pytest.raises(ValidationError) as excinfo:
            require_text("   ", "title", "A cim")
        assert "title" in excinfo.value.field_errors

    def test_clean_text_vagja_a_hosszat(self) -> None:
        assert clean_text("x" * 500, limit=10) == "x" * 10
        assert clean_text("   ") is None
