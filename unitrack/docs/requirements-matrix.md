# Követelmény-mátrix

Melyik követelményt mi teljesíti, és **hol található a bizonyíték.**

A "bizonyíték" oszlop két fajta hivatkozást tartalmaz:

- **fájl a repóban** — azonnal megnyitható;
- **`docs/evidence/*.md`** — futtatáskor jön létre (`make <cél>`). Ezeket a
  beadás előtt le kell futtatni; a sorrend a
  [docs/evidence/README.md](evidence/README.md)-ben van.

---

## 1. Egy főre méretezett rendszer, indokolt architektúra — 5 pont

| Mi teljesíti | Hol |
|---|---|
| FastAPI + HTMX alkalmazás, PostgreSQL, Redis-sor, objektumtár, aszinkron worker, GitHub-integráció, ICS-naptár | `app/` (45 modul) |
| 10 tábla, 2 állapotgép, egy szolgáltatási réteg két felülettel | [architecture.md](architecture.md) |
| 7 architektúra-döntés indoklással és a feladott alternatívákkal | [adr/](adr/) |

A rendszer **nem demó**: a jegyzetfeldolgozás aszinkron, hibázhat,
újrapróbálható és mérhető — erre épül a 8. és 9. terület.

## 2. Reprodukálható helyi környezet, áttekinthető repó — 5 pont

| Mi teljesíti | Hol |
|---|---|
| `make bootstrap && make up` — teljes stack egy lépésben | `Makefile`, `docker-compose.yml` |
| rögzített függőségek (lockfile), rögzített image-verziók | `uv.lock`, `make pin-images` |
| többlépcsős, nem-root konténerkép | `Dockerfile` |
| tiszta klón ellenőrzése | `make verify` → `docs/evidence/reproducibility.md` |
| `make help` megmondja, mit lehet tenni | `Makefile` |

## 3. Automatizált tesztek és folyamatos integráció — 9 pont

| Mi teljesíti | Hol |
|---|---|
| **308 teszt**: 177 egység + 131 integrációs | `tests/` |
| lefedettségi kapu (70%), a CI elhasal alatta | `.github/workflows/ci.yml` → `code` |
| `mypy --strict` (45 modul, 0 hiba), `ruff` | ugyanott |
| API-szerződés tesztje (27 eset) | `tests/integration/test_api_contract.py` |
| a HTML-felület tesztje | `tests/integration/test_htmx_surface.py` |
| **migráció fel → le → fel**, elhagyott enum nélkül | CI → `migrations` |
| 5 statikus ellenőrzés, amit sem a linter, sem a teszt nem fed le | `make check` |

A `make check` olyan hibákat fog meg, amikről a `helm template` **nem szól**:
nem létező értékút esetén üres stringet renderel, nem hibázik.

## 4. Artifact-kezelés, biztonsági vizsgálat, SBOM, titokkezelés — 7 pont

| Mi teljesíti | Hol |
|---|---|
| image GHCR-be, digestre hivatkozva | `.github/workflows/release.yml` |
| a kép belépési pontjai és a teljes compose-verem indulása | CI → `image` |
| **cosign** kulcs nélküli (OIDC) aláírás **és ellenőrzés** | ugyanott |
| **Trivy** vizsgálat, SARIF a GitHub Security fülre, CRITICAL kapu | CI → `image` |
| **SBOM** két formátumban (SPDX + CycloneDX), aláírt melléklet | CI → `image`, release |
| **gitleaks** a **teljes history-n**, saját szabályokkal | CI → `secrets`, `.gitleaks.toml` |
| **SOPS + age**: a repóban csak sablon, helyőrzőkkel | `deploy/secrets/`, [adr/0005](adr/0005-titokkezeles.md) |
| az Argo CD AppProject **nem is tud** Secretet írni | `deploy/argocd/projects/unitrack.yaml` |
| a renderelt YAML nyers titok nélkül | CI → `config` |

**A repóban nincs valódi hozzáférési titok.** Ezt a CI három módon ellenőrzi:
gitleaks, fájlnév-minták (`.env`, `keys.txt`, `*.age`), és a sablonok
helyőrző-vizsgálata.

