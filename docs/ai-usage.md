# AI-támogatott munkafolyamat és annak ellenőrzése

A projekt AI-asszisztenssel (Claude) készült.

## A munkamódszer

| Szakasz | Mit tett az AI | Mit tettem én |
|---|---|---|
| tervezés | adatmodell, állapotgépek, útvonalak javaslata | a téma és a hatókör kijelölése, a javaslat szűkítése |
| kód | implementáció | minden javaslat tesztet vagy futtatást kapott |
| infrastruktúra | Helm, OpenTofu, CI-munkafolyamatok | a hiányzó eszközök miatt saját statikus ellenőrzők |
| dokumentáció | első változat | szerkesztés, rövidítés, a döntések indoklása |

**A szabály, amit végig tartottam:** az AI állítása addig hipotézis, amíg nincs futtatható bizonyíték.

## Mi ellenőriz mit

```
         ┌─────────────────────────────────────────────┐
kód ────►│ 308 teszt  (177 egység + 131 integrációs)   │
         │ mypy --strict  ·  ruff                      │
         └─────────────────────────────────────────────┘
         ┌─────────────────────────────────────────────┐
konfig ─►│ make check: templates · helm · tofu ·       │
         │             envs · slo                      │
         │ CI: helm lint/template · kubeconform ·      │
         │     tofu validate · ansible-lint · promtool │
         └─────────────────────────────────────────────┘
         ┌─────────────────────────────────────────────┐
futás ──►│ make smoke  ·  make chaos  ·  make load-test│
         └─────────────────────────────────────────────┘
```

Az öt statikus ellenőrzőt azért kellett **nekem megírni**, mert olyan hibákat fognak meg, amiket sem a linter, sem a teszt nem lát:

| Ellenőrzés | Milyen hibát fog meg |
|---|---|
| `templates` | elírt Jinja makrónév, csak futás közben derülne ki |
| `helm` | nem létező értékút — a `helm template` **üres stringet** renderel, nem hibázik |
| `tofu` | nem értelmezhető HCL, mielőtt a `tofu` egyáltalán telepítve lenne |
| `envs` | ha a prod `automated` szinkronra vált |
| `slo` | ha a három helyen tartott SLO-szám elcsúszik, vagy a műszerfal nem létező metrikára hivatkozik |

teszt: mindegyikbe beírtam egy szándékos hibát (`replicaCont`, elírt metrikanév), és ellenőriztem, hogy **elhasal**.

---

## Hol tévedett az AI

Tizenhat eset, ahol az első javaslat hibás volt. Ezek a lényegiek, az elírásokat nem sorolom.

### 1. A `SAVEPOINT` nem oldja meg az ütközést {#savepoint}

**A javaslat:** a duplikált kulcs kezelésére `IntegrityError` elkapása, a tranzakciót `SAVEPOINT` védi.

**A tünet:** `MissingGreenlet` kivétel minden ütközési úton.

**Mit találtam:** a SQLAlchemy 2.x-ben az **elhasalt `flush()` az egész sessiont megmérgezi**, függetlenül a savepointtól. A `rollback()` pedig lejáratja a már betöltött ORM-objektumokat, innen a `MissingGreenlet`, amikor a sablon hozzáfér egy attribútumhoz.

Ezt **empirikusan** mutattam ki: egy minimális szkripttel, amiben csak a savepoint és a flush van. Az AI három különböző javítást javasolt előtte, mindhárom hihető volt, egyik sem működött.

**A javítás:** duplikáció-ellenőrzés `SELECT`-tel **a beszúrás előtt**. Az `IntegrityError` ág megmaradt végső mentsvárként, teljes `rollback()`-kel.

### 2. A magyar szótövező nem szimmetrikus

**A javaslat:** `to_tsvector('hungarian', ...)` + `websearch_to_tsquery('hungarian', ...)`.

**A tünet:** a "halozat" keresés nem találta meg a "halozatok" szót.

**Mit találtam** (`psql`-ben, közvetlenül):

