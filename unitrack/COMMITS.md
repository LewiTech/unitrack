# Commit-sorrend

Tizenöt commit, abban a sorrendben, ahogy a rendszer felépül: előbb az
adatmodell, aztán ami rá épül, aztán ami telepíti. Minden commit után a repó
**értelmes állapotban** van.

Másold a blokkokat egymás után. A `git add` útvonalak pontosak.

> **Megjegyzés a MinIO-esetről.** A projekt közben kiderült, hogy a MinIO
> konténerképeit visszavonták, és cserélni kellett. Ez a sorrend nem játssza
> újra az eseményt — a végleges állapotot építi fel. Az eset
> [docs/postmortem.md](docs/postmortem.md), [ADR-0003](docs/adr/0003-objektumtar.md)
> és [docs/ai-usage.md](docs/ai-usage.md) alatt van dokumentálva, ott a helye.

---

## Előkészítés

A csomagban **nincs** `.git` könyvtár, tehát tiszta lappal indulsz:

```bash
cd unitrack
git init -b main
git config user.name "A te neved"
git config user.email "neptun@example.hu"
```

> Ha mégis van már `.git`-ed egy korábbi próbálkozásból, és tiszta
> történetet szeretnél: `rm -rf .git` és utána a fenti `git init`.

Ellenőrizd, hogy a `.env` és a `.local/` **nincs** a követendő fájlok közt:

```bash
git status --porcelain | grep -E "\.env$|\.local/"   # semmit nem adhat
```

---

## 1. Projekt-alapok

```bash
git add .gitignore .editorconfig .dockerignore pyproject.toml uv.lock alembic.ini
git commit -m "chore: projekt-alapok, rogzitett fuggosegek

Python 3.13, uv lockfile-lal: a `uv sync --frozen` ugyanazt a
fuggosegfat adja ma es egy honap mulva."
```

## 2. Architektúra és az első döntések

```bash
git add README.md docs/architecture.md docs/adr/README.md \
        docs/adr/0001-stack.md docs/adr/0002-aszinkron-feldolgozas.md \
        docs/adr/0003-objektumtar.md
git commit -m "docs: architektura es az alapvetO donteseket rogzitO ADR-ek

Mit epitunk, es miert igy: FastAPI + HTMX monolit ket futtatasi
modban, aszinkron worker Redis sorral, fajlok S3-kompatibilis
objektumtarban."
```

## 3. Adatmodell és migrációk

```bash
git add app/__init__.py app/models.py app/db.py app/ids.py migrations/
git commit -m "feat(db): adatmodell, migraciok, monoton azonositok

9 tabla, natIv Postgres enumok, reszleges indexek. RFC 9562 szerinti
monoton UUIDv7 (az intra-millisecundum szamlalo nelkul az azonositok
nem voltak rendezettek).

A downgrade explicit DROP TYPE-ot tartalmaz: az Alembic autogenerate
ezt kihagyja, es nelkule a sema nem epithetO ujra."
```

## 4. Alkalmazásmag

```bash
git add app/config.py app/observability.py app/security.py app/errors.py \
        app/middleware.py app/storage.py app/queue.py app/deps.py
git commit -m "feat(core): konfiguracio, metrikak, strukturalt naplozas

pydantic-settings, 14 sajat Prometheus-metrika, structlog JSON-ban
request_id-val. A keses-hisztogram egyik hatara pontosan 0,2 s - ez az
SLO kuszobe, igy nem kell interpolalni.

Hibainjektalas (UNITRACK_FAULT_INJECT) hat kapcsoloval: ugyanezeket
hasznaljak a tesztek es a chaos-forgatokonyvek."
```

## 5. Üzleti logika

