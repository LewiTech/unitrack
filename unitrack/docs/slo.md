# SLI, SLO és hibabüdzsé

## Három SLI

| SLI | Mit mér | SLO | Ablak | Hibabüdzsé |
|---|---|---|---|---|
| **elérhetőség** | a nem-5xx válaszok aránya | 99% | 30 nap | 1% ≈ 7,2 óra |
| **késés** | a 200 ms alatti kérések aránya | 95% | 30 nap | 5% |
| **feldolgozási frissesség** | a 60 s alatt feldolgozott jegyzetek aránya | 95% | 7 nap | 5% |

A harmadik a lényeges. **Az első kettő zöld maradna akkor is, ha a worker
teljesen leáll** — a HTTP-kérések továbbra is gyorsan `pending`-et adnának. A
felhasználó szempontjából viszont a rendszer nem működik: a jegyzetei nem
dolgozódnak fel. Ezért kell rá külön mutató.

## Honnan jönnek a számok

```promql
# elérhetőség
sum(rate(unitrack_http_requests_total{status_class!="5xx"}[5m]))
  / sum(rate(unitrack_http_requests_total[5m]))

# késés  (a 0,2 s pontosan hisztogram-határ, ezért nem kell interpolálni)
sum(rate(unitrack_http_request_duration_seconds_bucket{le="0.2"}[5m]))
  / sum(rate(unitrack_http_request_duration_seconds_count[5m]))

# feldolgozási frissesség
sum(rate(unitrack_note_processing_latency_seconds_bucket{le="60"}[30m]))
  / sum(rate(unitrack_note_processing_latency_seconds_count[30m]))
```

A hisztogram-határok közt **pontosan ott van a 0,2 s**, ahol az SLO küszöbe.
Interpolált kvantilisből számolt SLI félrevezető lenne.

## Riasztás: égési sebesség, nem nyers küszöb

Nem arra riasztunk, hogy "a hibaarány > 1%", hanem arra, hogy **milyen
sebességgel fogy a hibabüdzsé**:

| Riasztás | Égési sebesség | Ablak | Mit jelent |
|---|---|---|---|
| gyors | 14,4× | 1 óra + 5 min | 1 óra alatt a 30 napos büdzsé 2%-a |
| lassú | 6× | 6 óra + 30 min | 6 óra alatt a büdzsé 10%-a |

Mindkettő **két ablakot** néz (hosszú és rövid), hogy a már elmúlt hiba ne
riasztson tovább. Ez a Google SRE-könyv ajánlása.

A nyers küszöb két hibát követ el: éjjel riaszt egy pillanatnyi kiugrásra, és
elkési a lassú elfolyást, ami hetek alatt viszi el a büdzsét.

## Egy forrás, három fogyasztó

A szabályok **egyetlen** fájlban:
[`deploy/helm/unitrack/files/alert-rules.yaml`](../deploy/helm/unitrack/files/alert-rules.yaml)
— 11 rögzítő szabály és 10 riasztás.

```
alert-rules.yaml ──┬──► Helm: PrometheusRule (.Files.Get)
                   ├──► CI: promtool check + promtool test (7 blokk, 11 eset)
                   └──► make check (slo): egyezik-e a charttal és a /slo-val
```

Ha a három szám elcsúszik, **a CI elhasal**. Egy SLO, amit három helyen kell
kézzel egyben tartani, előbb-utóbb elcsúszik.

## Hol látszik

| Hol | Mit mutat |
|---|---|
| Grafana → *UniTrack SLO* | a három SLI, a hibabüdzsé, az égési sebesség, a sorhossz |
| `GET /api/v1/slo` | a célok gépi formában (ezt veti össze a `make check`) |
| `make slo-report` | pillanatkép fájlba: `docs/evidence/slo-report.md` |

## Mit tegyél, ha riaszt

A [runbook](runbook.md) szakaszonként: elérhetőség, késés, worker, GitHub.