```
to_tsvector('hungarian','halozatok')      -> 'halozat'
websearch_to_tsquery('hungarian','halozat') -> 'haloz'
```

A tövező a dokumentumra és a keresésre **különbözőt** ad. Nincs találat. Ez a hiba csak valódi Postgresen, valódi magyar szavakkal jön elő.

**A javítás:** a `0003` migráció `unaccent` kiterjesztéssel és saját
`hu_unaccent` keresési konfigurációval, prefix-tsquery-vel. Mindkét irányt `psql`-ben ellenőriztem.

### 3. Az UUIDv7 nem volt monoton

**A javaslat:** időbélyeg + véletlen bitek.

**A tünet:** a teszt elbukott, ugyanazon a millisecundumon belül generált azonosítók **nem növekvő sorrendben** jöttek.

**A javítás:** RFC 9562 szerinti 12 bites intra-millisecundum számláló, zárral. Ellenőrzés: 5000 egymás utáni azonosító sorrendben, 8000 párhuzamos azonosító egyedi.

### 4. A migráció visszavonása ott hagyta az enum típusokat

**A tünet:** `upgrade → downgrade → upgrade` elhasalt: *"type already exists"*.
A séma **nem volt újraépíthető.**

**Mit találtam:** az Alembic autogenerate a `downgrade()`-ből **kihagyja** a `DROP TYPE`-ot a Postgres natív enumoknál. Tíz enum maradt a sémában.

**A javítás:** explicit `DROP TYPE IF EXISTS` mind a tízre. A CI `migrations` lépése most **lefuttatja a teljes kört**, és megszámolja a maradék típusokat.

### 5. A HTMX nem cserél tartalmat 4xx-re

**A tünet:** az űrlaphibák láthatatlanok voltak. A kiszolgáló `409`-et adott a hibatöredékkel, a böngészőben nem történt semmi.

**Mit találtam:** a HTMX alapértelmezésben **csak 2xx-re** swappel.

**A javítás:** `htmx.config.responseHandling` egy külön statikus fájlban (`app/web/static/app.js`), nem beágyazott szkript, mert az CSP-vel ütközik.

### 6. A sablonok a JSON API-ra mutattak

**A tünet:** a HTMX-űrlapok JSON-t kaptak vissza, és beillesztették az oldalba.

**Mit találtam:** az AI a mutáló űrlapokat a `/api/v1/*` végpontokra kötötte.
Az API JSON-t ad; a HTMX HTML-töredéket vár.

**A javítás:** külön web-útvonalak a töredékekhez. A tanulság a
**TEMPLATE-CONTRACT**: minden sablon megmondja, melyik végpont szolgálja ki.

### 7. Az ICS-feed útvonala nem volt beregisztrálva

**A tünet:** a naptár-végpont `404`-et adott, miközben a kód létezett és a tesztek nem fedték.

**Mit találtam:** a `feed_router` megíródott, de a `create_app()`-ban nem volt
`include_router`. Olyan hiba, amit **csak végpontról végpontra menő teszt** fog meg.

**A javítás:** regisztráció + szerződésteszt rá.

### 8. A `DomainError` nem `ValueError`

**A tünet:** a tantárgy-létrehozás ütközése 500-at adott, nem 409-et.

**Mit találtam:** `except ValueError` volt a kódban, a saját `DomainError` viszont nem abból származik.

### 9. A Pydantic `model_validate(update=...)` nem létezik

A javasolt hívás egyszerűen nem a könyvtár API-ja. `mypy` fogta meg.

### 10. A repó-kártya százalékként mutatta a bájtokat

**A tünet:** "Python 18234%".

**Mit találtam:** a GitHub API a nyelvekhez **bájtszámot** ad, nem arányt. Az AI százalékként renderelte.

### 11. A kézi szinkron nem kerülte meg a várakoztatást

**A tünet:** a "Szinkronizálás" gomb nem tett semmit, ha a `next_sync_after` még a jövőben volt, pont akkor, amikor a felhasználó használni akarja.

