# UniTrack

Egyetemi tanulmánykövető: szemeszterek, tantárgyak, saját jegyzetek, oktatói
anyagok, vizsgaidőpontok, git-repók.

*Felhő és DevOps — egyéni projektmunka.*

```
                    ┌──────────────────────────────────┐
  böngésző ────────►│  api  (FastAPI + HTMX)           │
  curl / ICS ──────►│  worker  (arq)                   │
                    └────┬──────────┬──────────┬───────┘
                    ┌────▼────┐ ┌───▼────┐ ┌───▼────────┐
                    │Postgres │ │ Redis  │ │objektumtár │
                    └─────────┘ └────────┘ └────────────┘
```

Egy konténerkép, két futtatási mód. Miért éppen így:
[docs/architecture.md](docs/architecture.md).

---

## Indulás

Kell hozzá: **Docker**, **make**, **git**. Az alkalmazás futtatásához más nem
kell — a tesztekhez és a linterekhez viszont **[uv](https://docs.astral.sh/uv/)**
is (a `make bootstrap` ezzel készíti el a `.venv`-et).

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh    # ha még nincs
```

```bash
make bootstrap     # .env létrehozása, jelszó generálása
make up            # a teljes stack elindul
make smoke         # füstteszt: valóban kiszolgál-e
```

Az alkalmazás: **http://localhost:8000**

### Belépés

A fiók az **adatbázisban** van, nem a `.env`-ben — a `make up` hozza létre a
`.env` jelszó-hashéből.

| | |
|---|---|
| e-mail | `UNITRACK_OWNER_EMAIL` a `.env`-ben (alapértelmezés: `hallgato@example.test`) |
| jelszó | a `make bootstrap` **egyszer** kiírja — jegyezd fel |

Ha lemaradtál róla, vagy a bootstrap nem tudott jelszót generálni:

```bash
make user PASSWORD=sajatjelszo
```

Ez létrehozza vagy frissíti a fiókot. Bármikor újrafuttatható.

### Ha valami nem indul

Először mindig: `make ps`, majd a hibás szolgáltatás naplója —
`docker compose logs <szolgaltatas>`. A `make up` összefoglalója nem mutatja a
konténerek hibaüzenetét.

| Tünet | Ok | Megoldás |
|---|---|---|
| `Nincs .env fajl` | nem futott a bootstrap | `make bootstrap` |
| `Hianyzik a .local/s3.json` | ugyanaz | `make bootstrap` |
| a `migrate` elhasal: `password authentication failed` | az adatbázis-kötet egy **korábbi** jelszóval inicializálódott — a Postgres a `POSTGRES_PASSWORD`-öt csak az *első* induláskor veszi át | `docker compose down -v && make up` (a kötetben nincs adat, amíg a migráció nem futott) |
| `port is already allocated` | foglalt port a gépeden | állítsd át a `.env`-ben: `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT`, `S3_PORT` |
| `pull access denied` / `manifest unknown` | a felső adatfolyam visszavont egy képcímkét | `make pin-images`, majd nézd meg a [postmortem](docs/postmortem.md)ot |
| `make test` elhasal: `az alembic downgrade base elbukott` | nem fut a stack, vagy nincs teszt-adatbázis | `make up`, utána `make test` (a teszt-adatbázis magától elkészül) |

Teljes újrakezdés (**minden adatot eldob**):

```bash
make clean-all && make bootstrap && make up
```

## A teljes lánc (Kubernetes, GitOps)

```bash
make tools-check       # mi hiányzik még
make secrets-init      # titkok helyben, age kulccsal (a kulcs NEM kerül Gitbe)
make cluster-up        # k3d klaszter + Argo CD + app-of-apps bootstrap
make secrets-apply     # titkok a klaszterbe + Grafana admin-jelszó
make observability-open
```

A `make cluster-up` utolsó lépése az **Argo CD bootstrap**: két erőforrást
alkalmaz kézzel (az AppProjectet és a gyökér Applicationt), onnantól minden a
Gitből jön. Ez a GitOps határa.

> **Ehhez a szakaszhoz hozzáférés kell a repóhoz.** A `deploy/argocd/` alatti
> alkalmazások erre a git-repóra mutatnak, ami **privát** — az Argo CD csak
> akkor tud szinkronizálni, ha a klaszter hozzáfér hozzá. Enélkül a
> `make cluster-up` lefut, az Argo CD elindul, de az alkalmazások `Unknown`
> állapotban maradnak.
>
> A lánc lefutásának bizonyítéka ezért a `docs/evidence/` alatt van, a két
> képernyőképpel együtt (Grafana, Argo CD). A **helyi** réteg
> (`make up`, `make smoke`, `make test`) ettől függetlenül, hozzáférés nélkül
> is végigfut.

Innentől a telepítés a Gitből megy: az Argo CD szinkronizál. A **dev**
automatikusan, a **prod kézi jóváhagyással**.

`make help` megmutatja az összes célt.

## Dokumentáció

| Kérdés | Hol |
|---|---|
| Hogyan épül fel? | [architecture.md](docs/architecture.md) |
| Miért így? | [adr/](docs/adr/) — 7 döntés |
| Mit tud a felhasználó? | [user-flows.md](docs/user-flows.md) — 3 folyamat |
| Mit mérünk, mire riasztunk? | [slo.md](docs/slo.md) |
| Mi a teendő, ha riaszt? | [runbook.md](docs/runbook.md) |
| Hogyan ellenőriztem az AI munkáját? | [ai-usage.md](docs/ai-usage.md) |
| Melyik követelményt mi teljesíti? | **[requirements-matrix.md](docs/requirements-matrix.md)** |
| Egy valódi incidens elemzése | [postmortem.md](docs/postmortem.md) |

## Ellenőrzés

```bash
make test-unit     # 176 teszt — nem kell hozzá semmi
make test          # mind a 307 (az integrációsokhoz fusson a `make up`)
make lint          # ruff + mypy --strict
make check         # template, helm, tofu, környezetek, SLO
make verify        # minden, tiszta klónból
```

Az integrációs tesztek **valódi** Postgres, Redis és objektumtár ellen futnak,
a `make up` által indított vermet használva. Saját adatbázist kapnak
(`unitrack_test`), hogy a fejlesztői adatokat ne töröljék — ezt a
`scripts/test-db.sh` készíti elő automatikusan.

A `make check` olyan hibákat fog meg, amiket sem a linter, sem a teszt nem lát
— például nem létező Helm-értékutat, amire a `helm template` csak üres
stringet renderel, hiba nélkül.

## Megbízhatóság

```bash
make chaos         # 4 hibaforgatókönyv és a helyreállás
make load-test     # k6, SLO-küszöbökkel
make rollback      # verzióváltás visszavonása
make backup && make restore FILE=...
```

Mindegyik `docs/evidence/` alá írja, mi történt.

## Felépítés

```
app/              az alkalmazás (45 modul)
tests/            308 teszt: unit + integration
migrations/       Alembic, 3 migráció
deploy/
  helm/           a chart (13 sablon)
  environments/   dev és prod értékfájl
  argocd/         app-of-apps
  secrets/        CSAK sablonok, helyőrzőkkel
infra/
  tofu/           k3d klaszter + platform
  ansible/        a gép állapota
observability/    Prometheus, Loki, Grafana
load/             k6
scripts/          make célok mögötti szkriptek
docs/             a fenti táblázat
```

## Titkok

**A repóban nincs valódi hozzáférési titok.** A `deploy/secrets/` csak
sablonokat tartalmaz. A valódi titkok helyben készülnek (`make secrets-init`),
age kulccsal titkosítva, és nincsenek commitolva.

Ezt a CI három módon ellenőrzi: gitleaks a teljes history-n, fájlnév-minták,
és a sablonok helyőrző-vizsgálata.
