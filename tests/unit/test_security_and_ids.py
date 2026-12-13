"""Hitelesitesi segedfunkciok es azonositok."""

from __future__ import annotations

import uuid

import pytest

from app.config import Settings
from app.ids import uuid7
from app.security import (
    compare_token,
    generate_token,
    hash_password,
    issue_session,
    read_session,
    verify_password,
)
from app.services.tokens import hash_token

pytestmark = pytest.mark.unit


@pytest.fixture
def settings() -> Settings:
    return Settings(secret_key="a" * 48)


class TestJelszo:
    def test_helyes_jelszo(self) -> None:
        stored = hash_password("titkos-jelszo-123")
        assert verify_password("titkos-jelszo-123", stored) is True

    def test_hibas_jelszo(self) -> None:
        stored = hash_password("titkos-jelszo-123")
        assert verify_password("mas-jelszo", stored) is False

    def test_ures_hash_mindig_elbukik(self) -> None:
        assert verify_password("barmi", "") is False

    def test_hibas_formatumu_hash_nem_dob_kivetelt(self) -> None:
        assert verify_password("barmi", "ez-nem-argon2-hash") is False

    def test_a_hash_soha_nem_tartalmazza_a_jelszot(self) -> None:
        stored = hash_password("nagyonTitkos")
        assert "nagyonTitkos" not in stored
        assert stored.startswith("$argon2id$")

    def test_ket_hash_kulonbozo_sot(self) -> None:
        assert hash_password("ugyanaz") != hash_password("ugyanaz")


class TestSession:
    def test_kiadas_es_olvasas(self, settings: Settings) -> None:
        token = issue_session(settings, "a@b.test")
        assert read_session(settings, token) == "a@b.test"

    def test_hamisitott_token_elbukik(self, settings: Settings) -> None:
        assert read_session(settings, "nem-ervenyes-token") is None

    def test_mas_kulccsal_alairt_token_elbukik(self, settings: Settings) -> None:
        token = issue_session(Settings(secret_key="b" * 48), "a@b.test")
        assert read_session(settings, token) is None

    def test_lejart_token(self, settings: Settings) -> None:
        short = Settings(secret_key="a" * 48, session_max_age_seconds=-1)
        token = issue_session(short, "a@b.test")
        assert read_session(short, token) is None


class TestTokenOsszehasonlitas:
    def test_egyezo(self) -> None:
        assert compare_token("abc", "abc") is True

    def test_eltero(self) -> None:
        assert compare_token("abc", "abd") is False

    def test_ures_elvart_mindig_hamis(self) -> None:
        assert compare_token("abc", "") is False

    def test_api_token_csak_hashelve_tarolodik(self) -> None:
        raw = generate_token()
        digest = hash_token(raw)
        assert raw not in digest
        assert len(digest) == 64
        assert hash_token(raw) == digest


class TestUuid7:
    def test_verzio_es_variant(self) -> None:
        value = uuid7()
        assert value.version == 7
        assert value.variant == uuid.RFC_4122

    def test_idorendezett(self) -> None:
        values = [uuid7() for _ in range(200)]
        assert [str(v) for v in values] == sorted(str(v) for v in values)

    def test_egyediseg(self) -> None:
        assert len({uuid7() for _ in range(10_000)}) == 10_000

    def test_monoton_egy_milliszekundumon_belul(self) -> None:
        """A monotonitas az adatbazis-index lokalitasanak es a sorrendnek a feltetele."""
        values = [uuid7() for _ in range(5_000)]
        assert values == sorted(values, key=str)
        # Valoban egy szuk idoablakban keletkeztek:
        timestamps = {value.int >> 80 for value in values}
        assert len(timestamps) <= 50

    def test_parhuzamos_generalas_is_egyedi(self) -> None:
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: uuid7(), range(8_000)))
        assert len(set(results)) == 8_000