**A javítás:** `manual=True` paraméter végig az enqueue-láncon.

### 12. A MinIO image nem létezik

**A tünet** (az **én** gépemen, a `make up`-nál):

```
pull access denied for minio/minio, repository does not exist
```

**Mit találtam** (webes keresés, nem feltételezés): a MinIO community edition 2026 áprilisában archiválásra került, a publikus image-eket visszavonták. Nem elírás volt.

Ez jó próbája volt annak, hogy **az absztrakció működik-e**.
A csere SeaweedFS-re: `docker-compose.yml`, Helm, értékfájlok változtak, az `app/` és a `tests/` **semmi** (176 egységteszt változatlanul zöld). Részletek: [ADR-0003](adr/0003-objektumtar.md).

A tanulság beépült: `make pin-images` digestre rögzíti a harmadik féltől
származó image-eket.

### 13. A konténer-entrypoint nem azt teszi, amit egy entrypointról feltételez az ember

**A tünet** (az **én** gépemen, a MinIO-csere után):

```
✘ Container unitrack-objectstore-1  Error
dependency failed to start: container unitrack-objectstore-1 is unhealthy
```
A kép letöltődött, a build lefutott, a konténer mégis egy másodperc alatt meghalt.

**Mit találtam** (a kép entrypoint-szkriptjének elolvasásával, nem
feltételezéssel): a SeaweedFS entrypointja egy `case "$1"` kapcsoló, és az **alapértelmezett ága `exec /usr/bin/weed $@`**, nem `exec "$@"`. A `docker-compose.yml`-ben megadott `command: [sh, -c, "..."]` tehát `weed sh -c "..."`-ra fordult: a `sh` a `weed` alparancsaként érkezett, és shell soha nem indult el.

Ez a Compose és a Kubernetes különbségén is átbukott: a Kubernetes `command` **felülírja** az ENTRYPOINT-ot, a Compose `command` viszont csak a CMD-t,  így ugyanaz a konstrukció a Helm chartban működött volna, a compose-ban nem.

**Egy második hiba ugyanott:** `-ip=0.0.0.0`. A SeaweedFS-ben az `-ip` a
**meghirdetett** cím, a kötési cím az `-ip.bind`. A `0.0.0.0`-t meghirdetve a komponensek nem találják egymást.

**A javítás** — és egyben egyszerűsítés:

| Előtte | Most |
|---|---|
| shell-heredoc a compose-ban, ami konfigot ír | a kép saját `server` alparancsa |
| `-dir`, `-volume.max`, `-master.volumeSizeLimitMB` kézzel | az entrypoint állítja be |
| `-ip=0.0.0.0` | `-ip.bind=0.0.0.0` |
| a kulcsok környezeti változóból, futásidőben | **fájlként csatolva** (helyben a `make bootstrap` állítja elő, a klaszterben a Secret egy kulcsa) |

**A tanulság, ami a leginkább általánosítható ebből a projektből:** kétszer buktam el ugyanazon a konténerképen, és mindkét alkalommal azért, mert **feltételeztem valamit a felső adatfolyamról, ahelyett hogy elolvastam volna.** Először a címke létezését, másodszor az entrypoint viselkedését. Mindkét ellenőrzés öt percbe telt, és mindkettő azonnal a valódi okhoz vezetett.

### 14. A `uv sync` nem oda telepít, ahova a `VIRTUAL_ENV` mutat

**A tünet** (a `make up` a már javított objektumtár mellett):

```
exec: "alembic": executable file not found in $PATH
```

A Postgres, a Redis és az objektumtár egészséges volt, a kép felépült, a `migrate` konténer mégsem indult el.

**A Dockerfile ezt tette:**

```dockerfile
RUN uv venv /opt/venv && \
    VIRTUAL_ENV=/opt/venv uv sync --frozen --no-dev --no-install-project
```

