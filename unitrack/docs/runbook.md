# Üzemeltetési kézikönyv

Mit kell tenni, ha egy riasztás megszólal. Minden szakasz ugyanabban a
sorrendben halad: **mit jelent → mit nézz meg → mit tegyél.**

A riasztások `runbook_url` annotációi erre a fájlra, a megfelelő szakaszra
mutatnak.

Előkészítés minden szakaszhoz:

```bash
export KUBECONFIG=$(pwd)/infra/tofu/kubeconfig
NS=unitrack-prod    # vagy unitrack-dev
```

---

<a id="elerhetoseg"></a>

## Hibabüdzsé-elfogyás: elérhetőség

**Riasztás:** `UniTrackAvailabilityBudgetBurningFast`, `UniTrackAvailabilityBudgetBurningSlow`

A kérések túl nagy aránya ad 5xx-et. A gyors változat 1 óra alatt a 30 napos
büdzse 2%-át égeti el; a lassú 6 óra alatt a 10%-át.

### Mit nézz meg

```bash
# 1. Fut-e egyáltalán?
kubectl -n $NS get pods
kubectl -n $NS rollout status deployment/unitrack-api --timeout=30s

# 2. Melyik útvonal hibázik?
#    Grafana -> UniTrack SLO -> "Hibaarány útvonal szerint"
#    vagy közvetlenül:
#    sum by (route) (rate(unitrack_http_requests_total{status_class="5xx"}[5m]))

# 3. Mit mond a napló? (strukturált JSON, a request_id összekapcsolja a kérést)
kubectl -n $NS logs -l app.kubernetes.io/component=api --tail=100 | \
  grep '"level":"error"' | tail -20

# 4. Él-e, amire épül?
kubectl -n $NS get pods -l app.kubernetes.io/component=postgresql
curl -s http://localhost:8080/api/v1/health/ready | python3 -m json.tool
```

### Mit tegyél

