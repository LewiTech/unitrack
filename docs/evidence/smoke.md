# Fustteszt

Keszult: 2026-12-13T20:01:21+01:00
Cel: `http://localhost:8000`

| | |
|---|---|
| sikeres ellenorzes | 22 |
| hiba | 0 |
| jegyzet vegallapota | `ready` |

## Lepesek

```
  [ok]   liveness  (/healthz) (200)
  [ok]   readiness (/readyz) (200)
  [ok]   metrikak  (/metrics) (200)
  [ok]   a sajat metrikak megjelennek
  [ok]   belepesi oldal (200)
  [ok]   HTML atiranyitas a loginra (303)
  [ok]   API 401-et ad (401)
  [ok]   az API hibaja problem+json
  [ok]   ideiglenes belepesi jelszo beallitva
  [ok]   POST /login (303)
  [ok]   belepve: a fooldal betolt (200)
  [ok]   szemeszter letrehozasa (303)
  [ok]   szemeszter: 2074/75/1 (01a270c7...)
  [ok]   tantargy letrehozasa (HTMX) (201)
  [ok]   tantargy: FT-200119 (01a270c7...)
  [ok]   a kreditosszeg out-of-band frissul
  [ok]   ugyanaz a kod ujra -> 409 (409)
  [ok]   a hiba HTML-toredekkent jon vissza
  [ok]   jegyzet feltoltese (HTMX) (201)
  [ok]   jegyzet: 01a270c7... (allapot: pending)
  [ok]   a worker feldolgozta: ready
  [ok]   a pollozas onmagat allitotta le
```

A 3. felhasznaloi folyamatot (hiba es helyreallas) a `make chaos` bizonyitja.
