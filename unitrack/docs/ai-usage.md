# AI-támogatott munkafolyamat és annak ellenőrzése

A projekt AI-asszisztenssel (Claude) készült. Ez a dokumentum nem azt mondja
el, hogy ez hasznos volt, hanem azt, hogy **hogyan ellenőriztem**, és **hol
tévedett.**

## A munkamódszer

| Szakasz | Mit tett az AI | Mit tettem én |
|---|---|---|
| tervezés | adatmodell, állapotgépek, útvonalak javaslata | a téma és a hatókör kijelölése, a javaslat szűkítése |
| kód | implementáció | minden javaslat tesztet vagy futtatást kapott |
| infrastruktúra | Helm, OpenTofu, CI-munkafolyamatok | a hiányzó eszközök miatt saját statikus ellenőrzők |
| dokumentáció | első változat | szerkesztés, rövidítés, a döntések indoklása |

**A szabály, amit végig tartottam:** az AI állítása addig hipotézis, amíg
nincs futtatható bizonyíték. Nem azért, mert az AI gyanús, hanem mert a
hibái **meggyőzően hangzanak**. A tizenkilenc eset lentebb mind ilyen volt.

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

Az öt statikus ellenőrzőt azért kellett **magam megírni**, mert olyan hibákat
fognak meg, amiket sem a linter, sem a teszt nem lát:

| Ellenőrzés | Milyen hibát fog meg |
|---|---|
| `templates` | elírt Jinja makrónév — csak futás közben derülne ki |
| `helm` | nem létező értékút — a `helm template` **üres stringet** renderel, nem hibázik |
| `tofu` | nem értelmezhető HCL, mielőtt a `tofu` egyáltalán telepítve lenne |
| `envs` | ha a prod `automated` szinkronra vált |
| `slo` | ha a három helyen tartott SLO-szám elcsúszik, vagy a műszerfal nem létező metrikára hivatkozik |

Önteszt: mindegyikbe beírtam egy szándékos hibát (`replicaCont`, elírt
metrikanév), és ellenőriztem, hogy **elhasal**. Egy ellenőrző, ami sosem
bukott el, nem ellenőrző.

---

## Hol tévedett az AI

Tizenkilenc eset, ahol az első javaslat hibás volt. Ezek a lényegiek — az
elírásokat nem sorolom.

### 1. A `SAVEPOINT` nem oldja meg az ütközést {#savepoint}

**A javaslat:** a duplikált kulcs kezelésére `IntegrityError` elkapása, a
tranzakciót `SAVEPOINT` védi.

**A tünet:** `MissingGreenlet` kivétel minden ütközési úton.

**Mit találtam:** a SQLAlchemy 2.x-ben az **elhasalt `flush()` az egész
sessiont megmérgezi**, függetlenül a savepointtól. A `rollback()` pedig
lejáratja a már betöltött ORM-objektumokat — innen a `MissingGreenlet`, amikor
a sablon hozzáér egy attribútumhoz.

Ezt **empirikusan** mutattam ki: egy minimális szkripttel, amiben csak a
savepoint és a flush van. Az AI három különböző javítást javasolt előtte,
mindhárom hihető volt, egyik sem működött.

**A javítás:** duplikáció-ellenőrzés `SELECT`-tel **a beszúrás előtt**. Az
`IntegrityError` ág megmaradt végső mentsvárként, teljes `rollback()`-kel.

### 2. A magyar szótövező nem szimmetrikus

**A javaslat:** `to_tsvector('hungarian', ...)` + `websearch_to_tsquery('hungarian', ...)`.

**A tünet:** a "halozat" keresés nem találta meg a "halozatok" szót.

**Mit találtam** (`psql`-ben, közvetlenül):

```
to_tsvector('hungarian','halozatok')      -> 'halozat'
websearch_to_tsquery('hungarian','halozat') -> 'haloz'
```

A tövező a dokumentumra és a keresésre **különbözőt** ad. Nincs találat. Ez a
hiba csak valódi Postgresen, valódi magyar szavakkal jön elő.

**A javítás:** a `0003` migráció `unaccent` kiterjesztéssel és saját
`hu_unaccent` keresési konfigurációval, prefix-tsquery-vel. Mindkét irányt
`psql`-ben ellenőriztem.

### 3. Az UUIDv7 nem volt monoton

**A javaslat:** időbélyeg + véletlen bitek.

**A tünet:** a teszt elbukott — ugyanazon a millisecundumon belül generált
azonosítók **nem növekvő sorrendben** jöttek.

**A javítás:** RFC 9562 szerinti 12 bites intra-millisecundum számláló, zárral.
Ellenőrzés: 5000 egymás utáni azonosító sorrendben, 8000 párhuzamos azonosító
egyedi.

### 4. A migráció visszavonása ott hagyta az enum típusokat

**A tünet:** `upgrade → downgrade → upgrade` elhasalt: *"type already exists"*.
A séma **nem volt újraépíthető.**

**Mit találtam:** az Alembic autogenerate a `downgrade()`-ből **kihagyja** a
`DROP TYPE`-ot a Postgres natív enumoknál. Tíz enum maradt a sémában.

**A javítás:** explicit `DROP TYPE IF EXISTS` mind a tízre. A CI `migrations`
lépése most **lefuttatja a teljes kört**, és megszámolja a maradék típusokat.

### 5. A HTMX nem cserél tartalmat 4xx-re

**A tünet:** az űrlaphibák láthatatlanok voltak. A kiszolgáló `409`-et adott a
hibatöredékkel, a böngészőben nem történt semmi.

**Mit találtam:** a HTMX alapértelmezésben **csak 2xx-re** swappel.

