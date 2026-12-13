# Felhasználói folyamatok

Három folyamat, mindegyikhez **automatizált ellenőrzés**. A harmadik hibautat
jár be — a követelmény ezt külön kéri.

| # | Folyamat | Mi bizonyítja |
|---|---|---|
| 1 | Szemeszter és tantárgy felvétele | `tests/integration/test_api_contract.py`, `test_htmx_surface.py` |
| 2 | Jegyzet feltöltése és feldolgozása | `tests/integration/test_note_lifecycle.py` |
| 3 | **Hiba és helyreállás** feldolgozás közben | `test_note_lifecycle.py` + `scripts/chaos/` |

Az 1. és 2. folyamat a `make smoke`-ban is végigfut — valódi Postgres, Redis
és objektumtár ellen, HTTP-n keresztül, **bejelentkezve** (21 ellenőrzés). A
3. folyamatot a `make chaos` bizonyítja, mert ahhoz hibát kell injektálni.

---

## 1. Szemeszter és tantárgy felvétele

**Cél:** a felhasználó felveszi a félévét, és rögzíti a tantárgyait.

1. Bejelentkezés (`/login`) → süti + CSRF-token.
2. `/semesters` → új szemeszter: név, kezdő- és záródátum.
3. A szemeszter oldalán → új tantárgy: kód, név, kredit, oktató.
4. A kreditösszeg **azonnal frissül**, HTMX out-of-band swappel — nem kell
   újratölteni az oldalt.
5. A tantárgylista állapot szerint szűrhető.

**Hibaút ugyanitt:** ugyanazzal a kóddal felvett második tantárgy `409`-et ad,
és a hibát HTML-töredékként mutatja a felületen (nem hibaoldalt). Ugyanaz a
művelet az API-n `application/problem+json`-t ad.

Ezt a duplikáció-ellenőrzés `SELECT`-tel végzi, nem `IntegrityError`
elkapásával — [erről a döntésről](ai-usage.md#savepoint) az AI-napló szól.

---

## 2. Jegyzet feltöltése és feldolgozása

**Cél:** a felhasználó feltölt egy PDF-et, és használható jegyzetet kap.

1. A tantárgy oldalán → fájl kiválasztása, feltöltés.
2. A kiszolgáló **ellenőrzi a MIME-típust a tartalom első bájtjaiból**, nem a
   kiterjesztésből, elmenti az objektumtárba, és `pending` állapotú rekordot
   készít.
3. A felület HTMX-szel kérdez rá az állapotra (2 másodpercenként).
4. A worker: szöveg kinyerése, oldalszám, előnézeti kép → `ready`.
5. A pollozás **megáll** — a végállapotban a töredék nem tartalmaz
   `hx-trigger`-t. Nincs végtelen kérdezés.
6. A letöltés **előre aláírt URL**-re irányít (`302`), a fájl nem a Pythonon
   megy át.

**Amit ez a folyamat megenged:**

| Eset | Válasz |
|---|---|
| ugyanaz a fájl még egyszer | `409` — ellenőrzőösszeg szerinti duplikáció |
| nem támogatott típus (pl. `.exe`) | `415` |
| `.pdf` kiterjesztés, de ZIP-tartalom | `quarantined`, letöltés `410` |

---

## 3. Hiba és helyreállás  *(a követelmény által kért hibaút)*

**Cél:** egy átmeneti hiba ne vesszen el, és ne is hasaljon el véglegesen.

```
feltöltés ──► pending ──► processing ──► [az objektumtár nem elérhető]
                                              │
                                              ▼
                                          failed  (job_run: TransientFailure)
                                              │  a hiba elmúlik
                                              ▼
                              újrapróbálkozás ──► ready
```

1. A hiba kiváltása: `UNITRACK_FAULT_INJECT=storage_down` (vagy
   `note_preview_fail`).
2. A feldolgozás elhasal, a rekord `failed` lesz, és a `job_run` táblába
   bekerül a kísérlet az okkal.
3. A felületen a jegyzet sora **"Újrapróbálás" gombot** kap — a felhasználó
   nem kerül zsákutcába.
4. A hiba megszűnése után az újrapróbálkozás `ready`-t ad.
5. Ha csak az előnézet hasalt el, az állapot `partial`: a jegyzet
   **használható**, és a `/settings/backfill` később pótolja az előnézetet.

**Mi bizonyítja:**

```bash
make chaos        # négy forgatókönyv -> docs/evidence/chaos-*.md
```

| Forgatókönyv | Mit mutat |
|---|---|
| 1. worker összeomlása | a feladat nem veszik el, a `lease_reaper` felszabadítja |
| 2. objektumtár kiesése | a feldolgozás nem fejeződik be véglegesen hibásan; a hiba elmúltával `ready` |
| 3. adatbázis kiesése | a `/readyz` elbukik, a pod nem kap forgalmat, majd helyreáll |
| 4. GitHub kiesése | `stale` állapot, a gyorsítótár érvényes, `degraded_mode` = 1 |
