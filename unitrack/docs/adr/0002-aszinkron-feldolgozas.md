# ADR-0002 — Aszinkron worker Redis sorral

## Helyzet

A jegyzetfeltöltés nem fejezhető be a HTTP-kérés alatt: a PDF-ből oldalszámot
és szövegkivonatot kell nyerni, előnézetet kell rajzolni, és a GitHub API-t is
hívni kell. Mindhárom lassú és mindhárom elhasalhat.

## Döntés

**arq** (Redis-alapú sor) külön worker folyamatban. A HTTP-kérés annyit tesz,
hogy elmenti a fájlt, `pending` állapotba teszi a rekordot, és beteszi a
feladatot a sorba. A felület HTMX-szel kérdez rá az állapotra, és **megáll,
amikor végállapotba ér**.

## Miért

Ez a követelmények közül kettőt egyszerre tesz bizonyíthatóvá:

- **hibatűrés**: az átmeneti hiba újrapróbálható anélkül, hogy a felhasználó
  kérése elhasalna (`job_run` tábla rögzíti a kísérleteket);
- **megfigyelhetőség**: a sorhossz és a feldolgozási késés mérhető mennyiség,
  így lehet rá SLI-t építeni (feldolgozási frissesség).

| Alternatíva | Miért nem |
|---|---|
| `BackgroundTasks` a FastAPI-ban | a folyamat újraindulásával elveszik a feladat; nem újrapróbálható |
| Celery | nehezebb, és az aszinkron támogatása 2026-ban is kényelmetlen |
| Postgres mint sor | működne, de a Redis a gyorsítótárhoz amúgy is kell |

## Mit adtunk fel

Egy futtatható egységgel több. A worker **ugyanabból az image-ből** indul, csak
más belépési ponttal — így a két mód nem tud szétcsúszni.

Az állapotgép átmeneteit (`pending → processing → ready | partial | failed |
quarantined`) a `tests/unit/test_state_machines.py` tartja karban.