## 5. Deklaratív telepítés, elkülönített környezetek, verzióváltás és visszaállítás — 9 pont

| Mi teljesíti | Hol |
|---|---|
| Helm chart, 13 sablon, környezetenkénti értékfájl | `deploy/helm/unitrack/` |
| **két valóban elkülönített környezet** (namespace, titok, kvóta, replika, indulási ellenőrzés, naplószint) | `deploy/environments/{dev,prod}/` |
| a migráció `pre-upgrade` hookban, a kiadás előtt | `templates/job-migration.yaml` |
| kiesés nélküli verzióváltás (`maxUnavailable: 0`, 3 próba) | `templates/deployment-api.yaml` |
| **digest-képes** telepítés — a chart digestre telepít, ha meg van adva; a kiadási munkafolyamat írja be (a címke átírható, a digest nem) | `_helpers.tpl`, értékfájlok |
| visszaállítás egy lépésben, bizonyítékkal | `make rollback` → `docs/evidence/rollback.md` |
| erőforráskeret és limit-tartomány környezetenként | `infra/tofu/main.tf`, `templates/resourcequota.yaml` |

A különbségeket a `make check` (`envs`) tartja karban: ha a prod
automatikus szinkronra váltana, **a CI elhasal.**

## 6. CD / GitOps: a kívánt állapot a Gitben — 5 pont

| Mi teljesíti | Hol |
|---|---|
| Argo CD app-of-apps: két kézzel alkalmazott erőforrás (AppProject + a gyökér Application), onnantól minden a Gitből | `deploy/argocd/projects/unitrack.yaml`, `apps/root.yaml` |
| **dev: automatikus** szinkron + self-heal | `apps/unitrack-dev.yaml` |
| **prod: kézi jóváhagyás** (nincs `automated` blokk) | `apps/unitrack-prod.yaml` |
| a release munkafolyamat **a Gitbe írja** az új digestet, és commitolja | `release.yml` → `promote-dev` |
| a Grafana-műszerfal is kódban tárolt kívánt állapot | `observability/grafana/` |
| sync-wave sorrend (CRD-k előbb, mint a rájuk hivatkozó chart) | `apps/observability.yaml` |