**Mit találtam** (a parancs lefuttatásával, nem feltételezéssel): a `uv sync` a **projekt** környezetébe telepít, alapértelmezésben `./.venv`  és a `VIRTUAL_ENV` változót **figyelmen kívül hagyja**. A csomagok tehát `/app/.venv`-be kerültek, a `/opt/venv` pedig üres vázként maradt:

```
/opt/venv/bin/   -> csak python, activate, pydoc
/app/.venv/bin/  -> alembic, arq, uvicorn, ...
```

A `COPY --from=builder /opt/venv /opt/venv` ezt az üres vázat vitte a végső képbe. Vagyis **nem csak a migráció volt törött: az `api` és a `worker` is ugyanígy elhasalt volna**, a `migrate` csak előbb ért oda, mert a többi tőle függ.

**A javítás:** `UV_PROJECT_ENVIRONMENT=/opt/venv`, ez a célra való változó. Ellenőrizve: az `alembic`, `uvicorn` és `arq` a helyére kerül, a shebangek `/opt/venv/bin/python`-ra mutatnak, és nem keletkezik melléktermék `.venv`.

**Ami ennél fontosabb, miért mehetett ez át:** a build **sikeresen lefutott**
egy használhatatlan képpel. Semmi nem ellenőrizte, hogy a kép parancsai egyáltalán elindíthatók-e.

Két védőkorlát került be:

| Hol | Mit csinál |
|---|---|
| `Dockerfile` | a builder fázis végén lefuttatja az `alembic --version`, `uvicorn --version`, `arq --help` parancsokat, **a build bukik el, nem a konténer** |
| `.github/workflows/ci.yml` | a kép belépési pontjai `--entrypoint`-tal, majd a **teljes compose-verem elindítása** `--wait`-tel és egy `/readyz` hívással |


### 15. A smoketest, ami nem lépett be és a fiók, ami sosem jött létre

**A tünet:** Nem volt sehol a password
**Mit találtam:** a `bootstrap-user` parancs létezett, de **semmi nem hívta**, sem a `make up`, sem a dokumentáció. A belépési fiók az adatbázisban él, a `.env` csak a hash-t tárolja. Fiók nélkül **az alkalmazásba nem lehetett belépni.**

Két további hiba ugyanebben a láncban:

1. A `make bootstrap` a `.env`-et a `.venv` **előtt** hozta létre — tiszta
   gépen tehát a jelszó-hash sosem állhatott elő, mert nem volt mivel kiszámolni. Pontosan ez történt az első futásnál.
2. Hash hiányában a `.env`-be a `CHANGE_ME_argon2_hash` **helyőrző** került,
   amivel a belépés érvénytelen-hash hibába fut, nem tiszta elutasításba.

**Miért nem vette észre semmi:** a `make smoke` 70 soros volt, és **egyetlen bejelentkezést sem végzett**, csak hitelesítés nélküli végpontokat nézett. Közben a `docs/user-flows.md` azt állította, hogy mind a három felhasználói folyamatot végigjárja.

**A javítás:**

| Mit | Hogyan |
|---|---|
| `make bootstrap` | a `.venv` most a `.env` **előtt** készül el, így a hash első futásra megvan |
| `make up` | a readiness után létrehozza a fiókot a hashből  |
| `make user PASSWORD=...` | új cél a jelszó beállítására vagy cseréjére |
| hiányzó hash | **üres** érték kerül a `.env`-be, nem helyőrző |
| `make smoke` | **újraírva**: bejelentkezik, és végigjárja az 1–2. folyamatot a futó rendszeren |
| `docs/user-flows.md` | az állítás most igaz: a smoke az 1–2. folyamatot fedi, a 3-at a `make chaos` |

Az új smoketest **21 ellenőrzést** végez élő rendszeren: bejelentkezés süti + CSRF-fel, szemeszter (303 + `Location`), tantárgy (HTMX 201 + out-of-band kreditösszeg), ugyanaz a kód újra (409, HTML-töredékkel), jegyzetfeltöltés, a worker feldolgozása `ready`-ig, és annak ellenőrzése, hogy a pollozás **önmagát leállítja**.

