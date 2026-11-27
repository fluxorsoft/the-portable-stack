# The labs in a few commands. Run "make" for the list.
#
#   make up        the whole stack on your laptop (scripts/up.sh)
#   make data      the invented data, loaded into PostgreSQL, then dbt builds silver and gold
#   make train     the training pipeline on Kubeflow Pipelines
#   make promote VERSION=v1 APPROVED_BY="Your Name"
#   make serve     the champion on KServe
#   make call      200 calls to the served model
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
KUBECTL       ?= kubectl --context kind-$(CLUSTER_NAME)
export CLUSTER_NAME KFP_UI_PORT REGISTRY_PORT MODEL_PORT

ifeq ($(TOOLBOX),1)
  # The toolbox is on the kind Docker network: it reaches the database by name, and the cluster through the
  # NodePort services on the kind node (k8s/access/nodeports.yaml). No port-forward needed.
  RUN      := docker compose --profile tools run --rm -T toolbox
  PY       := $(RUN) python
  DBT      := docker compose --profile tools run --rm -T -w /work/dbt toolbox dbt
  KFP_HOST ?= http://$(CLUSTER_NAME)-control-plane:30080
  REGISTRY ?= http://$(CLUSTER_NAME)-control-plane:30081
  MODEL    ?= http://$(CLUSTER_NAME)-control-plane:30082
else ifeq ($(KIND_INTERNAL),1)
  # Inside the runner container (docker/runner.Dockerfile; see "Windows and antivirus" in the README): Python and dbt
  # are installed in it, and it is on the kind Docker network, so it reaches the cluster like the toolbox does.
  PY       := python
  DBT      := cd dbt && dbt
  KFP_HOST ?= http://$(CLUSTER_NAME)-control-plane:30080
  REGISTRY ?= http://$(CLUSTER_NAME)-control-plane:30081
  MODEL    ?= http://$(CLUSTER_NAME)-control-plane:30082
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
endif

.PHONY: help check venv toolbox up down purge status forward unforward data train promote serve call lint

help:  ## this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

check:  ## check that every version pin matches versions.env
	bash scripts/check-pins.sh

venv:  ## make .venv with every Python package, pinned (Python 3.11)
	python -m venv .venv
	$(VENV_BIN)/python -m pip install -r requirements.txt -c constraints.txt

toolbox:  ## build the toolbox container instead of a venv (Python, dbt, psql)
	docker compose --profile tools build toolbox

up:  ## the whole stack: kind, PostgreSQL, KFP, Model Registry, cert-manager, KServe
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

train:  ## run the training pipeline on KFP and wait for it (contract, train, evaluate, gate, register)
	$(PY) pipelines/training_pipeline.py --run --wait --host $(KFP_HOST)

promote:  ## make a version champion: make promote VERSION=v1 APPROVED_BY="Your Name" [REASON="..."]
	@[ -n "$(VERSION)" ] || { echo 'Say which version: make promote VERSION=v1 APPROVED_BY="Your Name"'; exit 1; }
	@[ -n "$(APPROVED_BY)" ] || { echo 'Say who approves it: APPROVED_BY="Your Name"'; exit 1; }
	$(PY) deploy/promote.py --registry $(REGISTRY) --version "$(VERSION)" --approved-by "$(APPROVED_BY)" \
		--reason "$(REASON)"

serve:  ## serve the champion on KServe and wait until it is ready [CANARY=v2 PERCENT=10]
	$(PY) deploy/serve.py --registry $(REGISTRY) $(if $(CANARY),--canary $(CANARY) --percent $(or $(PERCENT),10)) \
		| $(KUBECTL) apply -f -
	$(KUBECTL) -n gift-serving wait inferenceservice/gift-lapse-risk --for=condition=Ready --timeout=10m

call:  ## score customers with the served model and time each call [CUSTOMERS=200]
	$(PY) tools/call_model.py --customers $(CUSTOMERS) --model $(MODEL) --registry $(REGISTRY)

lint:  ## check the Python code with ruff
	$(PY) -m ruff check .