**A javítás:** `htmx.config.responseHandling` egy külön statikus fájlban
(`app/web/static/app.js`) — nem beágyazott szkript, mert az CSP-vel ütközik.

### 6. A sablonok a JSON API-ra mutattak

**A tünet:** a HTMX-űrlapok JSON-t kaptak vissza, és beillesztették az oldalba.

**Mit találtam:** az AI a mutáló űrlapokat a `/api/v1/*` végpontokra kötötte.
Az API JSON-t ad; a HTMX HTML-töredéket vár.

**A javítás:** külön web-útvonalak a töredékekhez. A tanulság a
**TEMPLATE-CONTRACT**: minden sablon megmondja, melyik végpont szolgálja ki.

### 7. Az ICS-feed útvonala nem volt beregisztrálva

**A tünet:** a naptár-végpont `404`-et adott, miközben a kód létezett és a
tesztek... nem fedték.

**Mit találtam:** a `feed_router` megíródott, de a `create_app()`-ban nem volt
`include_router`. Olyan hiba, amit **csak végpontról végpontra menő teszt** fog
meg.

**A javítás:** regisztráció + szerződésteszt rá.

### 8. A `DomainError` nem `ValueError`

**A tünet:** a tantárgy-létrehozás ütközése 500-at adott, nem 409-et.

**Mit találtam:** `except ValueError` volt a kódban, a saját `DomainError`
viszont nem abból származik.

### 9. A Pydantic `model_validate(update=...)` nem létezik

A javasolt hívás egyszerűen nem a könyvtár API-ja. `mypy` fogta meg.

### 10. A repó-kártya százalékként mutatta a bájtokat

**A tünet:** "Python 18234%".

**Mit találtam:** a GitHub API a nyelvekhez **bájtszámot** ad, nem arányt. Az
AI százalékként renderelte.

### 11. A kézi szinkron nem kerülte meg a várakoztatást

**A tünet:** a "Szinkronizálás" gomb nem tett semmit, ha a `next_sync_after`
még a jövőben volt — pont akkor, amikor a felhasználó használni akarja.

**A javítás:** `manual=True` paraméter végig az enqueue-láncon.

### 12. A MinIO image nem létezik

**A tünet** (az **én** gépemen, a `make up`-nál):

```
pull access denied for minio/minio, repository does not exist
```

**Mit találtam** (webes keresés, nem feltételezés): a MinIO community edition
2026 áprilisában archiválásra került, a publikus image-eket visszavonták. Nem
elírás volt.

Ez nem az AI hibája — hanem annak a próbája, hogy **az absztrakció működik-e**.
A csere SeaweedFS-re: `docker-compose.yml`, Helm, értékfájlok változtak, az
`app/` és a `tests/` **semmi** (176 egységteszt változatlanul zöld). Részletek:
[ADR-0003](adr/0003-objektumtar.md).

A tanulság beépült: `make pin-images` digestre rögzíti a harmadik féltől
származó image-eket.

### 13. A konténer-entrypoint nem azt teszi, amit egy entrypointról feltételez az ember

**A tünet** (az **én** gépemen, a MinIO-csere után):

```
✘ Container unitrack-objectstore-1  Error
dependency failed to start: container unitrack-objectstore-1 is unhealthy
```

A kép letöltődött, a build lefutott — a konténer mégis egy másodperc alatt
meghalt.

**Mit találtam** (a kép entrypoint-szkriptjének elolvasásával, nem
feltételezéssel): a SeaweedFS entrypointja egy `case "$1"` kapcsoló, és az
**alapértelmezett ága `exec /usr/bin/weed $@`** — nem `exec "$@"`. A
`docker-compose.yml`-ben megadott `command: [sh, -c, "..."]` tehát
`weed sh -c "..."`-ra fordult: a `sh` a `weed` alparancsaként érkezett, és
shell soha nem indult el.

Ez a Compose és a Kubernetes különbségén is átbukott: a Kubernetes `command`
**felülírja** az ENTRYPOINT-ot, a Compose `command` viszont csak a CMD-t — így
ugyanaz a konstrukció a Helm chartban működött volna, a compose-ban nem.

**Egy második hiba ugyanott:** `-ip=0.0.0.0`. A SeaweedFS-ben az `-ip` a
**meghirdetett** cím, a kötési cím az `-ip.bind`. A `0.0.0.0`-t meghirdetve a
komponensek nem találják egymást.

**A javítás** — és egyben egyszerűsítés:

| Előtte | Most |
|---|---|
| shell-heredoc a compose-ban, ami konfigot ír | a kép saját `server` alparancsa |
| `-dir`, `-volume.max`, `-master.volumeSizeLimitMB` kézzel | az entrypoint állítja be |
| `-ip=0.0.0.0` | `-ip.bind=0.0.0.0` |
| a kulcsok környezeti változóból, futásidőben | **fájlként csatolva** (helyben a `make bootstrap` állítja elő, a klaszterben a Secret egy kulcsa) |

**A tanulság, ami a leginkább általánosítható ebből a projektből:** kétszer
buktam el ugyanazon a konténerképen, és mindkét alkalommal azért, mert
**feltételeztem valamit a felső adatfolyamról, ahelyett hogy elolvastam volna.**
Először a címke létezését, másodszor az entrypoint viselkedését. Mindkét
ellenőrzés öt percbe telt, és mindkettő azonnal a valódi okhoz vezetett.

### 14. A `uv sync` nem oda telepít, ahova a `VIRTUAL_ENV` mutat

**A tünet** (a `make up` a már javított objektumtár mellett):

