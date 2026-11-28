# The labs in a few commands. Run "make" for the list.
#
#   make up        the whole stack on your laptop (scripts/up.sh)
#   make data      the invented data, loaded into PostgreSQL, then dbt builds silver and gold
#   make train     the training pipeline on Kubeflow Pipelines
#   make promote VERSION=v1 APPROVED_BY="Your Name"
#   make serve     the champion on KServe
#   make call      200 calls to the served model
#   make explain, score, canary-report, drift, retrain-schedule, review, lineage, backup, cost: Chapters 14 to 24
#   make down      take it all down (the data stays; make purge deletes it)
#
# Python runs from your venv (.venv), or from the toolbox container with TOOLBOX=1, for example: make data TOOLBOX=1
# On Windows, run make from Git Bash (see the README for how to install make, or run the commands without it).

SHELL := bash
.DEFAULT_GOAL := help

CLUSTER_NAME  ?= gift-kfp
KFP_UI_PORT   ?= 8080
REGISTRY_PORT ?= 8081
MODEL_PORT    ?= 8082
CUSTOMERS     ?= 200
REASON        ?= reviewed the test results in the KFP UI
PYTHON        ?= python
# TARGET=k3s: the stack on a Linux server with k3s and PostgreSQL from apt (Chapter 25; README, On a server: k3s)
TARGET        ?= kind
ifeq ($(TARGET),k3s)
  KUBECTL     ?= kubectl --kubeconfig $(or $(K3S_KUBECONFIG),$(HOME)/.kube/config)
  GIFT_PG_HOST ?= 127.0.0.1
  GIFT_PG_PORT ?= 5432
  export GIFT_PG_HOST GIFT_PG_PORT
else
  KUBECTL     ?= kubectl --context kind-$(CLUSTER_NAME)
endif
export CLUSTER_NAME KFP_UI_PORT REGISTRY_PORT MODEL_PORT TARGET

ifeq ($(TOOLBOX),1)
  # The toolbox is on the kind Docker network: it reaches the database by name, and the cluster through the
  # NodePort services on the kind node (k8s/access/nodeports.yaml). No port-forward needed.
  RUN      := docker compose --profile tools run --rm -T toolbox
  PY       := $(RUN) python
  DBT      := docker compose --profile tools run --rm -T -w /work/dbt toolbox dbt
  KFP_HOST ?= http://$(CLUSTER_NAME)-control-plane:30080
  REGISTRY ?= http://$(CLUSTER_NAME)-control-plane:30081
  MODEL    ?= http://$(CLUSTER_NAME)-control-plane:30082
  SPLIT    ?= http://$(CLUSTER_NAME)-control-plane:30083
else ifeq ($(KIND_INTERNAL),1)
  # Inside the runner container (docker/runner.Dockerfile; see "Windows and antivirus" in the README): Python and dbt
  # are installed in it, and it is on the kind Docker network, so it reaches the cluster like the toolbox does.
  PY       := python
  DBT      := cd dbt && dbt
  KFP_HOST ?= http://$(CLUSTER_NAME)-control-plane:30080
  REGISTRY ?= http://$(CLUSTER_NAME)-control-plane:30081
  MODEL    ?= http://$(CLUSTER_NAME)-control-plane:30082
  SPLIT    ?= http://$(CLUSTER_NAME)-control-plane:30083
else ifeq ($(TARGET),k3s)
  # On the server itself: the NodePort services (k8s/access/nodeports.yaml) are on the server, so no port-forward.
  VENV_BIN := .venv/bin
  PY       := $(VENV_BIN)/python
  DBT      := cd dbt && ../$(VENV_BIN)/dbt
  KFP_HOST ?= http://127.0.0.1:30080
  REGISTRY ?= http://127.0.0.1:30081
  MODEL    ?= http://127.0.0.1:30082
  SPLIT    ?= http://127.0.0.1:30083
else
  ifeq ($(OS),Windows_NT)
    VENV_BIN := .venv/Scripts
  else
    VENV_BIN := .venv/bin
  endif
  PY       := $(VENV_BIN)/python
  DBT      := cd dbt && ../$(VENV_BIN)/dbt
  # 127.0.0.1, not localhost: the fixed ports (ACCESS=nodeport) listen on 127.0.0.1 only, and on Windows a call to
  # localhost tries ::1 first and waits about 2 seconds for each refusal before it falls back.
  KFP_HOST ?= http://127.0.0.1:$(KFP_UI_PORT)
  REGISTRY ?= http://127.0.0.1:$(REGISTRY_PORT)
  MODEL    ?= http://127.0.0.1:$(MODEL_PORT)
  # the Chapter 20 split router: kubectl -n gift-serving port-forward svc/gift-lapse-risk-split 8083:80
  SPLIT    ?= http://127.0.0.1:8083
endif

.PHONY: help check venv toolbox up down purge status forward unforward data train promote serve call lint \
	explain score canary-report drift drift-broken drift-schedule retrain-schedule review lineage backup cost \
	upgrades

help:  ## this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-17s %s\n", $$1, $$2}'

check:  ## check that every version pin matches versions.env
	bash scripts/check-pins.sh

venv:  ## make .venv with every Python package, pinned (Python 3.11)
	$(PYTHON) -m venv .venv
	$(VENV_BIN)/python -m pip install -r requirements.txt -c constraints.txt

toolbox:  ## build the toolbox container instead of a venv (Python, dbt, psql)
	docker compose --profile tools build toolbox