A kiadás nem `kubectl apply`, hanem **commit**. A visszaállítás után a Gitet is
vissza kell írni, különben a self-heal visszateszi a hibás verziót — ez a
[runbook](runbook.md#visszaallitas)ban szerepel.

## 7. IaC és konfigurációkezelés, reprodukálhatóság — 5 pont

| Mi teljesíti | Hol |
|---|---|
| **OpenTofu**: k3d klaszter, namespace-ek, kvóta, Argo CD | `infra/tofu/` |
| **Ansible**: a gép állapota, idempotens szerepekkel | `infra/ansible/` |
| rögzített eszközverziók (k3d, kubectl, helm, tofu, trivy…) | `infra/ansible/group_vars/all.yml` |
| `tofu fmt` + `validate` + `ansible-lint` a CI-ban | CI → `config` |
| **idempotencia bizonyítva**: a második futás `changed=0` | `make idempotency-check` |

**A négy réteg felelőssége nem keveredik:** Ansible → gép, OpenTofu →
klaszter, Helm → csomagolás, Argo CD → kiadás. Ennek indoklása:
[adr/0004](adr/0004-telepites.md).

## 8. Metrikák, naplózás, műszerfal, SLI/SLO — 7 pont

| Mi teljesíti | Hol |
|---|---|
| 15 saját metrika, köztük a 0,2 s-os hisztogram-határ (= az SLO küszöbe) | `app/observability.py` |
| strukturált JSON-napló `request_id`-val, API-n és workeren át | ugyanott |
| Loki + Promtail a naplók kiolvasására | `observability/loki-stack.values.yaml` |
| **műszerfal: 5 szakasz, 15 panel**, Pythonból generálva | `scripts/build_dashboards.py` |
| **3 SLI**, köztük a feldolgozási frissesség | [slo.md](slo.md) |
| 11 rögzítő szabály + 10 riasztás, **egyetlen forrásból** | `deploy/helm/unitrack/files/alert-rules.yaml` |
| többablakos, több-égési-sebességű riasztás (14,4× / 6×) | ugyanott |
| `promtool check` + `promtool test` (7 tesztblokk, 11 eset) a CI-ban | CI → `config` |
| az SLO-számok egyezése három helyen, gépi ellenőrzéssel | `make check` (`slo`) |

A harmadik SLI a lényeges: **az első kettő zöld maradna akkor is, ha a worker
teljesen leáll.**

## 9. Megbízhatósági és helyreállítási bizonyítékok — 4 pont

| Mi teljesíti | Hol |
|---|---|
| **k6** terhelésvizsgálat SLO-küszöbökkel, 3 profillal | `load/` → `make load-test` |
| **4 hibaforgatókönyv** szkriptelve, ismételhetően | `scripts/chaos/` → `make chaos` |
| hibainjektálás 6 kapcsolóval, tesztekben és futásban ugyanaz | `UNITRACK_FAULT_INJECT` |
| mentés és **végrehajtott** visszaállítási próba (a helyreállítás ideje rögzítve; valós méretű adaton mért RTO/RPO nincs) | `make backup`, `make restore` |
| hibáztatásmentes incidenselemzés valódi eseményről | [postmortem.md](postmortem.md) |
| üzemeltetési kézikönyv, amire a riasztások mutatnak | [runbook.md](runbook.md) |

## 10. Az AI-támogatott munkafolyamat szakmai ellenőrzése — 4 pont

| Mi teljesíti | Hol |
|---|---|
| a munkamódszer és a három ellenőrzési szűrő | [ai-usage.md](ai-usage.md) |
| **19 dokumentált eset, ahol az AI tévedett** — tünet, gyökér, javítás | ugyanott |
| az öt saját statikus ellenőrző (az öntesztjük kézi volt, lásd a dokumentumot) | `scripts/check.py` |
| a döntés indoklása: [adr/0007](adr/0007-ai-munkafolyamat.md) | |

A dokumentum **hibanapló, nem reklám.** Egy hibanapló, amiben nincs hiba, nem
hibanapló.

---

## Kötelező feltételek

| Feltétel | Hogyan teljesül |
|---|---|
| tiszta környezetben reprodukálható | `make verify` tiszta klónból: build, teszt, statikus ellenőrzés |
| **nem tartalmaz valódi hozzáférési titkot** | gitleaks a teljes history-n + fájlnév-minták + helyőrző-vizsgálat, mind a CI-ban |
| legalább egy felhasználói folyamatot automatizált ellenőrzés igazol | mindhármat a `tests/integration/` (131 teszt); az 1–2. folyamatot ezen felül a `make smoke` a futó rendszeren |
| 3 dokumentált folyamat, köztük egy hibaút | [user-flows.md](user-flows.md) — a 3. a hiba-helyreállítás |
| a futó rendszer HTTP-n át, bejelentkezve | `make smoke` → 21 ellenőrzés → `docs/evidence/smoke.md` |
| eszközhelyettesítés dokumentálása | SeaweedFS MinIO helyett: [adr/0003](adr/0003-objektumtar.md); a saját ellenőrzők a hiányzó eszközök helyett: [ai-usage.md](ai-usage.md) |

## Mi az, ami csak futtatással készül el

A konfiguráció és a kód kész. Ami **a te gépeden jön létre**, mert futás kell
hozzá:

| Bizonyíték | Parancs |
|---|---|
| `docs/evidence/*.md` (12 fájl) | a [sorrend itt](evidence/README.md) |
| Grafana-képernyőkép adatokkal | terhelésvizsgálat után, kézzel |
| Argo CD `Synced / Healthy` képernyőkép | `make cluster-up` után, kézzel |

Ez a két képernyőkép az egyetlen dolog, amit szkript nem tud elkészíteni.