```
exec: "alembic": executable file not found in $PATH
```

A Postgres, a Redis és az objektumtár egészséges volt, a kép felépült — a
`migrate` konténer mégsem indult el.

**A Dockerfile ezt tette:**

```dockerfile
RUN uv venv /opt/venv && \
    VIRTUAL_ENV=/opt/venv uv sync --frozen --no-dev --no-install-project
```

**Mit találtam** (a parancs lefuttatásával, nem feltételezéssel): a `uv sync`
a **projekt** környezetébe telepít — alapértelmezésben `./.venv` —, és a
`VIRTUAL_ENV` változót **figyelmen kívül hagyja**. A csomagok tehát
`/app/.venv`-be kerültek, a `/opt/venv` pedig üres vázként maradt:

```
/opt/venv/bin/   -> csak python, activate, pydoc
/app/.venv/bin/  -> alembic, arq, uvicorn, ...
```

A `COPY --from=builder /opt/venv /opt/venv` ezt az üres vázat vitte a végső
képbe. Vagyis **nem csak a migráció volt törött: az `api` és a `worker` is
ugyanígy elhasalt volna** — a `migrate` csak előbb ért oda, mert a többi tőle
függ.

**A javítás:** `UV_PROJECT_ENVIRONMENT=/opt/venv` — ez a célra való változó.
Ellenőrizve: az `alembic`, `uvicorn` és `arq` a helyére kerül, a shebangek
`/opt/venv/bin/python`-ra mutatnak, és nem keletkezik melléktermék `.venv`.

**Ami ennél fontosabb — miért mehetett ez át:** a build **sikeresen lefutott**
egy használhatatlan képpel. Semmi nem ellenőrizte, hogy a kép parancsai
egyáltalán elindíthatók-e.

Két védőkorlát került be:

| Hol | Mit csinál |
|---|---|
| `Dockerfile` | a builder fázis végén lefuttatja az `alembic --version`, `uvicorn --version`, `arq --help` parancsokat — **a build bukik el, nem a konténer** |
| `.github/workflows/ci.yml` | a kép belépési pontjai `--entrypoint`-tal, majd a **teljes compose-verem elindítása** `--wait`-tel és egy `/readyz` hívással |

A második a postmortem nyitott pontja volt. Mostantól mindhárom eddigi
indulási hibát (nem létező címke, meghaló konténer, hiányzó parancs) elkapja a
CI.

### 15. A füstteszt, ami nem lépett be — és a fiók, ami sosem jött létre

**A tünet:** „Hol találom a usert és a passwordot?" Nem volt rá válasz.

**Mit találtam:** a `bootstrap-user` parancs létezett, de **semmi nem hívta** —
sem a `make up`, sem a dokumentáció. A belépési fiók az adatbázisban él, a
`.env` csak a hash-t tárolja. Fiók nélkül **az alkalmazásba nem lehetett
belépni.**

Két további hiba ugyanebben a láncban:

1. A `make bootstrap` a `.env`-et a `.venv` **előtt** hozta létre — tiszta
   gépen tehát a jelszó-hash sosem állhatott elő, mert nem volt mivel
   kiszámolni. Pontosan ez történt az első futásnál.
2. Hash hiányában a `.env`-be a `CHANGE_ME_argon2_hash` **helyőrző** került,
   amivel a belépés érvénytelen-hash hibába fut, nem tiszta elutasításba.

**Miért nem vette észre semmi:** a `make smoke` 70 soros volt, és **egyetlen
bejelentkezést sem végzett** — csak hitelesítés nélküli végpontokat nézett.
Közben a `docs/user-flows.md` azt állította, hogy mind a három felhasználói
folyamatot végigjárja. Egy füstteszt, ami nem lép be, nem tudja észrevenni,
hogy belépni nem lehet.

**A javítás:**

| Mit | Hogyan |
|---|---|
| `make bootstrap` | a `.venv` most a `.env` **előtt** készül el, így a hash első futásra megvan |
| `make up` | a readiness után létrehozza a fiókot a hashből — idempotens, létezőt frissít |
| `make user PASSWORD=...` | új cél a jelszó beállítására vagy cseréjére |
| hiányzó hash | **üres** érték kerül a `.env`-be, nem helyőrző |
| `make smoke` | **újraírva**: bejelentkezik, és végigjárja az 1–2. folyamatot a futó rendszeren |
| `docs/user-flows.md` | az állítás most igaz: a smoke az 1–2. folyamatot fedi, a 3-at a `make chaos` |

Az új füstteszt **21 ellenőrzést** végez élő rendszeren: bejelentkezés süti +
CSRF-fel, szemeszter (303 + `Location`), tantárgy (HTMX 201 + out-of-band
kreditösszeg), ugyanaz a kód újra (409, HTML-töredékkel), jegyzetfeltöltés,
a worker feldolgozása `ready`-ig, és annak ellenőrzése, hogy a pollozás
**önmagát leállítja**.

**A tanulság:** a dokumentáció állítása és a kód viselkedése külön romlik.
A `user-flows.md` mondata nem volt hazugság, amikor leírtam — csak soha nem
ellenőrizte senki. Egy teszt, ami nem azt méri, amit a dokumentum állít róla,
két hibát takar: a sajátját és a dokumentumét.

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

Ez **nálam** működött, mert a fejlesztés során kézzel létrehoztam egy
`unitrack_test` adatbázist `unitrack` jelszóval. Bárki máson a compose
Postgresének a `.env`-ből generált jelszava van, és `unitrack_test` nem is
létezik.

