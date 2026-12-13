# Incidenselemzés — a helyi környezet nem indult el

**Dátum:** 2026-12-13
**Hatás:** a `make up` minden tiszta környezetben elhasalt. Fejlesztés és
telepítés blokkolva.
**Időtartam:** ~45 perc a hibajelenségtől a javításig.
**Súlyosság:** magas (teljes blokk), de csak fejlesztői környezetben, éles kiesés nem történt.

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

Az [ADR-0003](adr/0003-objektumtar.md) azt állította, hogy az S3-absztrakció cserélhetővé teszi az objektumtárat.

| Réteg | Változott |
|---|---|
| `docker-compose.yml`, Helm sablonok, értékfájlok | igen |
| `app/` és `tests/` | **semmi** |


## Tanulságok

**Ami jól működött:**

- A tünet és a gyökérok szétválasztása. Az első feltevés hihető volt
  és **ellenőrzés nélkül három különböző címkét lehetett volna kipróbálni**,  mind hiába. Az ellenőrzés (keresés) 5 perc volt, és azonnal a valódi okhoz vezetett.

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

## A nyitott pont lezárása

A fenti három hiba után bekerült a CI-ba, amit korábban hiányoltam:

| Ellenőrzés | Melyik hibát fogta volna meg |
|---|---|
| `docker compose config --quiet` + `docker compose up --wait` | a nem létező képcímkét **és** a meghaló konténert |
| a kép belépési pontjai `--entrypoint alembic/uvicorn` | a hiányzó parancsot |
| a `Dockerfile` build-végi önellenőrzése | a hiányzó parancsot, már a buildben |
| a Postgres healthcheckje most hitelesít | a jelszóeltérést — a megfelelő rétegben, érthető jelzéssel |

Ami **továbbra is nyitott**: a `make up` nem rögzíti automatikusan digestre a harmadik féltől származó képeket, ehhez a `make pin-images` külön lépés.
Egy incidenselemzés, ami minden pontot "kész"-re tesz, rendszerint elhallgat
valamit.
