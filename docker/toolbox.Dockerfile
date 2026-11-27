# The toolbox: Python 3.11 with every package the labs use, dbt and psql, so you can run the labs without a virtual
# environment on your laptop. Built by Docker Compose (compose.yaml, service toolbox):
#
#   docker compose --profile tools build toolbox
#   docker compose --profile tools run --rm toolbox dbt --version
#
# It installs from the same requirements.txt and constraints.txt as a local venv, so both have the same packages.
ARG PYTHON_IMAGE=python:3.11.14-slim-trixie
FROM ${PYTHON_IMAGE}

# psql (PostgreSQL client 17 from Debian; it talks to the PostgreSQL 16 server without trouble), and git, which
# dbt checks for (dbt debug) and uses to fetch packages
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /work
COPY requirements.txt constraints.txt /tmp/req/
COPY dbt/requirements.txt /tmp/req/dbt/requirements.txt
RUN pip install --no-cache-dir -r /tmp/req/requirements.txt -c /tmp/req/constraints.txt

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["bash"]
