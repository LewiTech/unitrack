# Architektúra

## Mit csinál

Egyetemi tanulmánykövető, egy felhasználóra méretezve: szemeszterek,
tantárgyak, saját jegyzetek, oktatói anyagok, vizsgaidőpontok és git-repók.

A lényeg, ami DevOps-szempontból érdekessé teszi: a **jegyzetfeltöltés nem
fejezhető be a HTTP-kérés alatt**. A PDF-ből oldalszámot és szöveget kell
nyerni, előnézetet kell rajzolni. Ez aszinkron feldolgozás, ami elhasalhat,
újrapróbálható, és mérni kell. Erre épül a megfigyelhetőség és a hibatűrés.

## A rendszer

```
                    ┌──────────────────────────────────┐
  böngésző ────────►│  api  (uvicorn)                  │
  HTMX              │  HTML-oldalak + REST API         │
                    │  ugyanaz a szolgáltatási réteg   │
                    └────┬──────────┬──────────┬───────┘
                         │          │          │
  curl / ICS ───────────►│          │          │
                    ┌────▼────┐ ┌───▼────┐ ┌───▼────────┐
                    │Postgres │ │ Redis  │ │objektumtár │
                    │ adat    │ │  sor   │ │  fájlok    │
                    └────▲────┘ └───▲────┘ └───▲────────┘
                         │          │          │
                    ┌────┴──────────┴──────────┴───────┐
                    │  worker  (arq)                   │
                    │  jegyzet-feldolgozás, repo-sync, │
                    │  karbantartó cronok              │
                    └──────────────┬───────────────────┘
                                   │
                              GitHub API
```

**Egy image, két futtatási mód.** Az `api` és a `worker` ugyanabból a
konténerképből indul, más belépési ponttal. Így nem tudnak szétcsúszni, és egy
image-et kell építeni, vizsgálni és aláírni.

## Két felület, egy szolgáltatási réteg

| | HTML (HTMX) | REST API |
|---|---|---|
| ki használja | böngésző | szkriptek, ICS-naptár |
| hitelesítés | süti + CSRF | `Authorization: Bearer ut_...` |
| hiba formátuma | HTML-töredék | `application/problem+json` (RFC 9457) |

Mindkettő az `app/services/` réteget hívja — **nincs duplikált üzleti logika**.
Az API-szerződést a `tests/integration/test_api_contract.py` (27 teszt), a
HTML-felületet a `test_htmx_surface.py` tartja karban.

## Adatmodell

Tíz tábla. A nyilak az idegen kulcsok:

```
app_user ──┬── semester ── course ──┬── note ──── job_run
           │                        ├── material
           ├── api_token            ├── course_event
           │                        └── repo_link ── job_run
           └── pending_deletion
```

| Tábla | Mire jó |
|---|---|
| `app_user` | a felhasználó (a `user` a Postgresben fenntartott szó) |
| `api_token` | API-kulcsok, hash-elve, `read`/`write` jogosultsággal |
| `semester` | szemeszter, archiválható |
| `course` | tantárgy: kód, név, kredit, oktató, állapot |
| `note` | **saját** jegyzet + feldolgozási állapot |
| `material` | **oktatói** anyag: fájl vagy link (videó is) |
| `course_event` | vizsga, beadás, konzultáció — ebből készül az ICS-naptár |
| `repo_link` | git-repó + a GitHubról gyorsítótárazott állapot |
| `job_run` | **minden** aszinkron futás nyoma: kísérlet, hiba, tartam |
| `pending_deletion` | törölt fájlok, amiket a szemétgyűjtő még el fog takarítani |

A `job_run` nem kényelmi tábla: ez a bizonyíték arra, hogy egy átmeneti hiba
után a feldolgozás újrapróbálkozott és sikerült.

## Két állapotgép

Ez a rendszer legérdekesebb része, és tesztek tartják karban
(`tests/unit/test_state_machines.py`).

### Jegyzet-feldolgozás

```
pending ──► processing ──┬──► ready        minden sikerült
                         ├──► partial      a szöveg megvan, az előnézet nem
                         ├──► failed       átmeneti hiba, újrapróbálható
                         └──► quarantined  a tartalom nem az, aminek mondja magát
```

A `partial` és a `quarantined` szándékos különbségtétel:

- **`partial`** — a jegyzet használható, csak nincs előnézet. Újrafuttatható.
- **`quarantined`** — a fájl MIME-típusa nem egyezik a tartalom első
  bájtjaival. A letöltés `410`-et ad, az újrafeldolgozás szintén. Ez nem hiba,
  hanem **elhárított támadás**.

### Repó-szinkronizálás

```
pending ──► syncing ──┬──► ok
                      ├──► stale         a GitHub elérhetetlen, a gyorsítótár érvényes
                      ├──► rate_limited  elfogyott a kvóta, később újra
                      ├──► error
                      └──► not_found     törölt vagy priváttá tett repó
```

A `stale` a kulcs: ha a GitHub leáll, a felület **nem hibázik**, hanem a
legutóbbi ismert állapotot mutatja, jelöléssel. Az
`unitrack_degraded_mode` metrika 1 lesz. Ezt a `make chaos` 4. forgatókönyve
bizonyítja.

## Megfigyelhetőség

- **Metrika**: saját `CollectorRegistry`, a `/metrics` végponton. A késés-hiszto\
gram egyik határa **pontosan 0,2 s** — mert ez az SLO küszöbe, és különben
interpolálni kellene.
- **Napló**: `structlog`, JSON, `request_id` contextvar-ral. Ugyanaz az azonosító
  követhető az API-ban és a workerben.
- **Három SLI**, külön okból: elérhetőség, késés, és **feldolgozási
  frissesség**. A harmadik azért kell, mert az első kettő zöld maradna akkor is,
  ha a worker teljesen leáll. Részletek: [slo.md](slo.md).

## Hibainjektálás

A `UNITRACK_FAULT_INJECT` környezeti változóval hat hiba váltható ki
(`github_500`, `github_rate_limit`, `github_timeout`, `storage_down`,
`note_preview_fail`, `note_extract_fail`).

Ez teszi **automatizáltan ismételhetővé** a hibautakat: a tesztek és a
`make chaos` ugyanazokat a kapcsolókat használják. Nincs értékfájlban
bekapcsolva, és a `make check` (`envs`) elhasal, ha valaki beírja.

## Amit szándékosan nem tartalmaz

| Nincs | Miért |
|---|---|
| több felhasználó, jogosultsági rendszer | a követelmény "egy fős méretre szabott"; a tulajdonjog-ellenőrzés viszont megvan (`app/services/ownership.py`) |
| SPA frontend | külön build, külön CI-lépés, külön image — [ADR-0001](adr/0001-stack.md) |
| szórvány (tracing) | két folyamatnál a `request_id` ugyanazt adja — [ADR-0006](adr/0006-megfigyelhetoseg.md) |
| felhős (Hetzner, AWS) telepítés | a követelmény a reprodukálhatóság; egy ki nem próbált felhős modul csak kód — [ADR-0004](adr/0004-telepites.md) |