**A súlyosabb része:** a CI `code` jobja a `UNITRACK_DATABASE_URL` változót
állította be — a conftest viszont a `UNITRACK_TEST_DATABASE_URL`-t olvassa, és
abból **felülírja** az előbbit. Vagyis a CI is a beégetett alapértelmezésre
esett volna vissza: **az első pusholásnál ugyanígy elhasalt volna.** Ez csak
azért nem derült ki, mert a CI addig egyszer sem futott.

**A javítás:**

| Mit | Hogyan |
|---|---|
| `scripts/test-db.sh` | létrehozza a `<adatbázis>_test` adatbázist a futó Postgresben, és kiírja a helyes URL-t |
| `make test-integration`, `make cov` | ebből veszik a `UNITRACK_TEST_DATABASE_URL`-t |
| CI | mostantól a `UNITRACK_TEST_*` változókat állítja, a szolgáltatás tényleges jelszavával |

Ellenőrizve: a tesztek egy szándékosan más nevű adatbázis ellen futtatva
(`masik_teszt_db`) ott hozták létre a 11 táblát — tehát a változót valóban
figyelembe veszik.

**A tanulság:** *„nálam működik"* itt szó szerint azt jelentette, hogy **az én
gépem állapota** volt a teszt egyik, sehol nem dokumentált függősége. A 307
zöld teszt semmit nem mondott erről, mert a zöld szín nem tartalmazza azt az
információt, hogy mitől zöld.

### 17. Nem létező GitHub Action-verziók — harmadszor ugyanaz a hiba

**A tünet** (az első valódi CI-futáson):

```
Unable to resolve action `aquasecurity/trivy-action@0.33.1`, unable to find version `0.33.1`
Unable to resolve action `sigstore/cosign-installer@v4`, unable to find version `v4`
```

**Mit találtam** (a GitHub API-jából, nem feltételezésből):

| Amit írtam | Mi a baj | Mi a helyes |
|---|---|---|
| `trivy-action@0.33.1` | a `v0.33.1` **létezik** — csak a `v` előtag hiányzott; rövid `v0` címke nincs | `trivy-action@v0.36.0` |
| `cosign-installer@v4` | a sigstore **nem ad ki** mozgó major címkét, csak teljes verziókat | `cosign-installer@v4.1.4` |

Ellenőriztem a többit is: a `setup-uv@v7` és a `setup-helm@v4` **létező** mozgó
címke (bár mindkét projekt jóval előrébb jár), a többi action pedig feloldódott
az első futáson.

**Ami ebben a lényeg:** ez a **harmadik** eset ugyanabból a családból — a
MinIO-képcímke (12.), a konténer-entrypoint (13.), most a GitHub Actions
verziói. Mindháromszor **feltételeztem, hogy egy külső hivatkozás létezik és
úgy viselkedik, ahogy gondolom**, és mindháromszor egy ötperces ellenőrzés
azonnal megadta a választ.

A tanulság nem az, hogy „ellenőrizd a verziókat" — hanem hogy **ezt a
hibaosztályt egyetlen helyi ellenőrzés sem fogja meg.** A 308 teszt, a `mypy
--strict`, a `make check` és a `make smoke` mind zöld volt, miközben a CI első
futása azonnal elhasalt. A külső hivatkozások helyessége csak ott derül ki,
ahol tényleg feloldják őket — és ez pontosan az az érv, amiért érdemes a CI-t
minél előbb egyszer lefuttatni, nem a beadás előtti utolsó órában.

### 18. Két hiba, ami csak a CI-ban létezik

Az első sikeres action-feloldás után két további hiba jött elő — mindkettő
olyan, amit **helyben semmivel nem lehetett volna megtalálni**.

**a) Érvénytelen munkafolyamat-kifejezés**

```
(Line: 398, Col: 14): Unexpected symbol: '"'
Located at position 22 within expression: join(needs.*.result, " ")
```

A GitHub Actions kifejezéseiben a string-literal **csak egyszeres idézőjel**
lehet. A `" "` érvénytelen — és ettől az **egész munkafolyamat-fájl**
betölthetetlen, nem csak az a lépés. A YAML viszont tökéletesen érvényes volt,
ezért a helyi `yaml.safe_load` ellenőrzésem zöldet adott.

A javítás egyben jobb gyakorlat is: a kifejezés `env:`-be került, nem a
shell-parancsba — így nem interpolálódik idegen érték a parancsba.

**b) Nagybetűs képnév**

```
could not parse reference: ghcr.io/LewiTech/unitrack@sha256:41f4475c...
```

Az OCI-hivatkozás **csak kisbetűs** lehet, a GitHub-felhasználónév viszont
tartalmazhat nagybetűt. A `docker/metadata-action` ezt magától kisbetűsíti —
ezért a feltöltés sikerült —, a nyers `cosign`, `trivy` és `sbom-action`
hívásaim viszont a feldolgozatlan `github.repository` értéket kapták.

Ez azért alattomos, mert **a repó nevétől függ, hogy előjön-e**: egy csupa
kisbetűs felhasználónévvel sosem derült volna ki.

**A tanulság, ami a 17. esethez kapcsolódik:** ott azt írtam, hogy a külső
hivatkozások helyessége csak a CI-ban derül ki. Ez a két eset ezt kiterjeszti:
**a CI-nak saját kifejezésnyelve és saját névkorlátai vannak**, amiket egyik
helyi ellenőrzőm sem ismer. Azóta a `make check`-hez hasonló szűrőt futtattam
mindkét munkafolyamatra (dupla idézőjel keresése minden `${{ }}` kifejezésben)
— nulla további találattal.

### 19. A Docker Compose megette a jelszo-hasht

