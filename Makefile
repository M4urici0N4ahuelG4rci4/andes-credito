# Atajos. Cargá variables con: set -a; . ./.env; set +a
PY ?= .venv/bin/python
export PYTHONPATH := src:.

.PHONY: install lint test test-fast seed live api extract dashboard bundle-validate deploy-dev genie genie-eval

install:            ## entorno local
	uv venv && uv pip install -e '.[dev,generators,api]'

lint:
	$(PY) -m ruff check .

test:               ## todos los tests (Spark local + Postgres)
	$(PY) -m pytest -q

test-fast:          ## sin Spark ni Postgres
	$(PY) -m pytest -q -m "not spark and not integration"

seed:               ## historia completa de la empresa (borra y recrea)
	$(PY) -m generators.run_all seed --reset

live:               ## la empresa "viva" (tick cada 5 minutos)
	$(PY) -m generators.run_all live --interval 300

api:
	$(PY) -m uvicorn source_apis.app.main:app --reload --port 8000

extract:            ## extractores en local (escriben en ./data/landing)
	$(PY) src/jobs/extract_core.py --landing-root $(LANDING_TARGET)
	$(PY) src/jobs/extract_collections.py --landing-root $(LANDING_TARGET)

dashboard:
	$(PY) scripts/build_dashboard.py

bundle-validate:
	databricks bundle validate -t dev --var warehouse_id=$(DATABRICKS_WAREHOUSE_ID)

deploy-dev:
	databricks bundle deploy -t dev --var warehouse_id=$(DATABRICKS_WAREHOUSE_ID)

genie:
	$(PY) scripts/deploy_genie.py --catalog andes_credito_dev --warehouse-id $(DATABRICKS_WAREHOUSE_ID)

genie-eval:
	$(PY) scripts/genie_eval.py --catalog andes_credito_dev --warehouse-id $(DATABRICKS_WAREHOUSE_ID)

diagrams:           ## diagramas Excalidraw → docs/arquitectura (SVG + PNG)
	$(PY) scripts/diagrams/build.py && npm install --no-save && node scripts/render/render_excalidraw.js

analysis:           ## SQL del pipeline con Spark local → docs/capturas/11-analisis-local.png
	$(PY) scripts/local_lakehouse.py
