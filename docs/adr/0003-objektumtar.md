# ADR-0003 — Fájlok S3-kompatibilis objektumtárban

## Helyzet

A felhasználó PDF-eket, képeket és markdown-jegyzeteket tölt fel. Ezeket
tárolni kell, és menthetőnek kell lenniük.

## Döntés

S3-kompatibilis objektumtár, **boto3**-mal elérve. Az adatbázisban csak a metaadat van (kulcs, ellenőrzőösszeg, MIME-típus, méret). A letöltés **előre aláírt URL**-lel megy, így a fájl nem a Python folyamaton keresztül áramlik.

Helyben és a klaszterben is **SeaweedFS** szolgáltatja az S3 API-t, a tesztekben pedig a **moto**. Az alkalmazás egyiket sem tudja: a `app/storage.py` csak az S3 API-t ismeri.

## Miért

| Alternatíva | Miért nem |
|---|---|
| fájlok az adatbázisban (BYTEA) | a mentés mérete elszalad, és minden letöltés a Pythonon megy át |
| fájlok a pod lemezén | a második replikával elveszik; a `maxUnavailable: 0` verzióváltás nem működne |

## Utólagos megjegyzés (2026-12-13)

Eredetileg **MinIO**-val próbáltam. A `make up` elhasalt:

```
pull access denied for minio/minio, repository does not exist
```

Nem elírás: a MinIO community edition 2026 áprilisában archiválásra került, a publikus image-eket pedig visszavonták. A csere **SeaweedFS**-re így nézett ki:

| Réteg | Változott |
|---|---|
| `docker-compose.yml`, Helm `dependencies.yaml`, értékfájlok | igen |
| `app/` és `tests/` | **semmi** — 176 egységteszt változatlanul zöld |

Ez volt az ADR gyakorlati próbája: az absztrakció azért van, hogy a mögötte lévő szolgáltatás cserélhető legyen.

**A tanulság be is épült:** a harmadik féltől származó image-ek mostantól **digestre rögzíthetők** (`make pin-images`), mert a címke átírható, a digest nem. A verziók pedig rögzített, **ellenőrzötten létező** címkékre mutatnak
(`chrislusf/seaweedfs:4.56`, `postgres:16-alpine`, `redis:7-alpine`).

A csere maga is adott még egy tanulságot: a konténert nem a saját
shell-parancsunkkal indítjuk, hanem a kép **saját entrypointjával**
(`server` alparancs), a hozzáférési kulcsokat pedig **fájlként** kapja és nem futásidőben generált konfigurációként. Hogy miért, az
[ai-usage.md](../ai-usage.md) 13. pontjában van.
