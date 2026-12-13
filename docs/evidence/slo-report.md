# SLI-pillanatkep

> **Generalt bizonyitek.** Ezt a fajlt a `slo-report.sh` szkript irta.
> Ujrajatszas: `make slo-report`

Keszult: 2026-12-14T00:40:09+01:00
Kornyezet: `dev`  ·  Prometheus: `http://prometheus.localhost:8080`

| SLI | mert ertek | SLO cel | allapot |
|---|---|---|---|
| Elerhetoseg (7 nap) | `1.0000` | 0.9900 | rendben |
| Kesleltetes (7 nap) | `0.9998` | 0.9500 | rendben |
| Feldolgozasi frissesseg | `nincs adat` | 0.9500 | - |
| Budzsefogyas (1 ora) | `nincs adat` | < 14.4 | - |

A megorzes 7 nap, ezert a 30 napos SLO-ablak helyett 7 napot kerdezunk.
A korlat indoklasa: [docs/slo.md](../slo.md).
