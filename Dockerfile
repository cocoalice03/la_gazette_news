ARG AIRFLOW_VERSION=3.2.2
ARG TORCH_VERSION=2.7.1

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

FROM base AS build
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

FROM build AS test
ARG TORCH_VERSION
# hdbscan (dépendance de BERTopic) n'a pas de wheel pour toutes les architectures
# (par exemple ARM, Mac à puce Apple) : pip le compile, il faut donc un compilateur C.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch==${TORCH_VERSION}" \
    && pip install ".[dev,themes]"
COPY sources.csv ./
COPY config ./config
COPY dags ./dags
COPY tests ./tests
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest"]

FROM base AS runtime
RUN useradd --create-home --uid 10001 gazette \
    && mkdir -p /app/data \
    && chown gazette:gazette /app/data
COPY --from=build /opt/venv /opt/venv
COPY sources.csv ./
ENV PATH=/opt/venv/bin:$PATH
USER gazette
ENTRYPOINT ["python", "-m", "gazette.collecteur"]

FROM apache/airflow:${AIRFLOW_VERSION}-python3.12 AS airflow
ARG AIRFLOW_VERSION
ARG TORCH_VERSION
# Compilateur C pour hdbscan (voir l'étape test), installé en root puis retour à airflow.
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
USER airflow
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
    "torch==${TORCH_VERSION}"
COPY --chown=airflow:0 pyproject.toml /opt/gazette/
COPY --chown=airflow:0 src /opt/gazette/src
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" "/opt/gazette[themes]" \
    && mkdir -p /opt/gazette/modeles \
    && chmod g+rwx /opt/gazette/modeles
COPY --chown=airflow:0 sources.csv /opt/gazette/
COPY --chown=airflow:0 config /opt/gazette/config
COPY --chown=airflow:0 dags /opt/airflow/dags
