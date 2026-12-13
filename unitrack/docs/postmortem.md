# Incidenselemzés — a helyi környezet nem indult el

**Dátum:** 2026-12-13
**Hatás:** a `make up` minden tiszta környezetben elhasalt. Fejlesztés és
telepítés blokkolva.
**Időtartam:** ~45 perc a hibajelenségtől a javításig.
**Súlyosság:** magas (teljes blokk), de csak fejlesztői környezetben —
éles kiesés nem történt.

Ez az elemzés **hibáztatásmentes**: azt keresi, mi engedte meg a hibát, nem
azt, ki hibázott.

---

## Mi történt

A `make up` futtatásakor:

```
Error response from daemon: pull access denied for minio/minio,
repository does not exist or may require 'docker login'
make: *** [Makefile:34: up] Error 1
```

A `postgres:16.6-alpine` és a `redis:7.4-alpine` ugyancsak nem volt letölthető.

## Idővonal

| Idő | Esemény |
|---|---|
| 09:01 | A `make up` elhasal. Az első feltevés: elírt image-címke. |
| 09:05 | A címke ellenőrzése — **nem elírás**: a `minio/minio:latest` sem létezik. |
| 09:10 | Webes keresés: a MinIO community edition **2026 áprilisában archiválásra került**, a publikus konténerképeket visszavonták. Az utolsó elérhető kép 2025 szeptemberi, javítatlan súlyos CVE-vel. |
| 09:15 | Döntés: csere SeaweedFS-re (aktívan karbantartott, hivatalos kép, S3 API). |
| 09:30 | A csere elkészül: `docker-compose.yml`, Helm `dependencies.yaml`, értékfájlok, `_helpers.tpl`. |
| 09:35 | **176 egységteszt zöld, `app/` és `tests/` változatlan.** |
| 09:45 | A `postgres` és `redis` címkék javítása létező, kisebb verziószámra (`16-alpine`, `7-alpine`). |

## Gyökérok

**Két egymástól független ok, ugyanazzal a tünettel:**

1. **Külső szolgáltató visszavont egy konténerképet.** A `docker-compose.yml`
   mozgó címkére (`minio/minio:latest`-szerű hivatkozásra) épült, amiről
   feltételeztük, hogy létezni fog. A feltevés nem volt rögzítve semmiben.

2. **Nem létező pontverziók.** A `postgres:16.6-alpine` és a
   `redis:7.4-alpine` címkék sosem léteztek a Docker Hubon ebben a formában.
   Ezt **helyben soha nem derült ki**, mert a fejlesztői környezetben (ahol a
   kód készült) nem volt Docker daemon — a tesztek natív Postgres és Redis
   ellen futottak, az S3 helyett `moto` szerverrel.

A második a tanulságosabb: **a hiba ott keletkezett, ahol nem volt ellenőrzés.**

## Miért nem fogta meg semmi

| Réteg | Miért nem vette észre |
|---|---|
| 308 teszt | natív szolgáltatások ellen futnak, nem konténerben |
| `make check` | a compose-fájl szintaxisát ellenőrizte, nem a címkék létezését |
| CI | az image-eket **nevükkel** használta a `services:` blokkban, és ott a `postgres:16-alpine` volt — a compose-fájlbeli `16.6` nem futott le a CI-ban |

Három ellenőrzési réteg, és **egyik sem ellenőrizte, hogy amire hivatkozunk,
létezik-e.**

## Mit javítottunk

| Javítás | Állapot |
|---|---|
| csere SeaweedFS-re | kész |
| az image-verziók környezeti változóval felülírhatók (`OBJECTSTORE_IMAGE`, `POSTGRES_IMAGE`, `REDIS_IMAGE`) | kész |
| **`make pin-images`**: a harmadik féltől származó képek feloldása **digestre** | kész |
| létező, stabil címkék alapértelmezésben (`postgres:16-alpine`, `redis:7-alpine`) | kész |
| az eset dokumentálása az ADR-ben | [adr/0003](adr/0003-objektumtar.md) |

## Mit igazolt ez az eset

Az [ADR-0003](adr/0003-objektumtar.md) azt állította, hogy az S3-absztrakció
cserélhetővé teszi az objektumtárat. Ez most **nem elmélet volt**:

| Réteg | Változott |
|---|---|
| `docker-compose.yml`, Helm sablonok, értékfájlok | igen |
| `app/` és `tests/` | **semmi** |

Az absztrakció megtérült. Egy olyan rendszerben, ami a MinIO SDK-jára épült
volna, ez napokig tartó átírás lett volna.

