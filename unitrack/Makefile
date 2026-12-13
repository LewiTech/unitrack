# =============================================================================
#  UniTrack
#
#  `make help` megmutatja, mit lehet tenni. A celok neve a mukodest irja le,
#  nem az eszkozt. Minden cel idempotens.
# =============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE ?= docker compose
PY      ?= .venv/bin/python
API     ?= http://localhost:8000
TOFU    ?= infra/tofu

.PHONY: help bootstrap up down restart logs ps migrate seed smoke shell db-shell \
        hash-password user api-token pin-images test-db test test-unit test-integration cov \
        lint format typecheck check security sbom verify tools-check \
        secrets-init secrets-apply cluster-up cluster-down deploy-dev deploy-prod \
        rollback dashboards slo-report load-test chaos backup restore \
        idempotency-check observability-open clean clean-all

help: ## Elerheto celok
	@echo "UniTrack - make celok:"
	@echo
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'
	@echo
	@echo "Eloszor:  make bootstrap && make up && make smoke"

# --------------------------------------------------------------------------- #
#  1. Helyi kornyezet (Docker Compose)
# --------------------------------------------------------------------------- #
bootstrap: ## .env letrehozasa es a fejlesztoi kornyezet felallitasa
	@./scripts/bootstrap.sh

up: ## A teljes stack inditasa (api, worker, postgres, redis, objektumtar)
	@test -f .env || { echo "Nincs .env fajl. Futtasd eloszor: make bootstrap"; exit 1; }
	@# Ha ez a fajl hianyzik, a Docker KONYVTARAT hoz letre a helyere, es az
	@# objektumtar erthetetlen hibaval hasal el. Inkabb elore szolunk.
	@test -f .local/s3.json || { 	  echo "Hianyzik a .local/s3.json (az objektumtar konfiguracioja)."; 	  echo "Futtasd: make bootstrap"; exit 1; }
	$(COMPOSE) up -d --build
	@echo "Varakozas a keszenletre..."
	@for i in $$(seq 1 60); do \
	  curl -fsS $(API)/readyz >/dev/null 2>&1 && break || sleep 2; \
	done
	@curl -fsS $(API)/readyz | $(PY) -m json.tool 2>/dev/null || echo "FIGYELEM: a /readyz nem valaszolt"
	@# A belepesi fiok az ADATBAZISBAN van, nem a .env-ben: a hash-bol itt lesz
	@# felhasznalo. Idempotens - letezo fiokot frissit.
	@# A hasht KOZVETLENUL adjuk at (`exec -e`), mert a compose a benne levo
	@# $$ jeleket valtozonak venne es a hash hasznalhatatlanra torzulna.
	@HASH=$$(grep -m1 '^UNITRACK_OWNER_PASSWORD_HASH=' .env 2>/dev/null | cut -d= -f2-); \
	case "$$HASH" in \
	  '$$argon2'*) \
	    $(COMPOSE) exec -T -e UNITRACK_OWNER_PASSWORD_HASH="$$HASH" api \
	      python -m app.cli bootstrap-user >/dev/null 2>&1 \
	      && echo "Belepes: $$(grep -m1 '^UNITRACK_OWNER_EMAIL=' .env | cut -d= -f2-)  (a jelszot a make bootstrap irta ki)" \
	      || echo "FIGYELEM: a felhasznalo nem jott letre. Futtasd: make user PASSWORD=sajatjelszo" ;; \
	  *) echo "Meg nincs belepesi jelszo. Futtasd:  make user PASSWORD=sajatjelszo" ;; \
	esac
	@echo "Az alkalmazas: $(API)"

down: ## Leallitas (az adatok megmaradnak)
	$(COMPOSE) down

restart: ## Az alkalmazas ujrainditasa
	$(COMPOSE) restart api worker

logs: ## Naplok kovetese
	$(COMPOSE) logs -f --tail=100 api worker

ps: ## Szolgaltatasok allapota
	$(COMPOSE) ps

migrate: ## Adatbazis-sema a legfrissebb valtozatra
	$(COMPOSE) run --rm migrate

seed: ## Minta adatok betoltese (idempotens)
	$(COMPOSE) exec -T api python -m app.cli seed

shell: ## Python shell az app kornyezeteben
	$(COMPOSE) exec api python

db-shell: ## psql az adatbazison
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-unitrack} -d $${POSTGRES_DB:-unitrack}

hash-password: ## Argon2 hash (make hash-password PASSWORD=...)
	@test -n "$(PASSWORD)" || (echo "Hasznalat: make hash-password PASSWORD=sajatjelszo"; exit 1)
	@$(PY) -m app.cli hash-password '$(PASSWORD)'

user: ## Belepesi fiok letrehozasa vagy jelszavanak valtoztatasa (PASSWORD=...)
	@test -n "$(PASSWORD)" || (echo "Hasznalat: make user PASSWORD=sajatjelszo"; exit 1)
	@$(COMPOSE) exec -T api python -m app.cli bootstrap-user --password '$(PASSWORD)'
	@echo "Belepes: $$(grep '^UNITRACK_OWNER_EMAIL=' .env | cut -d= -f2-) / $(PASSWORD)"

api-token: ## API-kulcs keszitese a REST felulethez
	@./scripts/api-token.sh

pin-images: ## A harmadik felu image-ek rogzitese digestre (.env)
	@./scripts/pin-images.sh

# --------------------------------------------------------------------------- #
#  2. Ellenorzesek
# --------------------------------------------------------------------------- #
test: test-unit test-integration ## Minden teszt