**A tanulság:** a dokumentáció állítása és a kód viselkedése külön romlik.
A `user-flows.md` mondata nem volt hazugság, amikor leírtam, csak soha nem ellenőrizte senki. Egy teszt, ami nem azt méri, amit a dokumentum állít róla, két hibát takar: a sajátját és a dokumentumét.

### 16. A teszt-adatbázis, amit csak az én gépemen hoztam létre

**A tünet:** `make test` → mind a 131 integrációs teszt ugyanazzal hasal el:

```
Failed: az alembic downgrade base elbukott:
... password authentication failed for user "unitrack"
```

**Mit találtam:** a `tests/conftest.py` beégetett alapértelmezése

```python
DEFAULT_DB = "postgresql+asyncpg://unitrack:unitrack@127.0.0.1:5432/unitrack_test"
```

Ez **nálam** működött, mert a fejlesztés során kézzel létrehoztam egy `unitrack_test` adatbázist `unitrack` jelszóval. Bárki máson a compose Postgresének a `.env`-ből generált jelszava van, és `unitrack_test` nem is létezik.

**A súlyosabb része:** a CI `code` jobja a `UNITRACK_DATABASE_URL` változót állította be, a conftest viszont a `UNITRACK_TEST_DATABASE_URL`-t olvassa, és abból **felülírja** az előbbit. Vagyis a CI is a beégetett alapértelmezésre
esett volna vissza: **az első pusholásnál ugyanígy elhasalt volna.** Ez csak azért nem derült ki, mert a CI addig egyszer sem futott.

**A javítás:**

| Mit | Hogyan |
|---|---|
| `scripts/test-db.sh` | létrehozza a `<adatbázis>_test` adatbázist a futó Postgresben, és kiírja a helyes URL-t |
| `make test-integration`, `make cov` | ebből veszik a `UNITRACK_TEST_DATABASE_URL`-t |
| CI | mostantól a `UNITRACK_TEST_*` változókat állítja, a szolgáltatás tényleges jelszavával |

Ellenőrizve: a tesztek egy szándékosan más nevű adatbázis ellen futtatva (`masik_teszt_db`) ott hozták létre a 11 táblát, tehát a változót valóban figyelembe veszik.

**A tanulság:** *„nálam működik"* itt szó szerint azt jelentette, hogy **az én gépem állapota** volt a teszt egyik, sehol nem dokumentált függősége. A 307 zöld teszt semmit nem mondott erről, mert az hogy zöld még nem tartalmazza azt az információt, hogy mitől zöld.

---

## Mit tanultam ebből

**Ahol az AI erős volt:** sok, egymásra épülő fájl következetes megírása (Helm-sablonok, CI-munkafolyamat, tesztvázak), és a "mi hiányzik még a követelményekhez" típusú számvetés.

**Ahol rendszeresen tévedett:** ott, ahol egy eszköz **tényleges viselkedése** számít, nem a dokumentált felülete. A hat legdrágább hiba (1, 2, 3, 4, 13, 14) mind ilyen volt: SQLAlchemy session, Postgres szótövező, UUID-monotonitás, Alembic autogenerate, konténer-entrypoint, `uv sync` célkönyvtára. Mindegyik
hihetően hangzó, határozottan megfogalmazott, és **hibás** válasz volt.

Van köztük egy közös minta, ami a legtanulságosabb: **az utolsó öt hiba (12–16) egyike sem a kódban volt**, hanem a build, az indítás és az üzembe helyezés határán és egyiket sem fogta meg a 308 teszt. A tesztek az alkalmazást ellenőrzik; azt, hogy az alkalmazás *elindítható és használatba vehető-e abban a formában, ahogy szállítjuk*, külön kell ellenőrizni. Ezért lett a `make smoke` olyan vizsgálat, ami tényleg belép, és ezért indít a CI egy teljes compose-vermet.

**A következtetés:** az AI felgyorsítja a munkát, de a bizonyítási terhet nem veszi át. Ezért van 308 teszt, öt statikus ellenőrző és három futtatható forgatókönyv.