```bash
git add app/services/
git commit -m "feat(services): uzleti logika es kulsO integraciok

Egy szolgalatasi reteg, amit a HTML-felulet es a REST API egyarant
hasznal - nincs duplikalt logika.

A duplikacio-ellenOrzes SELECT-tel tortenik a beszuras elOtt, nem
IntegrityError elkapasaval: a SQLAlchemy 2.x-ben az elhasalt flush()
megmergezi a sessiont, savepointtol fuggetlenul."
```

## 6. REST API és ICS-naptár

```bash
git add app/api/ app/main.py app/cli.py
git commit -m "feat(api): REST felulet, ICS-naptar, egeszseg-vegpontok

RFC 9457 problem+json hibak, Bearer-token hitelesites read/write
jogosultsaggal. Harom egeszseg-vegpont: startupz, healthz, readyz -
a readyz kornyezettOl fuggOen core vagy strict modban."
```

## 7. HTMX felület

```bash
git add app/web/ app/templating.py
git commit -m "feat(web): HTMX felulet 32 template-tel

Reszleges frissites JavaScript-keretrendszer nelkul. Az urlapok
_method felulirassal JS nelkul is mukodnek.

A HTMX alapertelmezesben csak 2xx-re cserel tartalmat, ezert az
urlaphibak lathatatlanok voltak: a responseHandling beallitas kulon
statikus fajlban van (app.js), nem beagyazott szkriptben."
```

## 8. Aszinkron feldolgozás

```bash
git add app/worker/
git commit -m "feat(worker): jegyzet-feldolgozas, repo-szinkron, karbantartas

A feldolgozas allapotgepe: pending -> processing -> ready | partial |
failed | quarantined. A partial hasznalhato jegyzet elOnezet nelkul,
a quarantined elharitott tartalomhamisitas (410-et ad).

Cronok: lease_reaper (elakadt feladatok felszabaditasa), heartbeat,
repo_rescan, note_backfill, storage_gc."
```

## 9. Tesztek

```bash
git add tests/
git commit -m "test: 308 teszt (177 egyseg + 131 integracios)

Valodi Postgres es Redis ellen, S3 helyett moto szerverrel.
Lefedi az API-szerzOdest (27 eset), a jegyzet eletciklusat, a
repo-szinkront, a naptarat es a keresest, valamint a HTML-felulet
toredekeit."
```

## 10. Helyi környezet

```bash
git add Dockerfile docker-compose.yml .env.example Makefile \
        scripts/bootstrap.sh scripts/smoke.sh scripts/tools-check.sh \
        scripts/pin-images.sh scripts/api-token.sh scripts/verify-clean-clone.sh \
        scripts/test-db.sh scripts/check.py
git commit -m "build: konteener, compose, es a 'make up' lanc

TobblepcsOs build, nem-root felhasznalo, egy image ket futtatasi
modhoz. A make bootstrap && make up && make smoke tiszta gepen
mukodik.

A make pin-images digestre rogziti a harmadik felu kepeket: a cimke
atirhato es visszavonhato, a digest nem.

A scripts/check.py ot statikus ellenOrzest futtat, amit sem a linter,
sem a teszt nem fed le - peldaul nem letezO Helm-ertekutat, amire a
helm template csak ures stringet renderel."
```

## 11. Folyamatos integráció

```bash
git add .github/workflows/ci.yml .gitleaks.toml
git commit -m "ci: hat job, egyetlen kotelezO statusszal

kod (ruff, mypy --strict, 308 teszt, 70% lefedettsegi kapu),
migraciok (fel -> le -> fel, maradek enum nelkul), titkok (gitleaks a
TELJES history-n), image (build, nem-root, Trivy, SBOM),
konfiguracio (make check, helm, kubeconform, tofu, ansible, promtool).

A migrations job azert futtatja a teljes kort, mert a downgrade
korabban enum tipusokat hagyott hatra."
```

## 12. Telepítés: Helm, környezetek, titokkezelés

