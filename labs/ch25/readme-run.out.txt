# Run 2, 28 November 2026: the README's k3s steps run exactly as written, by a new user (reader) on a server reset
# to plain Ubuntu 24.04. Each line: UTC time. '### |' lines are the block being run. Colour codes removed; kubectl's
# 'created/configured/serverside-applied' lines, apt's unpack lines and dbt's per-test lines left out.
02:49:38 ### /home/reader/blocks/step1.sh
02:49:38 ### | sudo apt-get update && sudo apt-get install -y postgresql-16 python3-venv make git ufw
02:49:38 ### | curl -sfL https://get.k3s.io | sudo INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
02:49:38 ### | mkdir -p ~/.kube && sudo install -o "$USER" -m 600 /etc/rancher/k3s/k3s.yaml ~/.kube/config
02:49:42 git is already the newest version (1:2.43.0-1ubuntu7.4).
02:49:42 ufw is already the newest version (0.36.2-6).
02:49:42 The following additional packages will be installed:
02:49:42   postgresql-client-16 postgresql-client-common postgresql-common
02:49:42 Suggested packages:
02:49:42   make-doc postgresql-doc-16
02:49:42 The following NEW packages will be installed:
02:49:42   make postgresql-16 postgresql-client-16 postgresql-client-common
02:49:42   postgresql-common python3-venv
02:49:42 0 upgraded, 6 newly installed, 0 to remove and 12 not upgraded.
02:49:44 
02:49:46 Creating new PostgreSQL cluster 16/main ...
02:49:46 /usr/lib/postgresql/16/bin/initdb -D /var/lib/postgresql/16/main --auth-local peer --auth-host scram-sha-256 --no-instructions
02:49:46 The files belonging to this database system will be owned by user "postgres".
02:49:46 This user must also own the server process.
02:49:46 
02:49:46 The database cluster will be initialized with locale "C.UTF-8".
02:49:46 The default database encoding has accordingly been set to "UTF8".
02:49:46 The default text search configuration will be set to "english".
02:49:46 
02:49:46 Data page checksums are disabled.
02:49:46 
02:49:46 fixing permissions on existing directory /var/lib/postgresql/16/main ... ok
02:49:46 creating subdirectories ... ok
02:49:46 selecting dynamic shared memory implementation ... posix
02:49:46 selecting default max_connections ... 100
02:49:46 selecting default shared_buffers ... 128MB
02:49:46 selecting default time zone ... Etc/UTC
02:49:47 creating configuration files ... ok
02:49:47 running bootstrap script ... ok
02:49:47 performing post-bootstrap initialization ... ok
02:49:47 syncing data to disk ... ok
02:49:53 
02:49:54 Running kernel seems to be up-to-date.
02:49:54 
02:49:54 No services need to be restarted.
02:49:54 
02:49:54 No containers need to be restarted.
02:49:54 
02:49:54 No user sessions are running outdated binaries.
02:49:54 
02:49:54 No VM guests are running outdated hypervisor (qemu) binaries on this host.
02:50:11 ### /home/reader/blocks/step1.sh: exit 0 after 33 seconds
02:50:11 ### /home/reader/blocks/step2.sh
02:50:11 ### | GIFT_PG_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=')
02:50:11 ### | echo "GIFT_PG_PASSWORD=$GIFT_PG_PASSWORD" > ~/.gift.env && chmod 600 ~/.gift.env
02:50:11 ### | sudo -u postgres psql -c "create role gift login createdb password '$GIFT_PG_PASSWORD'" -c "create database gift owner gift"
02:50:11 ### | NODE_IP=$(hostname -I | awk '{print $1}')
02:50:11 ### | printf "listen_addresses = 'localhost,%s'\ntimezone = 'UTC'\n" "$NODE_IP" | sudo tee /etc/postgresql/16/main/conf.d/gift.conf
02:50:11 ### | echo "host gift,model_registry gift 10.42.0.0/16 scram-sha-256" | sudo tee -a /etc/postgresql/16/main/pg_hba.conf
02:50:11 ### | sudo systemctl restart postgresql
02:50:11 CREATE ROLE
02:50:11 CREATE DATABASE
02:50:11 listen_addresses = 'localhost,10.60.0.2'
02:50:11 timezone = 'UTC'
02:50:11 host gift,model_registry gift 10.42.0.0/16 scram-sha-256
02:50:14 ### /home/reader/blocks/step2.sh: exit 0 after 3 seconds
02:50:14 ### /home/reader/blocks/step3.sh
02:50:14 ### | sudo ufw default deny incoming && sudo ufw allow 22/tcp
02:50:14 ### | sudo ufw allow from 10.42.0.0/16 && sudo ufw allow from 10.43.0.0/16
02:50:14 ### | sudo ufw --force enable
02:50:14 Default incoming policy changed to 'deny'
02:50:14 (be sure to update your rules accordingly)
02:50:14 Rules updated
02:50:14 Rules updated (v6)
02:50:14 Rules updated
02:50:14 Rules updated
02:50:15 Firewall is active and enabled on system startup
02:50:15 ### /home/reader/blocks/step3.sh: exit 0 after 1 seconds
02:50:15 ### waiting for step 4 (the archive, copied by scp)
02:50:15 ### step 4: tar -xzf tps.tar.gz
02:50:15 extracted
02:50:15 ### /home/reader/blocks/step5.sh
02:50:15 ### | cd the-portable-stack
02:50:15 ### | set -a; . ~/.gift.env; set +a              # the password, for the scripts and the cluster's secrets
02:50:15 ### | make venv PYTHON=python3                   # Ubuntu 24.04 has Python 3.12; the pinned packages install on it
02:50:15 ### | make up TARGET=k3s                         # 4 minutes 38 seconds on the test server; 66 seconds again
02:50:15 ### | make data TARGET=k3s                       # 5 minutes 22 seconds: 433,274 customer weeks in gold, PASS=37
02:50:15 ### | make train TARGET=k3s
02:50:15 ### | make promote TARGET=k3s VERSION=v1 APPROVED_BY="Your Name"
02:50:15 ### | make serve TARGET=k3s
02:50:15 ### | make call TARGET=k3s                       # median 2.7 ms, 95th percentile 3.1 ms on the server
02:50:15 python3 -m venv .venv
02:50:26 .venv/bin/python -m pip install -r requirements.txt -c constraints.txt
02:50:34   Installing build dependencies: started
02:50:36   Installing build dependencies: finished with status 'done'
02:50:36   Getting requirements to build wheel: started
02:50:37   Getting requirements to build wheel: finished with status 'done'
02:50:37   Preparing metadata (pyproject.toml): started
02:50:38   Preparing metadata (pyproject.toml): finished with status 'done'
02:50:46   Installing build dependencies: started
02:50:51   Installing build dependencies: finished with status 'done'
02:50:51   Getting requirements to build wheel: started
02:50:51   Getting requirements to build wheel: finished with status 'done'
02:50:51   Preparing metadata (pyproject.toml): started
02:50:52   Preparing metadata (pyproject.toml): finished with status 'done'
02:51:28 Successfully built dbt-core-experimental-parser kfp-server-api
02:51:30 Installing collected packages: text-unidecode, pytz, parsedatetime, leather, daff, zipp, websocket-client, urllib3, tzdata, typing-extensions, threadpoolctl, tabulate, sqlparse, sqlglot, six, ruff, rpds-py, rapidfuzz, pyyaml, pytimeparse, python-slugify, python-dotenv, pycparser, pyasn1, pyarrow, psycopg2-binary, psycopg-binary, protobuf, propcache, pathspec, packaging, orderly-set, oauthlib, numpy, networkx, nest-asyncio2, multidict, msgpack, more-itertools, MarkupSafe, lazy-importer, isodate, idna, google-crc32c, frozenlist, docstring-parser, dbt-extractor, dbt-core-experimental-parser, colorama, cloudpickle, click, charset_normalizer, certifi, Babel, attrs, annotated-types, aiohappyeyeballs, yarl, typing-inspection, scipy, requests, referencing, python-dateutil, pydantic-core, pyasn1-modules, psycopg, proto-plus, opentelemetry-api, mashumaro, kfp-pipeline-spec, joblib, jinja2, importlib-metadata, googleapis-common-protos, google-resumable-media, deepdiff, dbt-protos, click-option-group, cffi, aiosignal, agate, xgboost-cpu, snowplow-tracker, scikit-learn, requests-toolbelt, requests-oauthlib, pydantic, pandas, kfp-server-api, jsonschema-specifications, cryptography, aiohttp, jsonschema, google-auth, aiohttp-retry, model-registry, metricflow, kubernetes, google-api-core, dbt-common, google-cloud-core, dbt-adapters, google-cloud-storage, dbt-core, kfp, dbt-postgres, kfp-kubernetes
02:52:18 Successfully installed Babel-2.19.0 MarkupSafe-3.0.4 agate-1.9.1 aiohappyeyeballs-2.7.1 aiohttp-3.14.5 aiohttp-retry-2.9.1 aiosignal-1.4.0 annotated-types-0.8.0 attrs-26.1.0 certifi-2026.11.20 cffi-2.1.1 charset_normalizer-3.5.3 click-8.5.1 click-option-group-0.5.7 cloudpickle-3.1.3 colorama-0.4.6 cryptography-50.0.2 daff-1.4.2 dbt-adapters-1.24.6 dbt-common-1.39.0 dbt-core-1.12.6 dbt-core-experimental-parser-2.0.11 dbt-extractor-0.6.0 dbt-postgres-1.11.0 dbt-protos-1.0.615 deepdiff-8.6.2 docstring-parser-0.18.0 frozenlist-1.8.0 google-api-core-2.44.0 google-auth-2.63.1 google-cloud-core-2.8.0 google-cloud-storage-3.17.2 google-crc32c-1.9.0 google-resumable-media-2.11.0 googleapis-common-protos-1.76.0 idna-3.20 importlib-metadata-10.2.0 isodate-0.7.2 jinja2-3.1.6 joblib-1.6.0 jsonschema-4.26.0 jsonschema-specifications-2025.9.1 kfp-2.18.2 kfp-kubernetes-2.18.2 kfp-pipeline-spec-2.18.2 kfp-server-api-2.18.2 kubernetes-30.1.0 lazy-importer-0.1.0 leather-0.4.1 mashumaro-3.17 metricflow-0.214.0 model-registry-0.3.18 more-itertools-10.8.0 msgpack-1.2.4 multidict-7.2.1 nest-asyncio2-1.7.4 networkx-3.6.1 numpy-2.4.6 oauthlib-4.0.1 opentelemetry-api-1.45.2 orderly-set-5.5.0 packaging-26.4 pandas-2.2.3 parsedatetime-2.6 pathspec-1.0.4 propcache-0.5.4 proto-plus-1.29.0 protobuf-6.33.6 psycopg-3.3.9 psycopg-binary-3.3.9 psycopg2-binary-2.9.13 pyarrow-26.0.1 pyasn1-0.6.5 pyasn1-modules-0.4.2 pycparser-3.12 pydantic-2.14.4 pydantic-core-2.50.5 python-dateutil-2.9.0.post0 python-dotenv-1.2.4 python-slugify-9.2.0 pytimeparse-1.1.10 pytz-2026.6 pyyaml-6.0.4 rapidfuzz-3.14.6 referencing-0.37.0 requests-2.34.2 requests-oauthlib-2.0.0 requests-toolbelt-1.0.0 rpds-py-2026.9.1 ruff-0.17.6 scikit-learn-1.6.1 scipy-1.17.1 six-1.17.0 snowplow-tracker-1.1.0 sqlglot-30.35.0 sqlparse-0.6.1 tabulate-0.10.0 text-unidecode-1.3 threadpoolctl-3.8.0 typing-extensions-4.16.0 typing-inspection-0.4.5 tzdata-2026.6 urllib3-2.8.0 websocket-client-1.9.2 xgboost-cpu-2.1.4 yarl-1.25.1 zipp-4.1.2
02:52:21 bash scripts/up.sh
02:52:21 
02:52:21 ==> Checking the server (TARGET=k3s)
02:52:21     the server has 32088 MiB of memory (the labs need about 8 GB for Kubernetes and its pods)
02:52:21 
02:52:21 ==> 1/8 The k3s cluster (kubeconfig /home/reader/.kube/config)
02:52:21     NAME                                               STATUS   ROLES           AGE     VERSION        INTERNAL-IP   EXTERNAL-IP   OS-IMAGE             KERNEL-VERSION           CONTAINER-RUNTIME
02:52:21     onprem-server.europe-west2-a.c.pw-ebook.internal   Ready    control-plane   2m10s   v1.37.2+k3s1   10.60.0.2     <none>        Ubuntu 24.04.5 LTS   7.0.0-1018-gcp (amd64)   containerd://2.3.7-k3s1
02:52:21     NAME                   PROVISIONER             RECLAIMPOLICY   VOLUMEBINDINGMODE      ALLOWVOLUMEEXPANSION   AGE
02:52:21     local-path (default)   rancher.io/local-path   Delete          WaitForFirstConsumer   false                  2m8s
02:52:21 
02:52:21 ==> 2/8 PostgreSQL on the server (127.0.0.1:5432, outside Kubernetes)
02:52:21     PostgreSQL 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1) on x86_64-pc-linux-gnu, compiled by gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0, 64-bit
02:52:21 CREATE DATABASE
02:52:21     database model_registry: created (the Model Registry keeps its records in it)
02:52:22     pods reach it as gift-postgres:5432 (kubeflow), which points at 10.60.0.2:5432
02:52:22 
02:52:22 ==> 3/8 Kubeflow Pipelines 2.18.2 (standalone, with SeaweedFS as its artifact store)
02:52:28     manifests: github.com/kubeflow/pipelines at 2.18.2, in .run/manifests/kubeflow_pipelines-2.18.2/manifests/kustomize
02:52:30 customresourcedefinition.apiextensions.k8s.io/applications.app.k8s.io condition met
02:52:32     waiting for KFP to start (10 to 15 minutes the first time, while the images download)
02:54:35     cache-deployer-deployment                1/1
02:54:35     cache-server                             1/1
02:54:35     metadata-envoy-deployment                1/1
02:54:35     metadata-grpc-deployment                 1/1
02:54:35     metadata-writer                          1/1
02:54:35     ml-pipeline                              1/1
02:54:35     ml-pipeline-persistenceagent             1/1
02:54:35     ml-pipeline-scheduledworkflow            1/1
02:54:35     ml-pipeline-ui                           1/1
02:54:35     ml-pipeline-viewer-crd                   1/1
02:54:35     ml-pipeline-visualizationserver          1/1
02:54:35     mysql                                    1/1
02:54:35     seaweedfs                                1/1
02:54:35     workflow-controller                      1/1
02:54:35 
02:54:35 ==> 4/8 The Kubeflow Model Registry v0.3.18 (records in PostgreSQL, database model_registry)
02:54:38 Waiting for deployment "model-registry-deployment" rollout to finish: 0 of 1 updated replicas are available...
02:54:53 deployment "model-registry-deployment" successfully rolled out
02:54:53 
02:54:53 ==> 5/8 cert-manager v1.21.3
02:54:58 deployment.apps/cert-manager condition met
02:54:58 deployment.apps/cert-manager-cainjector condition met
02:55:04 deployment.apps/cert-manager-webhook condition met
02:55:04 
02:55:04 ==> 6/8 KServe v0.21.0 in Standard mode (plain Kubernetes deployments: no Knative, no Istio)
02:55:55 deployment.apps/kserve-controller-manager condition met
02:55:56 deployment.apps/kserve-localmodel-controller-manager condition met
02:55:56 deployment.apps/llmisvc-controller-manager condition met
02:55:59 configmap/inferenceservice-config patched
02:56:00 deployment.apps/kserve-controller-manager restarted
02:56:00 Waiting for deployment "kserve-controller-manager" rollout to finish: 1 old replicas are pending termination...
02:56:32 Waiting for deployment "kserve-controller-manager" rollout to finish: 1 old replicas are pending termination...
02:56:32 deployment "kserve-controller-manager" successfully rolled out
02:56:32     inferenceservice-config: set to Standard mode, no ingress
02:56:32 
02:56:32 ==> 7/8 The serving namespace gift-serving, and the keys to KFP's artifact store
02:56:33 
02:56:33 ==> 8/8 NodePort services (30080, 30081, 30082), for the toolbox and for ACCESS=nodeport
02:56:33 
02:56:33 ==> Done. The stack is up.
02:56:33 
02:56:33   PostgreSQL         127.0.0.1:5432 on the server, database gift, user gift (from pods: gift-postgres:5432)
02:56:33   KFP UI             http://127.0.0.1:30080 on the server
02:56:33   Model Registry     http://127.0.0.1:30081/api/model_registry/v1alpha3/registered_models
02:56:33   Served model       http://127.0.0.1:30082/v1/models/gift-lapse-risk   (after make serve)
02:56:33 
02:56:33   Next: make data TARGET=k3s, then make train TARGET=k3s (see the README, On a server: k3s).
02:56:33 .venv/bin/python data/generate.py
02:59:49   2000 customers, 46,566 order records, 334,629 events
02:59:49   4000 customers, 90,906 order records, 655,922 events
02:59:49   6000 customers, 135,724 order records, 985,243 events
02:59:49   8000 customers, 180,366 order records, 1,308,470 events
02:59:49   10000 customers, 225,532 order records, 1,636,970 events
02:59:49 cdc_customers: 29,368 rows -> /home/reader/the-portable-stack/data/out/cdc_customers.parquet
02:59:49 events_web: 1,636,970 rows -> /home/reader/the-portable-stack/data/out/events_web.parquet
02:59:49 kafka_orders: 225,532 rows -> /home/reader/the-portable-stack/data/out/kafka_orders.parquet
02:59:49 api_support_tickets: 61,224 rows -> /home/reader/the-portable-stack/data/out/api_support_tickets.parquet
02:59:49 .venv/bin/python data/load_bronze.py
03:00:14 bronze.cdc_customers: 29,368 rows in 1.0s
03:00:14 bronze.events_web: 1,636,970 rows in 17.7s
03:00:14 bronze.kafka_orders: 225,532 rows in 5.4s
03:00:14 bronze.api_support_tickets: 61,224 rows in 0.7s
03:00:14 cd dbt && ../.venv/bin/dbt build --profiles-dir .
03:00:17 03:00:17  Running with dbt=1.12.6
03:00:17 03:00:17  Registered adapter: postgres=1.11.0
03:00:17 03:00:17  Unable to do partial parsing because saved manifest not found. Starting full parse.
03:00:20 03:00:20  Found 12 models, 25 data tests, 4 sources, 480 macros
03:00:20 03:00:20  
03:00:20 03:00:20  Concurrency: 4 threads (target='dev')
03:00:20 03:00:20  
03:00:21 03:00:21  3 of 37 OK created sql table model silver.support_tickets ...................... [SELECT 20475 in 0.66s]
03:00:22 03:00:21  1 of 37 OK created sql incremental model silver.customer_changes ............... [SELECT 29076 in 0.86s]
03:00:22 03:00:22  11 of 37 OK created sql table model silver.customers_history ................... [SELECT 29076 in 0.42s]
03:00:24 03:00:24  2 of 37 OK created sql incremental model silver.orders ......................... [SELECT 224407 in 3.31s]
03:00:25 03:00:25  18 of 37 OK created sql view model gold.feature_dates .......................... [CREATE VIEW in 0.13s]
03:00:31 03:00:31  20 of 37 OK created sql incremental model gold.customer_profile_features ....... [SELECT 607078 in 6.27s]
03:00:33 03:00:33  19 of 37 OK created sql table model silver.order_lines ......................... [SELECT 640089 in 8.86s]
03:00:40 03:00:40  25 of 37 OK created sql incremental model gold.support_features ................ [SELECT 607078 in 8.06s]
03:00:42 03:00:42  24 of 37 OK created sql incremental model gold.lapse_entities .................. [SELECT 433274 in 9.56s]
03:00:43 03:00:43  4 of 37 OK created sql incremental model silver.web_events ..................... [SELECT 1628889 in 22.83s]
03:01:36 03:01:36  27 of 37 OK created sql incremental model gold.order_features .................. [SELECT 607078 in 60.93s]
03:01:40 03:01:40  35 of 37 OK created sql incremental model gold.engagement_features ............. [SELECT 607078 in 53.34s]
03:01:41 03:01:41  
03:01:41 03:01:41  Finished running 8 incremental models, 3 table models, 25 data tests, 1 view model in 0 hours 1 minutes and 20.79 seconds (80.79s).
03:01:41 03:01:41  
03:01:41 03:01:41  Completed successfully
03:01:41 03:01:41  
03:01:41 03:01:41  Done. PASS=37 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=37
03:01:43 .venv/bin/python pipelines/training_pipeline.py --run --wait --host http://127.0.0.1:30080  \
03:01:43 	
03:01:45 /home/reader/the-portable-stack/.venv/lib/python3.12/site-packages/kfp/client/client.py:161: FutureWarning: This client only works with Kubeflow Pipeline v2.0.0-beta.2 and later versions.
03:01:45   warnings.warn(
03:10:08 compiled training_pipeline.yaml
03:10:08 Experiment details: http://127.0.0.1:30080/#/experiments/details/57f1434f-bbaf-4c4c-bec2-579a8da7335d
03:10:08 Run details: http://127.0.0.1:30080/#/runs/details/1b50922f-9fe9-4be1-97ae-1acc4bb49fe4
03:10:08 run 1b50922f-9fe9-4be1-97ae-1acc4bb49fe4
03:10:08 state: SUCCEEDED
03:10:08 .venv/bin/python deploy/promote.py --registry http://127.0.0.1:30081 --version "v1" --approved-by "Your Name" \
03:10:08 	--reason "reviewed the test results in the KFP UI"
03:10:09 /home/reader/the-portable-stack/deploy/promote.py:27: UserWarning: User access token is missing
03:10:09   mr = ModelRegistry(server_address=host, port=int(port), author=a.approved_by, is_secure=False)
03:10:09 03:10:09.439 - model-registry:WARNING: Server address protocol is http://, but port is not 80 or ending with 80. You may want to verify the configuration is correct.
03:10:09 candidate gift-lapse-risk v1: test AUC 0.9115
03:10:09 champion: none yet
03:10:09 registry: v1 is champion
03:10:09 approval recorded in ml.model_approvals
03:10:09 .venv/bin/python deploy/serve.py --registry http://127.0.0.1:30081  \
03:10:09 	| kubectl --kubeconfig /home/reader/.kube/config apply -f -
03:10:11 kubectl --kubeconfig /home/reader/.kube/config -n gift-serving delete inferenceservice,deployment,service,configmap -l gift/part=canary --ignore-not-found
03:10:11 No resources found
03:10:11 kubectl --kubeconfig /home/reader/.kube/config -n gift-serving wait inferenceservice --all --for=condition=Ready --timeout=10m
03:10:58 inferenceservice.serving.kserve.io/gift-lapse-risk condition met
03:10:59 .venv/bin/python tools/call_model.py --customers 200 --model http://127.0.0.1:30082 --registry http://127.0.0.1:30081
03:11:01 /home/reader/the-portable-stack/tools/call_model.py:44: UserWarning: User access token is missing
03:11:01   mr = ModelRegistry(server_address=host, port=int(port), author="call", is_secure=False)
03:11:01 03:11:01.658 - model-registry:WARNING: Server address protocol is http://, but port is not 80 or ending with 80. You may want to verify the configuration is correct.
03:11:03 champion v1: 200 calls; latency median 5.0 ms, 95th percentile 7.7 ms
03:11:03 average risk 0.288; 42 to call, 25 to email
03:11:03 ### /home/reader/blocks/step5.sh: exit 0 after 1248 seconds
03:11:03 ### all done
