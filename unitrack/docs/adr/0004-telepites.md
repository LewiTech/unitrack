# ADR-0004 — k3d + Helm + Argo CD + OpenTofu

## Helyzet

Kell egy telepítési lánc, ami **tiszta gépen újrajátszható**, elkülönített
környezeteket ad, és támogatja a verzióváltást meg a visszaállítást. Egy fős
projekt, valódi felhőszámla nélkül.

## Döntés

Négy eszköz, **négy különböző felelősséggel**:

| Eszköz | Mit csinál | Mit **nem** |
|---|---|---|
| **Ansible** | a gép állapota: csomagok, kernel-paraméterek, hostnevek | nem telepít klasztert |
| **OpenTofu** | a k3d klaszter, a namespace-ek, az erőforráskeret, az Argo CD | nem telepíti az alkalmazást |
| **Helm** | az alkalmazás csomagolása, környezetenkénti értékfájllal | nem dönt a kiadásról |
| **Argo CD** | a kívánt állapotot a Gitből valósítja meg | nem épít image-et |

A határ a lényeg: az OpenTofu odáig megy, hogy **van hova telepíteni**, onnantól
a Git az igazság forrása.

## Miért k3d

Kubernetes Dockerben: bárhol lefut, ahol Docker van, költség nélkül, és a
javító is meg tudja ismételni. A k3s verziója rögzítve van.

Ami szándékosan **nincs**: felhős (Hetzner, AWS) modul. A követelmény a
reprodukálhatóság, nem a felhő. Egy nem használt felhős modul csak olyan kód,
amit senki nem próbált ki.

## Két környezet, valódi különbséggel

A `deploy/environments/{dev,prod}/values.yaml` nem csak névben különbözik:

| | dev | prod |
|---|---|---|
| API replikák | 1 | 2 |
| indulási ellenőrzés | `core` (adatbázis) | `strict` (adatbázis + sor + tár) |
| naplószint | debug | info |
| Argo CD szinkron | **automatikus**, self-heal | **kézi jóváhagyás** |
| erőforráskeret | 1 CPU / 2 GiB | 2 CPU / 4 GiB |

A prod kiadás **tudatos döntés** — ezért nincs benne `automated` blokk. Ezt a
`make check` (`envs` ellenőrzés) tartja karban: ha valaki beírja, a CI elhasal.

## Verzióváltás és visszaállítás

Az image **digestre is hivatkozhat**, nem csak címkére: a chart beépíti a
digestet, ha az értékfájlban meg van adva (`_helpers.tpl`). A kiadási
munkafolyamat ezt írja be a `dev` környezetbe, és így lesz a kiadás **egy
commit, ami a digestet átírja**. A repóban commitolt kiindulási állapotban a
digest üres — azt az első kiadás tölti ki. A visszaállítás `helm rollback`, és a bizonyíték a
`docs/evidence/rollback.md` fájlba kerül (`make rollback`).

## Mit adtunk fel

A `null_resource` + `local-exec` a k3d-hez nem szép: nincs karbantartott
OpenTofu provider hozzá. A k3d viszont maga idempotens, és a `triggers` kiváltja
az újraépítést, ha a paraméterek változnak.
