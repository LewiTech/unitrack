# Reprodukálhatóság tiszta környezetben

> **Generált bizonyíték.** Ezt a fájlt a `scripts/verify-clean-clone.sh` írta.
> Újrajátszás: `make verify`

A beadás **kötelező feltétele**, hogy a projekt tiszta környezetben
reprodukálható legyen. A szkript ezért friss klónt készít egy ideiglenes
könyvtárba, és ott futtatja a teljes indulási utat — így kiderül, ha
valami csak a fejlesztői gépen lévő, nem commitolt fájl miatt működik.

| | |
|---|---|
| Futtatás ideje | 2026-12-13 19:31:42 UTC |
| Commit | `86f88da` |
| Verziókezelt fájlok | 203 |
| Ellenőrzések | 8 rendben, 0 hibás |

## Eljárás és eredmény

```

=== 1/6  Friss klon ===
klon: /tmp/unitrack-verify-lT8Ej1/unitrack
commit: 86f88da
verziokezelt fajlok: 203

=== 2/6  Nincs valodi titok a repoban ===
[ok]   a .env nincs verziokezelve
[ok]   nincs gyanus, kemenyen beirt titok

=== 3/6  Kornyezet elokeszitese (make bootstrap) ===
[ok]   make bootstrap
[ok]   a .env letrejott
[ok]   a .local/s3.json letrejott
       elkulonitve: projekt=unitrack-verify-711857, api port=18000

=== 4/6  Statikus ellenorzok ===
[ok]   scripts/check.py (template, helm, tofu, kornyezetek, SLO)

=== 5/6  A teljes stack inditasa (make up) ===
[ok]   make up

=== 6/6  Fustteszt ===
[ok]   make smoke
       22 ellenorzes rendben
```