| Amit látsz | Mit tegyél |
|---|---|
| `CrashLoopBackOff` a legutóbbi kiadás után | **visszaállítás** → [lentebb](#visszaallitas) |
| az adatbázis pod nem fut | `kubectl -n $NS rollout restart statefulset/unitrack-postgresql`, majd várd ki a `Ready`-t |
| `OOMKilled` | emeld a `resources.limits.memory`-t az értékfájlban, és adj ki új verziót |
| egy útvonal hibázik, a többi jó | alkalmazáshiba — nézd meg a napló `request_id`-ját, és írj rá tesztet javítás előtt |
| minden zöld, mégis riaszt | a riasztás már lecsengett, de a büdzse még nem töltődött fel; nézd meg a "Hibabüdzsé" panelt |

---

<a id="kesles"></a>

## Hibabüdzsé-elfogyás: késés

**Riasztás:** `UniTrackLatencyBudgetBurning`

A kérések kevesebb mint 95%-a megy 200 ms alatt.

### Mit nézz meg

```bash
# Melyik útvonal lassú? (a p95 útvonal szerint)
#   histogram_quantile(0.95, sum by (route, le) (
#     rate(unitrack_http_request_duration_seconds_bucket[5m])))

# Van-e erőforráshiány?
kubectl -n $NS top pods

# Nem a kvóta fogta meg?
kubectl -n $NS describe resourcequota unitrack-quota
```

### Mit tegyél

| Amit látsz | Mit tegyél |
|---|---|
| a `/notes` és a `/search` lassú | adatbázis-index; nézd meg a lekérdezést `EXPLAIN ANALYZE`-zal |
| minden útvonal egyformán lassú | CPU-korlát; emeld a `resources` értékeket, vagy a replikaszámot |
| csak a letöltés lassú | az objektumtár a szűk hely — az előre aláírt URL kikerüli a Pythont, ezt ellenőrizd (302-t kell adnia) |
| terhelésvizsgálat közben riaszt | ez a vizsgálat célja; a `make load-test` eredménye a `docs/evidence/load-test.md`-ben |

---

<a id="worker"></a>

## A worker lemaradt

**Riasztás:** `UniTrackProcessingStale`, `UniTrackQueueGrowing`,
`UniTrackWorkerDown`

Ez a **csendes hiba**: a weboldal gyors és zöld marad, de a feltöltött
jegyzetek `pending` állapotban állnak. Ezért van rá külön SLI.

### Mit nézz meg

```bash
kubectl -n $NS get pods -l app.kubernetes.io/component=worker
kubectl -n $NS logs -l app.kubernetes.io/component=worker --tail=100

# Sorhossz és a legrégebbi várakozó elem
#   unitrack_queue_depth
#   unitrack_pending_items

# Elakadt feladatok az adatbázisban
kubectl -n $NS exec -it statefulset/unitrack-postgresql -- \
  psql -U unitrack -d unitrack -c \
  "SELECT status, count(*), min(created_at) FROM job_run GROUP BY status;"
```

### Mit tegyél

| Amit látsz | Mit tegyél |
|---|---|
| a worker pod nem fut | `kubectl -n $NS rollout restart deployment/unitrack-worker` |
| fut, de a sor nő | a Redis nem érhető el — nézd meg a worker naplójában a kapcsolódási hibát |
| `processing` állapotban ragadt feladatok | a `lease_reaper` cron 5 percenként felszabadítja őket; ha nem, indítsd újra a workert |
| sok `TransientFailure` | külső szolgáltatás (objektumtár, GitHub) hibázik — nézd meg a `unitrack_external_requests_total` metrikát |
| `partial` állapotú jegyzetek | az előnézet nem készült el, a szöveg igen; `make api-token` majd a `/settings/backfill` újrafuttatja |

A sor **kiürülése után** a frissességi SLI magától visszatér — nincs kézi
beavatkozás.

---

<a id="github"></a>

## A GitHub-integráció hibázik

**Riasztás:** `UniTrackGitHubDegraded`

### Mit nézz meg

```bash
# Degradált módban van?
curl -s http://localhost:8080/metrics | grep unitrack_degraded_mode

# Mennyi kérés maradt a GitHub-kvótából?
curl -s http://localhost:8080/metrics | grep unitrack_external_rate_limit_remaining
```

### Mit tegyél

Ez **nem incidens**: tervezett viselkedés. A repó-kártyák a legutóbbi sikeres
állapotot mutatják, `stale` jelöléssel. Az alkalmazás nem hibázik.

| Amit látsz | Mit tegyél |
|---|---|
| `rate_limited` | várj; a `next_sync_after` magától kitolódik. Kézi szinkron: a repó-kártya "Szinkronizálás" gombja megkerüli a várakozást |
| `error` vagy `not_found` | a repó privát lett vagy törölték — a felületen jelenik meg, felhasználói művelet kell |
| `degraded_mode` = 1 tartósan | a GitHub tartósan elérhetetlen; a gyorsítótár érvényes marad, nincs mit tenni |

---

<a id="visszaallitas"></a>

<a id="egyeb"></a>

## További riasztások

Ezeket a fenti szakaszok fedik, de a nevük itt is szerepeljen, hogy a riasztás
szövegéből vissza lehessen keresni:

| Riasztás | Mit jelent | Hová menj |
|---|---|---|
| `UniTrackApiDown` | egyetlen API-példány sem válaszol | [elérhetőség](#elerhetoseg) |
| `UniTrackFailedNotes` | sok jegyzet `failed` állapotban | [worker](#worker) |
| `UniTrackFaultInjectionActive` | **hibainjektálás** van bekapcsolva | ha nem te kapcsoltad be, nézd meg a pod környezeti változóit: `UNITRACK_FAULT_INJECT` |

A `UniTrackFaultInjectionActive` éles környezetben mindig gyanús: a
hibainjektálás a `make chaos` eszköze, nem futhat magától.

## Verzióváltás és visszaállítás

### Új verzió kiadása

A kiadás **nem** `kubectl apply`. A kívánt állapot a Gitben van:

```bash
# A release munkafolyamat ezt automatikusan megteszi a dev környezetre:
# deploy/environments/dev/values.yaml <- az új image digest, commitolva.
# Prodra kézzel:
git switch -c release/v1.2.3
# írd át a digestet a deploy/environments/prod/values.yaml-ban
git commit -am "release: prod v1.2.3"
git push
# majd az Argo CD felületén: Sync (a prod kézi jóváhagyást kér)
```

### Visszaállítás

```bash
make rollback            # az előző revízióra
make rollback REV=3      # egy adott revízióra
```

A szkript rögzíti, mi történt:

```bash
helm -n $NS history unitrack
cat docs/evidence/rollback.md
```

Utána **a Gitet is vissza kell írni**, különben az Argo CD (a dev
környezetben, ahol a self-heal be van kapcsolva) visszateszi a hibás verziót:

```bash
git revert <a kiadás commitja>
git push
```

Az adatbázis-migráció **előre kompatibilis**: a migráció a `pre-upgrade` Helm
hookban fut, és csak hozzáadó (additív) változásokat tartalmaz. Ezért a kód
visszaállítása önmagában biztonságos — a séma előrébb lehet, mint a kód.

---

<a id="helyreallitas"></a>

## Mentés és helyreállítás

```bash
make backup              # Postgres dump + az objektumtár tartalma
make restore FILE=...    # visszaállítás, majd ellenőrzés
```

A helyreállítási próba eredménye a `docs/evidence/dr-drill.md`-be kerül: mikor
indult, mi állt helyre, és mennyi ideig tartott. **Valós méretű adaton mért
RTO/RPO nincs** — ezt a szkript is kiírja a bizonyítékba. Egy fejlesztői
adathalmazon mért érték félrevezető lenne.

### Teljes vesztés esetén

```bash
make cluster-up          # a klaszter újraépítése nulláról (OpenTofu)
make secrets-apply       # a titkok visszatöltése (a kulcs NEM a repóban van!)
# az Argo CD magától szinkronizál -> az alkalmazás fut
make restore FILE=backups/<legutóbbi>.tar.gz
```

**Mire van szükség, ami nincs a repóban:** az age privát kulcs
(`~/.config/sops/age/keys.txt`) és a legutóbbi mentés. Ezek nélkül a klaszter
újraépül, de az adat nem.