up:  ## the whole stack: kind, PostgreSQL, KFP, Model Registry, cert-manager, KServe (TARGET=k3s: a server)
	bash scripts/up.sh

down:  ## delete the cluster and stop PostgreSQL (the data is kept)
	bash scripts/down.sh

purge:  ## the same as down, and delete the data too
	bash scripts/down.sh --purge

status:  ## what is running
	bash scripts/status.sh

forward:  ## start the port-forwards to the KFP UI, the registry and the model
	bash scripts/forward.sh

unforward:  ## stop them
	bash scripts/forward.sh --stop

data:  ## generate the data, load bronze, then dbt builds and tests silver and gold
	$(PY) data/generate.py
	$(PY) data/load_bronze.py
	$(DBT) build --profiles-dir .

train:  ## run the training pipeline and wait [MAX_DEPTH=6 LEARNING_RATE=0.1 MARGIN=0.005 UNTIL=latest CACHE=1]
	$(PY) pipelines/training_pipeline.py --run --wait --host $(KFP_HOST) $(if $(MAX_DEPTH),--max-depth $(MAX_DEPTH)) \
		$(if $(LEARNING_RATE),--learning-rate $(LEARNING_RATE)) $(if $(MARGIN),--margin $(MARGIN)) \
		$(if $(UNTIL),--until $(UNTIL)) $(if $(CACHE),--cache)

promote:  ## make a version champion: make promote VERSION=v1 APPROVED_BY="Your Name" [REASON="..."]
	@[ -n "$(VERSION)" ] || { echo 'Say which version: make promote VERSION=v1 APPROVED_BY="Your Name"'; exit 1; }
	@[ -n "$(APPROVED_BY)" ] || { echo 'Say who approves it: APPROVED_BY="Your Name"'; exit 1; }
	$(PY) deploy/promote.py --registry $(REGISTRY) --version "$(VERSION)" --approved-by "$(APPROVED_BY)" \
		--reason "$(REASON)"

serve:  ## serve the champion on KServe; CANARY=v5 PERCENT=10 adds a challenger and a split router
	$(PY) deploy/serve.py --registry $(REGISTRY) $(if $(CANARY),--canary $(CANARY) --percent $(or $(PERCENT),10)) \
		| $(KUBECTL) apply -f -
	$(if $(CANARY),,$(KUBECTL) -n gift-serving delete inferenceservice,deployment,service,configmap \
		-l gift/part=canary --ignore-not-found)
	$(KUBECTL) -n gift-serving wait inferenceservice --all --for=condition=Ready --timeout=10m
	$(if $(CANARY),$(KUBECTL) -n gift-serving rollout status deployment/gift-lapse-risk-split --timeout=5m)

call:  ## score customers with the served model and time each call [CUSTOMERS=200]
	$(PY) tools/call_model.py --customers $(CUSTOMERS) --model $(MODEL) --registry $(REGISTRY)

lint:  ## check the Python code with ruff
	$(PY) -m ruff check .

explain:  ## Chapter 14: what drives the champion, one customer's reasons, AUC by country and tier
	$(PY) labs/ch14/explain.py --registry $(REGISTRY) --kfp $(KFP_HOST)

score:  ## Chapter 17: the batch scoring pipeline writes this week's list to ml.weekly_at_risk
	$(PY) pipelines/scoring_pipeline.py --run --wait --host $(KFP_HOST)

canary-report:  ## Chapter 20: 500 calls while a canary is on, which version answered each, and the decision
	KUBECTL="$(KUBECTL)" $(PY) labs/ch20/canary_report.py --calls 500 --model $(SPLIT) --registry $(REGISTRY) \
		--kfp $(KFP_HOST)

drift:  ## Chapter 21: this week's inputs against the training weeks; writes ml.drift_reports
	$(PY) pipelines/drift_pipeline.py --run --wait --host $(KFP_HOST)

drift-broken:  ## Chapter 21: the same, with the six web inputs zeroed (broken tracking)
	$(PY) pipelines/drift_pipeline.py --run --wait --broken --host $(KFP_HOST)

drift-schedule:  ## Chapter 21: the drift pipeline as a weekly KFP recurring run, created paused
	$(PY) pipelines/drift_pipeline.py --schedule --host $(KFP_HOST)

retrain-schedule:  ## Chapter 22: weekly retraining on the newest complete week (until=latest), created paused
	$(PY) pipelines/training_pipeline.py --schedule --host $(KFP_HOST)

review:  ## Chapter 22: champion against the newest candidate, per tier [CANDIDATE=v6]
	KUBECTL="$(KUBECTL)" $(PY) deploy/review.py --registry $(REGISTRY) $(if $(CANDIDATE),--candidate $(CANDIDATE))

lineage:  ## Chapter 24: from the champion back to its run, its settings, its data and the SQL
	KUBECTL="$(KUBECTL)" $(PY) labs/ch24/lineage.py --registry $(REGISTRY) --kfp $(KFP_HOST)

backup:  ## Chapter 24: back up PostgreSQL and KFP's MySQL to .run/backups, then restore into scratch databases
	KUBECTL="$(KUBECTL)" bash labs/ch24/backup.sh

cost:  ## Chapter 24: what the stack uses on your laptop (docker stats)
	$(PY) labs/ch24/cost.py

upgrades:  ## Chapter 24: each pin in versions.env against the project's newest release (upgrades nothing)
	bash labs/ch24/upgrades.sh