```bash
git add deploy/helm/ deploy/environments/ deploy/secrets/ .sops.yaml \
        scripts/secrets-init.sh scripts/secrets-apply.sh \
        scripts/deploy.sh scripts/rollback.sh \
        docs/adr/0004-telepites.md docs/adr/0005-titokkezeles.md
git commit -m "feat(deploy): Helm chart, ket elkulonitett kornyezet, SOPS

A dev es a prod valoban kulonbozik: namespace, titok, kvota,
replikaszam, indulasi ellenOrzes, naploszint.

Verziovaltas kieses nelkul (maxUnavailable: 0), digest alapu
telepitessel. A migracio pre-upgrade hookban fut.

A repoban sablonok vannak, helyOrzOkkel. A valodi titok helyben keszul
(make secrets-init), SOPS-szal titkositva - a titkositott fajl
commitolhato, a visszafejtO age kulcs SOHA nem."
```

## 13. GitOps

```bash
git add deploy/argocd/ docs/adr/0006-megfigyelhetoseg.md
git commit -m "feat(gitops): Argo CD app-of-apps

Egyetlen eroforrast kell kezzel alkalmazni, onnantol a Git az igazsag
forrasa.

A dev automatikusan szinkronizal (selfHeal), a prod KEZI jovahagyast
ker - a verziovaltas tudatos dontes. Az AppProject
namespaceResourceBlacklist-je kizarja a Secretet: a vezerlOsik nem is
tudna titkot felulirni."
```

## 14. IaC, megfigyelhetőség, megbízhatóság

```bash
git add infra/ observability/ load/ scripts/chaos/ \
        scripts/build_dashboards.py scripts/hcl_align.py \
        scripts/backup.sh scripts/restore.sh \
        scripts/load-test.sh scripts/slo-report.sh scripts/security-scan.sh \
        scripts/sbom.sh scripts/cluster-up.sh scripts/idempotency-check.sh \
        scripts/observability-open.sh docs/slo.md
git commit -m "feat(platform): OpenTofu, Ansible, Prometheus, Loki, k6, chaos

Negy reteg, negy felelOsseg: Ansible a gep, OpenTofu a klaszter, Helm
a csomagolas, Argo CD a kiadas.

Harom SLI: elerhetOseg, keses, es feldolgozasi frissesseg. A harmadik
azert kell, mert az elsO kettO zold maradna akkor is, ha a worker
teljesen leall.

A riasztasi szabalyok EGYETLEN fajlban vannak: ezt agyazza be a Helm,
ezt teszteli a promtool, es ezt veti ossze a make check a chart
ertekeivel. Ha a harom szam elcsuszik, a CI elhasal.

A muszerfal Pythonbol generalodik (5 szakasz, 15 panel): nem 1500 sor
JSON-t kell atnezni."
```

## 15. Kiadás és a maradék dokumentáció

```bash
git add .github/workflows/release.yml docs/runbook.md \
        docs/user-flows.md docs/requirements-matrix.md \
        docs/ai-usage.md docs/postmortem.md docs/adr/0007-ai-munkafolyamat.md \
        docs/evidence/ COMMITS.md
git commit -m "ci+docs: kiadasi lanc, uzemeltetes, kovetelmeny-matrix

A release munkafolyamat: GHCR-be epit, cosign-nal kulcs nelkul
(OIDC) alair ES ellenOrzi, SBOM-ot csatol, majd a Gitbe irja az uj
digestet - innen veszi az Argo CD.

Dokumentacio: uzemeltetesi kezikonyv a riasztasokhoz, harom
felhasznaloi folyamat (a harmadik hibaut), kovetelmeny-matrix, es az
AI-tamogatott munkafolyamat ellenOrzese 16 dokumentalt hibaval."
```

---

## Ellenőrzés a commitok után

```bash
git log --oneline
git status --porcelain          # üresnek kell lennie
git ls-files | grep -E "^\.env$|keys\.txt|\.age$"   # semmit nem adhat
```

