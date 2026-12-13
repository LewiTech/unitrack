# ADR-0001 — FastAPI + HTMX monolit, két futtatási módban

## Helyzet

Egy fős projekt, egyetemi tárgyakhoz: tantárgyak, jegyzetek, vizsgaidőpontok,
git-repók. A DevOps-követelmények (tesztelés, CI, telepítés, megfigyelhetőség)
akkor mutathatók meg hitelesen, ha van egy valóban működő alkalmazás alattuk.

## Döntés

- **Python 3.13 + FastAPI** a kiszolgálón.
- **Jinja2 + HTMX** a felületen, külön frontend-build **nélkül**.
- **Egy kódbázis, egy image, két futtatási mód**: `api` (uvicorn) és `worker`
  (arq). Ugyanaz a szolgáltatási réteg szolgálja ki a HTML-oldalakat és a REST
  API-t.

## Miért

| Alternatíva | Miért nem |
|---|---|
| React/Vue SPA | külön build, külön lockfile, külön CI-lépés, külön image — egy fős projektben ez a DevOps-munkát duplázza, nem a terméket javítja |
| Django | a beépített admin elvinné a felületet, de a REST API és az aszinkron feldolgozás külön csomagokat kér |
| Mikroszolgáltatások | 3-4 szolgáltatás egy fős üzemeltetéssel annyi felületet ad, amennyit nem lehet tisztességesen megfigyelni |

A HTMX ára, hogy a részleges frissítésekhez szerveroldali HTML-töredékeket kell
írni. Ez a töredék viszont **ugyanaz az adat**, mint amit az API ad —
a `docs/architecture.md` "Két felület, egy szolgáltatási réteg" pontja mutatja.

## Mit adtunk fel

Nincs offline működés és nincs gazdag kliensoldali állapot. A felület
böngészőfrissítésre épül, HTMX-szel finomítva. A `_method` felülírás miatt
JavaScript nélkül is működik minden űrlap.
