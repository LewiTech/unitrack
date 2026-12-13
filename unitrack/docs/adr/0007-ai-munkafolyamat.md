# ADR-0007 — AI-támogatott munkafolyamat ellenőrzése

## Helyzet

A projekt AI-asszisztenssel készült. A követelmény nem azt kéri, hogy ez
titok legyen, hanem hogy **szakmailag ellenőrzött** legyen.

## Döntés

Az AI javaslatait három szűrőn vezetjük át, és egyik sem a véleményem:

1. **Futtatható bizonyíték.** Minden javaslat, ami kódot érint, tesztet vagy
   futtatást kap. 308 teszt, `mypy --strict`, ruff, és a `make check` öt
   statikus ellenőrzése.
2. **Kézi ellenőrzés a kritikus pontokon.** Ahol az AI olyat állított, amit a
   teszt nem fed le, azt `psql`-ben, `curl`-lel vagy a Prometheus-lekérdezésen
   közvetlenül ellenőriztem.
3. **A hiba dokumentálása.** Ahol az AI tévedett, az bekerült a
   `docs/ai-usage.md`-be, a tünettel és a javítással együtt.

## Következmény

A `docs/ai-usage.md` **nem reklám, hanem hibanapló.** Tizenhat olyan esetet
sorol, ahol az első javaslat hibás volt — köztük olyanokat, amiket csak
futtatás közben lehetett megtalálni (a Postgres magyar szótövezőjének
aszimmetriája, a nem monoton UUIDv7, az elhagyott enum típusok a migráció
visszavonása után).

Ez a bizonyíték arra, hogy a munkafolyamat **ellenőrzött**: egy hibanapló,
amiben nincs hiba, nem hibanapló.
