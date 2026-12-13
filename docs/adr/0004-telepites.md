# ADR-0004 — k3d + Helm + Argo CD + OpenTofu

## Helyzet

Kell egy telepítési lánc, ami **tiszta gépen újrajátszható**, elkülönített
környezeteket ad, és támogatja a verzióváltást meg a visszaállítást.

## Döntés

Négy eszköz, **négy különböző felelősséggel**:

| Eszköz | Mit csinál | Mit **nem** |
|---|---|---|
| **Ansible** | a gép állapota: csomagok, kernel-paraméterek, hostnevek | nem telepít klasztert |
| **OpenTofu** | a k3d klaszter, a namespace-ek, az erőforráskeret, az Argo CD | nem telepíti az alkalmazást |
| **Helm** | az alkalmazás csomagolása, környezetenkénti értékfájllal | nem dönt a kiadásról |
| **Argo CD** | a kívánt állapotot a Gitből valósítja meg | nem épít image-et |


## Miért k3d

Kubernetes Dockerben: bárhol lefut, ahol Docker van, költség nélkül, és bárki meg tudja ismételni. A k3s verziója rögzítve van.


## Két környezet, valódi különbséggel

A `deploy/environments/{dev,prod}/values.yaml` nem csak névben különbözik:

| | dev | prod |
|---|---|---|
| API replikák | 1 | 2 |
| indulási ellenőrzés | `core` (adatbázis) | `strict` (adatbázis + sor + tár) |
| naplószint | debug | info |
| Argo CD szinkron | **automatikus**, self-heal | **kézi jóváhagyás** |
| erőforráskeret | 1 CPU / 2 GiB | 2 CPU / 4 GiB |


## Verzióváltás és visszaállítás

Az image **digestre is hivatkozhat**, nem csak címkére: a chart beépíti a digestet, ha az értékfájlban meg van adva (`_helpers.tpl`). A kiadási munkafolyamat ezt írja be a `dev` környezetbe, és így lesz a kiadás **egy commit, ami a digestet átírja**. A repóban commitolt kiindulási állapotban a digest üres, azt az első kiadás tölti ki. A visszaállítás `helm rollback`, és a bizonyíték a
`docs/evidence/rollback.md` fájlba kerül (`make rollback`).
