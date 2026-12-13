"""Uzleti szabalyok, amelyek nem igenyelnek adatbazist."""

from __future__ import annotations

import datetime as dt

import pytest

from app.errors import ValidationError
from app.models import CourseKind, CourseStatus, EventKind, MaterialType, Semester
from app.services.courses import validate_credits, validate_grade
from app.services.events import default_kind_for
from app.services.github import parse_repo_reference
from app.services.materials import validate_url
from app.services.semesters import pick_active, validate_code, validate_period

pytestmark = pytest.mark.unit


def semester(code: str, start: str, end: str, archived: bool = False) -> Semester:
    return Semester(
        code=code,
        start_date=dt.date.fromisoformat(start),
        end_date=dt.date.fromisoformat(end),
        is_archived=archived,
    )


class TestAktivSzemeszter:
    """Az aktiv szemeszter szarmaztatott, nem tarolt - igy nem lehet ket aktiv."""

    def test_a_mai_napot_tartalmazo_szemesztert_valasztja(self) -> None:
        items = [
            semester("2026/27/1", "2026-09-01", "2027-01-31"),
            semester("2026/27/2", "2027-02-01", "2027-06-30"),
        ]
        assert pick_active(items, dt.date(2026, 11, 15)).code == "2026/27/1"
        assert pick_active(items, dt.date(2027, 3, 1)).code == "2026/27/2"

    def test_ha_egyik_sem_tartalmazza_a_legutobb_kezdodottet(self) -> None:
        items = [
            semester("2025/26/1", "2025-09-01", "2026-01-31"),
            semester("2026/27/1", "2026-09-01", "2027-01-31"),
        ]
        assert pick_active(items, dt.date(2026, 7, 1)).code == "2026/27/1"

    def test_archivalt_szemesztert_nem_valaszt(self) -> None:
        items = [semester("2026/27/1", "2026-09-01", "2027-01-31", archived=True)]
        assert pick_active(items, dt.date(2026, 11, 15)) is None

    def test_ures_lista(self) -> None:
        assert pick_active([], dt.date(2026, 11, 15)) is None


class TestSzemeszterValidacio:
    @pytest.mark.parametrize("code", ["2026/27/1", "2026/27/2", "1999/00/1"])
    def test_ervenyes_kodok(self, code: str) -> None:
        assert validate_code(code) == code

    @pytest.mark.parametrize(
        "code", ["2026/1", "26/27/1", "2026/27/3", "2026-27-1", "", "2026/27/1 "]
    )
    def test_ervenytelen_kodok(self, code: str) -> None:
        if code.strip() == "2026/27/1":
            pytest.skip("a korulvago szokoz megengedett")
        with pytest.raises(ValidationError):
            validate_code(code)

    def test_a_korulvago_szokozt_levagja(self) -> None:
        assert validate_code("  2026/27/1  ") == "2026/27/1"

    def test_a_veg_nem_lehet_a_kezdet_elott(self) -> None:
        with pytest.raises(ValidationError):
            validate_period(dt.date(2027, 1, 1), dt.date(2026, 9, 1))

    def test_tul_hosszu_idoszak(self) -> None:
        with pytest.raises(ValidationError):
            validate_period(dt.date(2026, 1, 1), dt.date(2028, 1, 1))


class TestTargyValidacio:
    @pytest.mark.parametrize("credits", [0, 1, 15, 30])
    def test_ervenyes_kredit(self, credits: int) -> None:
        assert validate_credits(credits) == credits

    @pytest.mark.parametrize("credits", [-1, 31, 100])
    def test_ervenytelen_kredit(self, credits: int) -> None:
        with pytest.raises(ValidationError):
            validate_credits(credits)

    def test_teljesitett_targyhoz_jegy_kell(self) -> None:
        with pytest.raises(ValidationError) as excinfo:
            validate_grade(None, CourseStatus.COMPLETED)
        assert "grade" in excinfo.value.field_errors

    def test_mas_allapotnal_a_jegy_elhagyhato(self) -> None:
        assert validate_grade(None, CourseStatus.ACTIVE) is None

    @pytest.mark.parametrize("grade", [0, 6, -1])
    def test_ervenytelen_jegy(self, grade: int) -> None:
        with pytest.raises(ValidationError):
            validate_grade(grade, CourseStatus.ACTIVE)


class TestEsemenyAlapertelmezes:
    def test_eloadashoz_vizsga(self) -> None:
        assert default_kind_for(CourseKind.LECTURE) is EventKind.EXAM

    def test_gyakorlathoz_beadasi_hatarido(self) -> None:
        assert default_kind_for(CourseKind.PRACTICE) is EventKind.ASSIGNMENT_DUE


class TestAnyagUrl:
    @pytest.mark.parametrize("url", ["https://a.test/x", "http://a.test"])
    def test_ervenyes_sema(self, url: str) -> None:
        assert validate_url(url, MaterialType.LINK) == url

    @pytest.mark.parametrize(
        "url", ["javascript:alert(1)", "file:///etc/passwd", "ftp://a.test", "a.test"]
    )
    def test_tiltott_sema(self, url: str) -> None:
        with pytest.raises(ValidationError):
            validate_url(url, MaterialType.LINK)

    def test_link_nelkul_nem_mehet(self) -> None:
        with pytest.raises(ValidationError):
            validate_url("", MaterialType.VIDEO)

    def test_fajl_tipusnal_nincs_url(self) -> None:
        assert validate_url("https://a.test", MaterialType.FILE) is None


class TestRepoHivatkozas:
    @pytest.mark.parametrize(
        ("raw", "slug"),
        [
            ("https://github.com/Owner/repo", "Owner/repo"),
            ("https://github.com/Owner/repo.git", "Owner/repo"),
            ("https://www.github.com/a/b/", "a/b"),
            ("github.com/a/b", "a/b"),
            ("a/b", "a/b"),
            ("a.b-c/d_e.f", "a.b-c/d_e.f"),
        ],
    )
    def test_elfogadott_alakok(self, raw: str, slug: str) -> None:
        assert parse_repo_reference(raw).slug == slug

    @pytest.mark.parametrize(
        "raw", ["", "nem url", "https://gitlab.com/a/b", "https://github.com/csak-owner"]
    )
    def test_elutasitott_alakok(self, raw: str) -> None:
        with pytest.raises(ValueError):
            parse_repo_reference(raw)

    def test_normalizalt_url(self) -> None:
        ref = parse_repo_reference("github.com/Owner/Repo.git")
        assert ref.html_url == "https://github.com/Owner/Repo"