Ha a `git status` nem üres, nézd meg, mi maradt ki:

```bash
git status --porcelain
```

## Feltöltés privát repóba

```bash
gh repo create unitrack --private --source=. --remote=origin --push
```

vagy kézzel:

```bash
git remote add origin git@github.com:<felhasznalonev>/unitrack.git
git push -u origin main
```

Utána **a GitHubon**, hogy a CI és a kiadás működjön:

1. `Settings → Actions → General → Workflow permissions` →
   *Read and write permissions* (a release job a Gitbe ír).
2. `Settings → Branches` → védelem a `main`-re, kötelező statusz: **`CI rendben`**.
3. Írd át az `OWNER` helyőrzőt a GitHub-felhasználónevedre. **Ez 16 fájlt
   érint** — köztük az Argo CD alkalmazásokat (különben nem tudja klónozni a
   repót), a riasztások `runbook_url`-jeit és a hozzájuk tartozó promtool
   tesztet (ezeknek egyszerre kell változniuk, különben a CI elbukik):

**Figyelem: ket kulonbozo csere kell, nem egy.** A GitHub-felhasznalonev
tartalmazhat nagybetut, a `github.com/` URL-ek ezt el is fogadjak - a
konteneres kep-hivatkozasok viszont **nem**: az OCI-szabvany szerint a
nevter csak kisbetus lehet. Egyetlen szo szerinti cserevel
`ghcr.io/LewiTech/unitrack` keletkezik, amitol a kubelet nem pull-hibat ad,
hanem ezt:

```
Status: InvalidImageName
```

A hibauzenet nem arulja el, mi a baj a nevvel, es minden kozbenso lepes
elfogadja: a `helm template` rendereli, a `kubectl apply` elfogadja, az
Argo CD szinkronba is hozza. Csak a kubelet utasitja el, a legvegen.

```bash
USER=<felhasznalonev>                 # ahogy a GitHubon all, pl. LewiTech
USER_LC=$(echo "$USER" | tr 'A-Z' 'a-z')

# eloszor nezd meg, mit fog erinteni:
grep -rl "OWNER/unitrack" . --exclude-dir=.git --exclude-dir=.venv

# 1. a konteneres kep-hivatkozasok: KISBETUS
grep -rlZ "ghcr.io/OWNER/unitrack" . --exclude-dir=.git --exclude-dir=.venv \
  | xargs -0 sed -i "s|ghcr.io/OWNER/unitrack|ghcr.io/$USER_LC/unitrack|g"

# 2. minden mas (git-cimek, runbook_url-ek): szo szerint
grep -rlZ "OWNER/unitrack" . --exclude-dir=.git --exclude-dir=.venv \
  | xargs -0 sed -i "s|OWNER/unitrack|$USER/unitrack|g"

# ellenorzes
grep -rn "OWNER/unitrack" . --exclude-dir=.git --exclude-dir=.venv || echo "nincs tobb OWNER"
make check                            # az `images` ellenorzes ezt most mar fogja

git commit -am "chore: a repo cime beallitva"
```

A `make check` `images` ellenorzese harom dolgot nez: nagybetus kep-hivatkozast,
felig kicserelt (vegyes) allapotot, es azt, hogy a sablon erintetlen-e. Igy ez a
hiba nem tud csendben bennmaradni.

## Végül: a futtatható bizonyítékok

A kód és a konfiguráció ezzel kész. Ami még kell, az a **futtatás** — a
sorrend a [docs/evidence/README.md](docs/evidence/README.md)-ben van.

A futtatás után a bizonyítékok **külön commitba** kerülnek, mert a kész
kódról készülnek:

```bash
git add docs/evidence/
git commit -m "docs: futtatasi bizonyitekok es kepernyokepek"
git push
```

A `docs/evidence/` alatt **nincs** `.gitignore`: ezek a fájlok a beadandó
része, nem átmeneti melléktermékek.