**A tünet:** a `make bootstrap` kiírt egy jelszót (`unitrack-1cb00877`), de
azzal nem lehetett belépni. Teljes újrakezdés (`down -v`, új `.env`) után sem.

**Mit találtam:** a `docker-compose.yml` így adta át a hasht:

```yaml
UNITRACK_OWNER_PASSWORD_HASH: ${UNITRACK_OWNER_PASSWORD_HASH:-}
```

Az argon2 hash viszont tele van `$` jelekkel, amiket a Compose
**változóhivatkozásként** értelmez:

```
eredeti:      $argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$Rdescud...
interpolálva: =19=65536,t=3,p=4+b+dWRWJTmaaJObG
```

A `$argon2id`, `$v`, `$m` és a só nem létező változók — a Compose üres
stringre cserélte őket. A `make up` fiókletrehozó lépése aztán **ezt a
szemetet írta az adatbázisba**, ezért a helyes jelszó sem egyezett vele soha.

**Miért nem derült ki korábban:** a 307 teszt a `.env`-et nem használja (a
conftest sajat kornyezeti valtozokat allit), a `make smoke` pedig **maga
allitja be a jelszot** `--password`-del — pont megkerulve a torott utat. A
hiba csak azon az egy uton jelentkezett, amit egyik automatizalt ellenorzes
sem jart be.

**A javítás:** a hash **kikerült** a compose környezetéből. A konténernek
nincs is rá szüksége — a bejelentkezés az `app_user` táblából olvassa
(`routes.py`: `verify_password(password, account.password_hash)`). Egyedül a
`bootstrap-user` parancsnak kell, és azt a `make up` most közvetlenül adja át:

```make
$(COMPOSE) exec -T -e UNITRACK_OWNER_PASSWORD_HASH="$$HASH" api ...
```

Az `exec -e` a shellből veszi az értéket, ahol nincs interpoláció.
Ellenőrizve: a `.env`-ből kinyert hash-sel a `verify_password` `True`-t ad.

**A tanulság:** a `make smoke` azért nem fogta meg, mert **kikerülte a
vizsgált utat** — a saját jelszavát állította be ahelyett, hogy azt használta
volna, amit a felhasználó kap. Egy füstteszt, ami kényelmesebb utat választ,
mint a valódi felhasználó, pont azt nem méri, amiért van.

### 20. A klaszter, amit a saját hálózati vezérlője ölt meg

**A tünet:** a `tofu apply` megállt a `metrics_server` lépésnél,
`apiserver not ready`, majd `EOF`. A `kubectl get nodes` ennyit mondott:
`Unable to connect to the server: EOF`.

**Az első hipotézisem hibás volt.** Azt mondtam, az `inotify` limitek
alacsonyak, és konkrét számot is állítottam: 128. Megkértem a felhasználót,
nézze meg — az értékek 1024 és 524288 voltak, azaz bőven elegendőek. A 128-as
szám **a saját sandboxom értéke volt**, amit a felhasználó gépére
vetítettem anélkül, hogy megkérdeztem volna. Ez egy teljes kört elvitt.

**Mit kellett volna először kérnem:** a konténer naplóját. Abban ott volt:

```
network_policy_controller.go:407] Failed to run iptables command to insert in FORWARD chain
Warning: Extension comment revision 0 not supported, missing kernel module?
panic: ...
```

és `docker ps -a`: `k3d-unitrack-server-0  Restarting (2)`.

A k3s beépített hálózati szabály-vezérlője (kube-router) `xt_comment`
kernelmodult igénylő iptables-szabályt próbált beszúrni. A modul hiányzott, a
vezérlő pedig nem hibát adott vissza, hanem **panickelt** — és magával vitte a
teljes k3s szervert. Nem az API volt lassú: a szerver újraindulási ciklusban
volt.

**A javítás:** `--disable-network-policy`. Ez azért ingyenes, mert az
egyszerűsítéskor a NetworkPolicy kikerült a Helm chartból — ellenőriztem
(`grep -rln NetworkPolicy deploy/` → nincs találat), szóval a vezérlő semmit
nem szolgált ki. A `variables.tf` kommentje rögzíti a két alternatívát is
(`modprobe xt_comment`, vagy valódi CNI).

**A tanulság:** `EOF` és `not ready` üzenetből **nem lehet okot olvasni** —
csak annyit jelentenek, hogy a másik fél nincs ott. Az okot a naplók tudják.
Én a tünetből hipotézist gyártottam, a hipotézishez pedig egy számot a saját
környezetemből. A gyors kérdés ("mit ír a `docker logs`?") olcsóbb lett volna,
mint a magabiztos válasz.

---

### 21. A formázó script, ami shell-scriptet rontott el

**A tünet:** a 20. eset javítása után a saját példányomban ez a sor állt:

```
KUBECONFIG = '${local.kubeconfig}' kubectl wait --for=condition=Ready nodes ...
```

Ez **nem futtatható**: a shell a `KUBECONFIG` nevű parancsot keresné.
Helyesen `KUBECONFIG='...'`, szóköz nélkül.

**Mit találtam:** a `scripts/hcl_align.py` csinálta — az a script, amit én
írtam azért, hogy a `tofu fmt -check` ne bukjon el a CI-ban (lásd 12. eset).
Nem ismerte a heredocot, így a

```hcl
command = <<-SCRIPT
  KUBECONFIG='/path' kubectl wait ...
SCRIPT
```

blokk **tartalmát** is HCL-értékadásnak nézte, és „igazította" a `=` jelet.
A valódi `tofu fmt` a heredoc tartalmához sosem nyúl: az nyers szöveg.

