# Bizonyítékok

Ez a könyvtár **futtatás eredményét** gyűjti. A fájlokat szkriptek írják, de
**commitolni kell őket** — a javító nem tudja lefuttatni a klasztert a te
gépeden, tehát csak ezekből látja, hogy a lánc valóban működött.

Egy állítás a dokumentációban annyit ér, amennyit bizonyítani lehet. Ezek a
futtatások a bizonyítás — és a bizonyíték csak akkor ér valamit, ha benne van
a repóban.

| Fájl | Mi hozza létre | Mit bizonyít |
|---|---|---|
| `smoke.md` | `make smoke` | a futó rendszer kiszolgál: bejelentkezés + az 1–2. folyamat |
| `chaos-worker-crash.md` | `make chaos` | a worker összeomlása nem veszti el a feladatot |
| `chaos-storage-outage.md` | `make chaos` | az objektumtár kiesése nem veszít adatot; a hiba elmúltával `ready` |
| `chaos-database-outage.md` | `make chaos` | az adatbázis kiesésekor a pod kikerül a forgalomból, majd helyreáll |
| `chaos-github-outage.md` | `make chaos` | a külső API kiesése `stale` állapotot ad, nem hibát |
| `rollback.md` | `make rollback` | verzióváltás és visszaállítás működik |
| `dr-drill.md` | `make restore` | mentés-helyreállítás és a helyreállítás ideje |
| `load-test.md` | `make load-test` | a terhelés alatti SLO-megfelelés (k6) |
| `slo-report.md` | `make slo-report` | a három SLI aktuális állása |
| `idempotency.md` | `make idempotency-check` | az Ansible második futása `changed=0` |
| `supply-chain.md` | `make security` | Trivy, gitleaks, SBOM eredménye |
| `reproducibility.md` | `make verify` | tiszta klónból reprodukálható |

## Javasolt sorrend beadás előtt

```bash
make verify            # tiszta klón: build + teszt + statikus ellenőrzés
make smoke             # a három folyamat, valódi szolgáltatások ellen
make cluster-up        # k3d + platform + Argo CD
make secrets-apply
make chaos             # hibaforgatókönyvek
make load-test         # terhelés + SLO
make rollback          # verzióváltás-bizonyíték
make backup && make restore FILE=...
make slo-report
```

Ehhez jön **két képernyőkép**, amit szkript nem tud elkészíteni:

1. a Grafana *UniTrack SLO* műszerfal, adatokkal (terhelésvizsgálat után),
2. az Argo CD felülete a `Synced / Healthy` alkalmazásokkal.

Ezeket tedd ide `grafana-slo.png` és `argocd-apps.png` néven.

## Commitold őket

```bash
make smoke && make verify        # ... es a tobbi, amit lefuttatsz
git add docs/evidence/
git commit -m "docs: futtatasi bizonyitekok"
```

Ez a **legutolsó** commit a sorban: a bizonyítékok a kész kódról készülnek.
