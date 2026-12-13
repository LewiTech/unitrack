# Terhelésvizsgálat

> **Generált bizonyíték.** Ezt a fájlt a `scripts/load-test.sh` írta.
> Újrajátszás: `make load-test` (vagy `STAGE=stress make load-test`)

| | |
|---|---|
| Futtatás ideje | 2026-12-13 23:39:24 UTC |
| Profil | `normal` — 5 → 10 virtuális felhasználó, 4 perc — a vállalt szolgáltatási szintet itt kell tartani |
| Cél | `http://unitrack.dev.localhost:8080` |
| k6 kilépési kód | 99 (küszöb nem teljesült) |

## Eredmény az SLO-khoz mérve

A küszöbök nem önkényesek: szó szerint a `docs/slo.md`-ben vállalt
szolgáltatási szintek.

| Mérés | Érték | SLO küszöb | Eredmény |
|---|---:|---:|---|
| Kérések száma | 15868 | — | — |
| Elérhetőség | 100.00% | ≥ 99,00% | teljesül |
| Olvasás p95 | 27 ms | < 200 ms | teljesül |
| Írás p95 | 0 ms | < 500 ms | NEM teljesül |
| HTTP p95 (összes) | 27 ms | — | — |
| Hibaarány | 50.00% | < 1,00% | NEM teljesül |
| SLO-sértések | 0 | < 10 | NEM teljesül |

## Amit ez bizonyít

* A rendszer a megadott terhelésnél **betartja** a vállalt szolgáltatási szintet.
* A küszöbök a k6-ban vannak kódolva, ezért a teszt **elbukik**, ha nem tartja.

## Amit nem bizonyít

* Nem mér valós felhasználói mintát: a profil szintetikus.
* A `normal` profil egy fejlesztői gépen futó k3d klaszteren mér, aminek a
  kapacitása nem hasonlítható össze egy éles telepítéssel.

A nyers k6 kimenet: `load/results/run.log`, a gépi összefoglaló:
`load/results/summary.json`.