**Miért nem fogta meg semmi:** a `make check` a `hcl_align.py --check`-et
hívja, az pedig **önmagával** veti össze a fájlt. Egy formázó, ami a saját
kimenetét ellenőrzi, mindig egyetért magával. A `tofu fmt -check` megfogta
volna, de az csak ott fut, ahol a tofu telepítve van.

**A javítás:** a `hcl_align.py` mostantól követi a heredoc-állapotot, és a
tartalmát érintetlenül hagyja. Három állítással ellenőriztem: a heredoc
változatlan, a valódi igazítás továbbra is működik, és a művelet idempotens.

**A tanulság:** ez a hiba **egy korábbi javításból született**. A 12. esetben
a `tofu fmt` szabályát visszafejtettem és leprogramoztam — de csak azt a részét,
amivel akkor találkoztam. Egy eszköz viselkedésének részleges másolata olyan
helyeken téved, ahová a visszafejtés nem ért el. Egy formázó scriptnél pedig a
tévedés nem jelzés, hanem **csendes fájlrongálás**.

---

### 22. A `--timeout`, ami nem véd meg semmitől

**A tünet:** a 20. eset javítása után a klaszter létrejött
(`Cluster 'unitrack' created successfully!`), de a `tofu apply` rögtön utána
elhasalt:

```
couldn't get current server API group list: the server is currently unable to handle the request
Error from server (ServiceUnavailable)
```

**Amit elsőre hittem volna:** időtúllépés. Hiszen ott a `--timeout=180s`.

**Mi történt valójában:** az időbélyegek egymástól **ezredmásodpercekre**
voltak (`21:15:14.559`, `.565`, `.571`…). A parancs nem várt 180 másodpercet —
öt próbálkozás után azonnal kilépett. A `kubectl wait` ugyanis először
**API-felderítést** végez, hogy megtudja, mi az a `nodes`. A `--timeout` a
*feltételre* vonatkozik, nem a felderítésre: ha az nem megy, a parancs rögtön
elszáll.

A k3d pedig akkor is „created successfully"-t jelent, amikor az API-kiszolgáló
még nem szolgál ki kéréseket.

**A javítás:** a `kubectl wait` elé egy ciklus, ami a `/readyz` végpontot
kérdezi, amíg az nem válaszol.

**A tanulság:** egy `--timeout` kapcsoló jelenléte **nem jelenti**, hogy a
parancs minden szakasza türelmes. És a kimenet időbélyegei egyetlen
pillantással eldöntik, hogy tényleg vártunk-e — ezt érdemes megnézni, mielőtt
az ember „lassú indulás" magyarázattal beállít egy nagyobb timeoutot.

---

### 23. A második hiányzó modul, ami az első mögött várt

**A tünet:** a 20. eset javítása után a klaszter felállt, a node `Ready` lett —
majd néhány másodperccel később a szerver megint `Restarting (1)`, és minden
`kubectl` megint `EOF`.

**Mit találtam a naplóban:**

```
vxlan.go:141] VXLAN config: VNI=1 Port=0 GBP=false Learning=false
flannel exited: failed to register flannel network: operation not supported
```

A flannel — a k3s alapértelmezett hálózati rétege — VXLAN-eszközt hoz létre.
A kernelben nincs VXLAN-támogatás, a flannel kilép, és **magával viszi a k3s
szervert**. Pontosan ugyanaz a mintázat, mint a 20. esetben: egy alrendszer
nem hibát jelez, hanem leállítja a folyamatot, amibe be van ágyazva.

**Amit rosszul csináltam:** a 20. esetben megtaláltam, hogy hiányzik az
`xt_comment` kernelmodul, és **pontosan azt az egy modult** javítottam ki.
Nem tettem fel a kézenfekvő kérdést: *ha egy kernelmodul hiányzik, mi van a
többivel, amire a k3s támaszkodik?* A `vxlan` ott várt mögötte, és egy újabb
kört elvitt. Egy hibaosztály első példányát javítani olcsóbbnak tűnik, mint
az osztályt — de csak addig, amíg a második példány elő nem kerül.

**A javítás két rétegben:**

1. A `scripts/cluster-up.sh` előfeltétel-vizsgálata mostantól a **modult**
   nézi, mielőtt a klaszter egyáltalán létrejönne. Így a hiba nem
   `Unable to connect to the server: EOF` formájában jelentkezik — amiből
   semmi nem derül ki —, hanem a pontos modulnévvel és a javító paranccsal.
   A `/sys/module/<nev>` a helyes ellenőrzési pont: a beépített és a betöltött
   modul is ott jelenik meg, a `/proc/modules`-ban viszont a beépítettek nem.
2. Az Ansible `common` szerepe kiírja a `/etc/modules-load.d/unitrack-k3s.conf`
   fájlt (`vxlan`, `br_netfilter`, `overlay`), és be is tölti őket — így
   tiszta gépen a playbook elintézi, és újraindítás után is megmarad.

Van harmadik út is, amihez nem kell rendszergazda: a flannel VXLAN nélkül is
működik (`--flannel-backend=host-gw`), mert a k3d node-ok egy Docker-hálózaton
vannak. Ez a `k3s_args` változóba vehető fel; a `cluster-up.sh` ki is írja.

**A tanulság:** amikor egy hiba oka „hiányzik egy környezeti előfeltétel", a
javítás nem az a konkrét előfeltétel, hanem **az ellenőrzés, ami az egész
osztályt lefedi**. És ha egy tünet (`EOF`) semmit nem árul el az okról, akkor
a rendszer dolga, hogy a hibát korábban és beszédesebben jelezze — nem a
felhasználóé, hogy naplót olvasson.

