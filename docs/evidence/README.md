# Bizonyítékok

Ez a könyvtár **futtatás eredményét** gyűjti. A fájlokat szkriptek írják, nem kézzel készülnek, ezért nincsenek a repóban (a `.gitignore` kizárja őket a `README.md` kivételével).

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