## Tanulságok

**Ami jól működött:**

- A tünet és a gyökérok szétválasztása. Az első feltevés (elírás) hihető volt,
  és **ellenőrzés nélkül három különböző címkét lehetett volna kipróbálni**,
  mind hiába. Az ellenőrzés (keresés) 5 perc volt, és azonnal a valódi okhoz
  vezetett.
- A szolgáltatás-absztrakció. Lásd fent.

**Amin változtatni kell:**

- **Mozgó címkére nem épül reprodukálható környezet.** A címke átírható és
  visszavonható; a digest nem. A `make pin-images` ezt oldja meg, de
  *opcionális* — érdemes lenne a `make up` részévé tenni.
- **Amit a CI nem futtat, az nincs ellenőrizve.** A compose-fájl verziói
  sosem futottak le a CI-ban. Egy `docker compose config --quiet` +
  `docker compose pull --dry-run` lépés megfogta volna.

## Utóirat: a csere maga is elhasalt egyszer

A SeaweedFS-re váltás **első változata sem indult el**. A konténer egy
másodperc alatt meghalt, mert a compose `command`-ja shellt próbált indítani,
a kép entrypointja viszont a nem ismert argumentumot a `weed` binárisnak adja
át — így `weed sh -c "..."` lett belőle.

Ugyanaz a hibaosztály, mint a fenti: **feltevés a felső adatfolyamról,
ellenőrzés helyett.** Először a címke létezéséről, másodszor az entrypoint
viselkedéséről. A javítás egyben egyszerűsítés is lett: a kép saját `server`
alparancsa fut, a hozzáférési kulcsokat pedig fájlként csatoljuk.

Részletek: [ai-usage.md](ai-usage.md) 13. pont.

## Utóirat 2: egy harmadik indulási hiba

A csere után a `migrate` konténer `alembic: executable file not found`
hibával állt le. A `uv sync` nem oda telepített, ahova a Dockerfile hitte, így
a végső képbe **üres környezet** került — a build mégis sikeresen lefutott.

## Utóirat 3: a healthcheck, ami nem azt mérte, amire kellett

Negyedszerre a `migrate` ezzel állt le:

```
password authentication failed for user "unitrack"
```

Az adatbázis-kötet egy korábbi indításkor jött létre, más jelszóval — a
Postgres a `POSTGRES_PASSWORD`-öt **csak az első induláskor** veszi át. A
`.env`-ben azóta másik jelszó volt.

Ez önmagában ismert buktató. Ami viszont **a mi hibánk** volt: a Postgres
healthcheckje `pg_isready`-t használt, ami csak azt nézi, válaszol-e a
szerver — **a jelszót nem ellenőrzi**. Így az adatbázis `healthy`-nek
jelentette magát, miközben a rá épülő szolgáltatások nem tudtak belépni, és a
hiba egy 200 soros traceback formájában jelent meg három réteggel lejjebb.

A javítás: a healthcheck most ténylegesen hitelesít
(`psql -c "SELECT 1"`). Ellenőrizve: jó jelszóval `exit 0`, rossz jelszóval
nem nulla — a régi `pg_isready` **mindkét esetben** nullát adott.

**A tanulság:** egy healthcheck, ami nem azt vizsgálja, amire a függő
szolgáltatásoknak szükségük van, nem healthcheck, hanem zaj. A sajátunkból ez
hiányzott, pedig az egész projekt a megfigyelhetőségről szól.

Négy indulási hiba, négy különböző ok, **egy közös vonás**: mind a build és az
indítás határán volt, és egyiket sem fogta meg a 308 teszt.

## A nyitott pont lezárása

A fenti három hiba után bekerült a CI-ba, amit korábban hiányoltam:

| Ellenőrzés | Melyik hibát fogta volna meg |
|---|---|
| `docker compose config --quiet` + `docker compose up --wait` | a nem létező képcímkét **és** a meghaló konténert |
| a kép belépési pontjai `--entrypoint alembic/uvicorn` | a hiányzó parancsot |
| a `Dockerfile` build-végi önellenőrzése | a hiányzó parancsot, már a buildben |
| a Postgres healthcheckje most hitelesít | a jelszóeltérést — a megfelelő rétegben, érthető jelzéssel |

Ami **továbbra is nyitott**: a `make up` nem rögzíti automatikusan digestre a
harmadik féltől származó képeket — ehhez a `make pin-images` külön lépés.
Egy incidenselemzés, ami minden pontot "kész"-re tesz, rendszerint elhallgat
valamit.