---

### 24. A nagybetű, amit öt rendszer elfogadott és a hatodik elutasított

**A tünet:** a `unitrack-dev` telepítésekor a migracios Job podja
`InvalidImageName` allapotban allt meg. A kep-hivatkozas:

```
ghcr.io/LewiTech/unitrack@sha256:95d2d173...
```

A digest érvényes (64 hexa karakter). A baj a **nagybetű**: az OCI-szabvány
szerint a kép-hivatkozás névtere csak kisbetűs lehet.

**Ami ebben tanulságos:** a hibás név **öt lépésen ment át akadálytalanul**.
A Helm-sablon rendereli. A `helm template` elfogadja. A `kubectl apply`
elfogadja. Az Argo CD szinkronba hozza, `Synced` állapotot mutat. Csak a
kubelet utasítja el — a lánc legvégén, egy olyan üzenettel
(`InvalidImageName`), ami nem árulja el, *mi* a baj a névvel.

**Honnan jött:** a `COMMITS.md` előkészítő lépése egyetlen szó szerinti
cserét írt elő az `OWNER` helyőrzőre mind a 16 fájlban. A `github.com/`
URL-ek a nagybetűt elfogadják, a `ghcr.io/` nem — a lépés viszont nem tett
köztük különbséget. A hiba tehát nem a kódban volt, hanem **abban az
utasításban, amit a felhasználónak adtam**.

**A javítás két rétegben:**

1. A `COMMITS.md` mostantól két cserét ír elő: a kép-hivatkozásokat
   kisbetűsítve, minden mást szó szerint. A `$(echo "$USER" | tr 'A-Z' 'a-z')`
   ott van a parancsban, nem a magyarázatban.
2. A `scripts/check.py` kapott egy `images` ellenőrzést, ami három dolgot néz:
   nagybetűs kép-hivatkozást, **félig kicserélt** (vegyes) állapotot, és azt,
   hogy a sablon érintetlen-e. Mind a három állapotra leteszteltem, mert az
   ellenőrzésnek a sablon eredeti állapotán is zöldnek kell maradnia —
   különben egy friss klónon bukna el a `make check`, és pont azt a bizalmat
   rontaná el, amiért van.

**A tanulság:** egy érték, amit több rendszer ad tovább egymásnak, annál a
komponensnél bukik el, amelyiknek a legszigorúbb a szabálya — és addigra a
hiba már távol van a forrásától. Az ilyet nem a végpontban kell elkapni,
hanem ott, ahol az érték keletkezik. Az pedig ezúttal egy dokumentált kézi
lépés volt: **a futtatható ellenőrzés nélküli utasítás is kód**, csak nem
lehet tesztelni — amíg valaki ellenőrzést nem ír hozzá.

---

### 25. A szám, ami tudományos jelölésben érkezett meg

**A tünet:** a migrációs Job konténere elindult, és a pydantic
érvényesítésén bukott el:

```
max_upload_bytes
  Input should be a valid integer, unable to parse string as an integer
  [input_value='2.62144e+07', input_type=str]
```

A `values.yaml`-ban `maxUploadBytes: 26214400` áll. A konténerbe
`2.62144e+07` érkezett.

**Az ok:** a Helm a YAML-ből beolvasott számokat `float64`-ként kezeli, és a
sablonba `%v`-vel írja ki. A Go ilyenkor a legrövidebb ábrázolást választja,
ami nagy egészeknél **exponenciális alak**. A `| quote` ezt csak idézőjelbe
teszi, nem alakítja vissza:

```
{{ .Values.config.maxUploadBytes | quote }}   ->  "2.62144e+07"
{{ .Values.config.maxUploadBytes | int64 | quote }}  ->  "26214400"
```

**Ami ebben a legrosszabb:** a hiba **minden közbenső lépést túlélt**. A
`helm template` kirendereli. A `kubectl apply` elfogadja — a ConfigMap
szempontjából ez egy teljesen érvényes string. Az Argo CD `Synced` állapotot
mutat rá. A `make check` `helm` ellenőrzése is átengedi, mert az csak azt
nézi, hogy az *értékutak* léteznek-e, nem azt, hogy mi lesz a renderelt
értékből. A hiba csak ott derült ki, ahol a stringből számot kell csinálni:
az alkalmazás indulásakor, a pydantic validátorában.

Vagyis egy **típusvesztés** (int → float64 → string) négy rendszeren ment át
észrevétlenül, és az utolsó előtti lépésig minden zöld volt.

**A javítás:** `| int64` minden olyan sablonhelyre, ahol szám kerül a
kimenetbe — nem csak a hibásra. Hat helyen hiányzott
(`maxUploadBytes`, `githubSyncIntervalMinutes`, `sloLatencyTargetMs`,
`noteProcessingTargetSeconds`, `activeDeadlineSeconds`,
`terminationGracePeriodSeconds`), plusz négy YAML-számmező (`replicas`,
`backoffLimit`, `metricsPort`). A kis értékek véletlenül jól renderelődtek,
de ugyanabba a hibaosztályba tartoznak: a `600` a Go szabályai szerint
`6e+02`-ként is kiírható, és azt a Kubernetes már elutasítaná.

**A tanulság:** a 24. eset ugyanerről szólt — ott egy nagybetű, itt egy
számformátum —, és a mintázat azonos: **egy érték, ami több rendszeren megy
át, a legszigorúbb fogyasztójánál bukik el, messze a forrásától.** A
különbség annyi, hogy ezt nem egy dokumentált kézi lépés okozta, hanem egy
típuskonverzió, amit a sablonnyelv csendben elvégez. Ahol a sablon számot ír
ki, ott a típust ki kell kényszeríteni — nem azért, mert az adott érték
elromlott, hanem mert a következő elromolhat.