test-unit: ## Egysegtesztek (kulso szolgaltatas nelkul)
	$(PY) -m pytest tests/unit -q

test-integration: ## Integracios tesztek a futo compose-verem ellen
	@# A tesztek sajat adatbazist kapnak (<adatbazis>_test), a jelszot pedig a
	@# .env-bol - a beegetett alapertelmezes csak kezzel beallitott Postgresre jo.
	UNITRACK_TEST_DATABASE_URL="$$(./scripts/test-db.sh)" $(PY) -m pytest tests/integration -q

test-db: ## A teszt-adatbazis elokeszitese es az URL kiirasa
	@./scripts/test-db.sh

cov: ## Tesztek lefedettseggel
	UNITRACK_TEST_DATABASE_URL="$$(./scripts/test-db.sh)" $(PY) -m pytest tests/unit tests/integration \
	  --cov=app --cov-report=term-missing --cov-report=xml

lint: ## ruff + mypy (+ helm lint, tofu fmt, ha telepitve van)
	$(PY) -m ruff check app tests scripts
	$(PY) -m ruff format --check app tests scripts
	$(PY) -m mypy app
	@command -v helm >/dev/null && helm lint deploy/helm/unitrack || echo "(helm nincs telepitve, kihagyva)"
	@command -v tofu >/dev/null && tofu -chdir=$(TOFU) fmt -check || echo "(tofu nincs telepitve, kihagyva)"
	@command -v ansible-lint >/dev/null \
	  && ansible-lint infra/ansible/site.yml --format=pep8 \
	  || echo "(ansible-lint nincs telepitve, kihagyva - a CI futtatja)"
	@command -v promtool >/dev/null \
	  && promtool check rules deploy/helm/unitrack/files/alert-rules.yaml \
	  && promtool test rules observability/prometheus/tests/*.yml \
	  || echo "(promtool nincs telepitve, kihagyva - a CI futtatja)"

format: ## Kod formazasa (Python + OpenTofu igazitas)
	$(PY) -m ruff check --fix app tests scripts
	$(PY) -m ruff format app tests scripts
	$(PY) scripts/hcl_align.py
	@command -v tofu >/dev/null && tofu -chdir=$(TOFU) fmt || true

typecheck: ## Csak tipusellenorzes
	$(PY) -m mypy app

check: ## Statikus ellenorzesek: template, helm, tofu, kornyezetek, SLO
	$(PY) scripts/check.py

security: ## Trivy + gitleaks + SBOM helyben
	@./scripts/security-scan.sh

sbom: ## SBOM eloallitasa (SPDX + CycloneDX)
	@./scripts/sbom.sh

verify: ## Teljes ellenorzes tiszta klonbol (ezt futtatja a javito is)
	@./scripts/verify-clean-clone.sh

smoke: ## Fustteszt: bejelentkezes + az 1-2. folyamat a futo rendszeren
	@./scripts/smoke.sh

# --------------------------------------------------------------------------- #
#  3. Kubernetes, GitOps, IaC
# --------------------------------------------------------------------------- #
tools-check: ## Mely eszkozok vannak telepitve
	@./scripts/tools-check.sh

secrets-init: ## Titkok eloallitasa helyben, age kulccsal (NEM kerul a Gitbe)
	@./scripts/secrets-init.sh

secrets-apply: ## A titkok betoltese a klaszterbe
	@./scripts/secrets-apply.sh

cluster-up: ## k3d klaszter + namespace-ek + Argo CD (OpenTofu)
	@./scripts/cluster-up.sh

cluster-down: ## A klaszter elbontasa
	tofu -chdir=$(TOFU) destroy -auto-approve

deploy-dev: ## Argo CD szinkronizalas a dev kornyezetre
	@./scripts/deploy.sh dev

deploy-prod: ## Kiadas a prod kornyezetre (kezi jovahagyas)
	@./scripts/deploy.sh prod

rollback: ## Visszaallitas (ENV=dev|prod, REV=n) -> docs/evidence/rollback.md
	@./scripts/rollback.sh $${ENV:-dev} $${REV:-}

idempotency-check: ## Az Ansible masodik futasa changed=0 -> docs/evidence/
	@./scripts/idempotency-check.sh

# --------------------------------------------------------------------------- #
#  4. Megfigyelhetoseg es megbizhatosag
# --------------------------------------------------------------------------- #
dashboards: ## A Grafana-muszerfal ConfigMap ujragenaralasa
	$(PY) scripts/build_dashboards.py

observability-open: ## Grafana / Prometheus / Argo CD megnyitasa
	@./scripts/observability-open.sh

slo-report: ## Az SLI-k aktualis allasa -> docs/evidence/slo-report.md
	@./scripts/slo-report.sh

load-test: ## k6 terhelesvizsgalat SLO-kuszobokkel -> docs/evidence/
	@./scripts/load-test.sh

chaos: ## Negy hibaforgatokonyv es a helyreallas -> docs/evidence/chaos-*.md
	@./scripts/chaos/run-all.sh

backup: ## Postgres + objektumtar mentes
	@./scripts/backup.sh

restore: ## Visszaallitas mentesbol (FILE=...) -> docs/evidence/dr-drill.md
	@./scripts/restore.sh $${FILE}

# --------------------------------------------------------------------------- #
#  5. Tisztitas
# --------------------------------------------------------------------------- #
clean: ## Atmeneti fajlok torlese
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml \
	       sbom-*.json trivy-*.json *.sarif
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

clean-all: clean ## Tisztitas az adatokkal egyutt (VISSZAFORDITHATATLAN)
	$(COMPOSE) down -v
