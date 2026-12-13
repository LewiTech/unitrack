# ADR-0006 — Prometheus, Grafana, Loki és három SLI

## Helyzet

Kell metrika, napló, egy műszerfal és SLI/SLO. A nehéz rész nem a telepítés,
hanem **mit érdemes mérni**.

## Döntés

- **Metrika**: `prometheus-client` az alkalmazásban, `kube-prometheus-stack`
  a klaszterben, ServiceMonitorral.
- **Napló**: `structlog`, **JSON**, `request_id`-val; a kiolvasás Lokival,
  Grafanában.
- **Műszerfal**: egy darab, a `observability/grafana/dashboards/unitrack-slo.json`.
- **Három SLI**, mert három különböző dolog tud elromlani:

| SLI | Cél | Miért ez |
|---|---|---|
| elérhetőség | 99% / 30 nap | a kérések nem hibáznak |
| késés | 95% < 200 ms / 30 nap | a kérések nem lassúak |
| feldolgozási frissesség | 95% < 60 s / 7 nap | **a worker nem áll le csendben** |

A harmadik a lényeges. Az első kettő zöld maradna akkor is, ha a worker
teljesen leáll: a HTTP-kérések továbbra is gyorsan `pending`-et adnának.

## Riasztás: többablakos égési sebesség

Nem nyers hibaarányra riasztunk, hanem **égési sebességre** (burn rate), két
ablakban: gyors (14.4×, 1 óra) és lassú (6×, 6 óra). Ez a Google SRE-könyv
ajánlása. A nyers küszöb vagy éjjel riaszt feleslegesen, vagy elkési a lassú
elfolyást.

## Egy forrás, három fogyasztó

A szabályok **egyetlen** fájlban vannak:
`deploy/helm/unitrack/files/alert-rules.yaml`. Ezt

1. a Helm beágyazza a `PrometheusRule`-ba,
2. a `promtool check` és a `promtool test` ellenőrzi a CI-ban,
3. a `make check` (`slo`) összeveti a chart értékeivel és a `/api/v1/slo`
   végponttal.

Ha a három szám elcsúszik, a CI elhasal. Egy SLO, amit három helyen kell kézzel
egyben tartani, előbb-utóbb elcsúszik.

## Mit adtunk fel

A szórvány (tracing) kimaradt. Egy monolitban, ahol a kérés két folyamaton megy
át, a `request_id` a naplóban ugyanazt a kérdést válaszolja meg, sokkal
kevesebb mozgó alkatrésszel.