---

### 26. A patthelyzet: a migráció megvárta az adatbázist, ami rá várt

**A tünet:** a migrációs Job újra és újra elbukott:

```
socket.gaierror: [Errno -2] Name or service not known
```

És a namespace-ben **nem volt StatefulSet** — csak a migrációs podok:

```
$ kubectl -n unitrack-dev get pods,sts
NAME                           READY   STATUS   RESTARTS   AGE
pod/unitrack-migrate-1-cwt9n   0/1     Error    0          2m53s
```

**Az ok:** a Job ezzel az annotációval volt ellátva:

```yaml
helm.sh/hook: pre-install,pre-upgrade
```

A `pre-install` hook a chart **összes** erőforrása előtt fut — beleértve a
Postgres StatefulSetet. Friss telepítésnél tehát az adatbázis még nem
létezett, amikor a migráció kapcsolódni próbált. A hook sosem fejeződött be,
ezért a telepítés sosem jutott el odáig, hogy létrehozza a Postgrest.

Körkörös várakozás: a migráció az adatbázisra várt, az adatbázis pedig arra,
hogy a migráció befejeződjön.

**Ami ezt súlyossá teszi:** ez nem környezeti hiba és nem időzítés. A chart
**friss telepítése soha nem működhetett** — sem nálam, sem a javítónál. És
nem derült ki korábban, mert a fejlesztés a Docker Compose-os veremben folyt,
ahol a Postgres külön szolgáltatás, és a `make up` sorrendje helyes. A
Kubernetes-telepítés pedig az utolsó órákban került először valódi próbára.

**A javítás két rétegben**, mert egy réteg itt nem elég:

1. **Argo CD sync-wave.** A függőségek a 0. hullámban, a migráció az 1.-ben,
   az alkalmazás a 2.-ban. Az Argo CD megvárja, amíg az előző hullám
   egészséges lesz. A `helm.sh/hook` helyére `argocd.argoproj.io/hook: Sync`
   került, `hook-delete-policy: BeforeHookCreation`-nel — mert a Job `spec`-je
   változtathatatlan, a neve pedig `Release.Revision`-t tartalmaz, ami
   `helm template` alatt **mindig 1**, tehát újboli alkalmazáskor ütközne
   önmagával.
2. **Egy várakozó init container.** A StatefulSet lehet „egészséges" úgy is,
   hogy a Postgres még nem fogad kapcsolatot. Ez a réteg független a
   telepítő eszköztől, így sima `helm install` esetén is véd. Mindkét ágára
   leteszteltem: nem létező gazdagépnél háromszor újrapróbál és beszédes
   hibával lép ki, elérhető portnál azonnal továbbenged.

**A tanulság:** a „fut a gépemen" itt úgy nézett ki, hogy **fut a Compose-ban**
— és a Compose sorrendje mást jelent, mint a Helm hook-sorrend vagy az Argo CD
hullámok. Három különböző telepítő, három különböző sorrend-modell, és a
projekt csak az egyiket gyakorolta. A `make up` zöld volt kétszázszor is;
attól a Kubernetes-telepítés még egyszer sem futott le sikeresen.

---

---

## Mit tanultam ebből

**Ahol az AI erős volt:** sok, egymásra épülő fájl következetes megírása
(Helm-sablonok, CI-munkafolyamat, tesztvázak), és a "mi hiányzik még a
követelményekhez" típusú számvetés.

**Ahol rendszeresen tévedett:** ott, ahol egy eszköz **tényleges viselkedése**
számít, nem a dokumentált felülete. A hat legdrágább hiba (1, 2, 3, 4, 13, 14)
mind ilyen volt: SQLAlchemy session, Postgres szótövező, UUID-monotonitás,
Alembic autogenerate, konténer-entrypoint, `uv sync` célkönyvtára. Mindegyik
hihetően hangzó, határozottan megfogalmazott, és **hibás** válasz volt.

Van köztük egy közös minta, ami a legtanulságosabb: **a 12–22. hibák egyike
sem a kódban volt**, hanem a build, az indítás és az üzembe helyezés határán —
és egyiket sem fogta meg a 308 teszt. A tesztek az
alkalmazást ellenőrzik; azt, hogy az alkalmazás *elindítható és
használatba vehető-e abban a formában, ahogy szállítjuk*, külön kell
ellenőrizni. Ezért lett a `make smoke` olyan vizsgálat, ami tényleg belép,
és ezért indít a CI egy teljes compose-vermet.

Négy eset ebből külön is tanulságos. A 20.-ban **a saját környezetem adatát
állítottam a felhasználó gépéről** — egy kérdés megelőzte volna. A 21.-ben
**egy korábbi javításom lett a következő hiba forrása**, és az azt őrző
ellenőrzés önmagát vizsgálta, így sosem szólt volna: egy ellenőrző, aminek a
mércéje a saját kimenete, nem ellenőrzés. A 23.-ban pedig **egy hibaosztály
egyetlen példányát javítottam ki**, és a következő példány ott várt mögötte.
A 24.-ben a hiba **nem a kódban volt, hanem abban az utasításban, amit a
felhasználónak adtam** — ellenőrzés nélküli kézi lépésként.

**A következtetés:** az AI felgyorsítja a munkát, de a bizonyítási terhet nem
veszi át. Ezért van 308 teszt, öt statikus ellenőrző és három futtatható
forgatókönyv — nem a jegyért, hanem azért, mert nélkülük nem tudnám, hogy
működik.
