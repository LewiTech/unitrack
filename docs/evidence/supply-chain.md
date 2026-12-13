# Szoftverellátási lánc

> **Generált bizonyíték.** Ezt a fájlt a `scripts/security-scan.sh` írta.
> Újrajátszás: `make security`
> A **hiteles** forrás a CI: minden futásnál mind a négy kapu lefut,
> és az eredmények a GitHub Security fülön és a futás artifactjaiban vannak.

| | |
|---|---|
| Futtatás ideje | 2026-12-13 21:45:55 UTC |
| Kép | `unitrack:local` |

## Eredmény

```
[ok]   gitleaks: nincs szivargas a teljes history-ban
[ok]   a kep felepult: unitrack:local
[ok]   a kep nem-root felhasznalokent fut (uid: 10001:10001)
[info] kritikus serulekenyseg a kepben: 0
[ok]   nincs kritikus serulekenyseg
[kihagy] syft vagy docker nincs telepitve
```

## A lánc elemei és hol futnak

| Elem | Eszköz | Hol |
|---|---|---|
| titok-szivárgás a teljes history-ban | gitleaks | CI (`secrets` job) + itt |
| sérülékenység a képben | Trivy | CI (`image` job, SARIF a Security fülre) |
| sérülékenység a fájlrendszerben és a konfigurációban | Trivy | CI + itt |
| SBOM (SPDX + CycloneDX) | Syft | CI, artifactként és a képhez csatolva |
| aláírás | cosign keyless (OIDC) | `release.yml`, ellenőrzéssel együtt |
| titkok verziózása | SOPS + age | `deploy/secrets/`, visszafejtő kulcs nélkül |

## Az aláírás ellenőrzése bárhonnan

```bash
cosign verify \
  --certificate-identity-regexp '^https://github.com/LewiTech/unitrack/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  ghcr.io/lewitech/unitrack@sha256:<digest>
```

Nincs tárolt aláíró kulcs: a GitHub Actions OIDC tokenje az identitás,
és az aláírás a nyilvános átlátszósági naplóba (Rekor) kerül. Így nincs
mit ellopni, és az aláírás publikusan ellenőrizhető.
