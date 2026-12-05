# syntax=docker/dockerfile:1
FROM condaforge/miniforge3:25.3.1-0

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl libgomp1 fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/setup
COPY environment.yml requirements-ui.txt ./
ARG CONDA_CHANNEL_ALIAS=https://conda.anaconda.org
RUN conda config --system --set channel_alias "${CONDA_CHANNEL_ALIAS}" \
    && conda config --system --set remote_connect_timeout_secs 15 \
    && conda config --system --set remote_read_timeout_secs 60 \
    && conda config --system --set remote_max_retries 2 \
    && conda config --show channel_alias \
    && conda env create -f environment.yml && conda clean -afy
ENV PATH=/opt/conda/envs/maize_gs_decision/bin:$PATH \
    CONDA_PREFIX=/opt/conda/envs/maize_gs_decision \
    CONDA_DEFAULT_ENV=maize_gs_decision \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MPLCONFIGDIR=/tmp/maizegs-matplotlib \
    GS_WEB_HOST=0.0.0.0 GS_WEB_PORT=8501 GS_WEB_AUTH_MODE=local \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
RUN python -m pip install --no-cache-dir -r requirements-ui.txt \
    && python -m pip check \
    && mkdir -p /opt/environment-records \
    && conda list --explicit > /opt/environment-records/conda-explicit.txt \
    && python -m pip freeze > /opt/environment-records/pip-freeze.txt

COPY deployment/docker-dev/entrypoint.sh /usr/local/bin/maizegs-dev
COPY deployment/docker-dev/check_env.py /opt/setup/check_env.py
RUN chmod +x /usr/local/bin/maizegs-dev \
    && useradd --uid 10001 --create-home maizegs \
    && mkdir -p /opt/app && chown maizegs:maizegs /opt/app
WORKDIR /opt/app
USER maizegs
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s \
    CMD curl -fsS http://127.0.0.1:8501/_stcore/health || exit 1
ENTRYPOINT ["maizegs-dev"]
CMD ["web"]
