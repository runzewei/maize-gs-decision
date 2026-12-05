# syntax=docker/dockerfile:1.7
FROM condaforge/miniforge3:25.3.1-0

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git curl libgomp1 fonts-noto-cjk && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/app
COPY environment.yml requirements-ui.txt requirements-rag.txt ./
RUN conda env create -f environment.yml && conda clean -afy
ENV PATH=/opt/conda/envs/maize_gs_decision/bin:$PATH \
    CONDA_PREFIX=/opt/conda/envs/maize_gs_decision \
    CONDA_DEFAULT_ENV=maize_gs_decision \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    PYTHONUNBUFFERED=1
RUN python -m pip install --no-cache-dir -r requirements-ui.txt -r requirements-rag.txt \
    'jupyterhub==5.3.0' 'jupyter-server-proxy[standalone]>=4,<5'
COPY . /opt/app
COPY --from=gapit . /opt/gapit/
RUN Rscript scripts/install_gapit_dependencies.R && \
    R CMD INSTALL /opt/gapit && \
    Rscript -e 'stopifnot(requireNamespace("GAPIT", quietly=TRUE))'
# Build contexts are supplied by scripts/build_docker.sh; no downloads at runtime.
COPY --from=inputs . /opt/bundle/00_input/
COPY --from=papers . /opt/bundle/papers/
COPY --from=index . /opt/bundle/vector_db/
COPY --from=embedding . /opt/bundle/bge-m3/
COPY --from=annotations . /opt/bundle/annotations/
RUN python scripts/validate_docker_knowledge.py \
      --papers /opt/bundle/papers --index /opt/bundle/vector_db \
      --model /opt/bundle/bge-m3 --verify-db && \
    test -d /opt/bundle/00_input && \
    mkdir -p /opt/app/models /opt/app/knowledge /opt/bundle/00_input/reference/functional_annotation /workspace && \
    cp -a /opt/bundle/annotations/. /opt/bundle/00_input/reference/functional_annotation/ && \
    ln -s /opt/bundle/papers /opt/app/knowledge/papers && \
    ln -s /opt/bundle/bge-m3 /opt/app/models/bge-m3 && \
    ln -s /workspace/vector_db /opt/app/knowledge/vector_db && \
    ln -s /workspace/00_input /opt/app/00_input && \
    ln -s /workspace/results /opt/app/results && \
    ln -s /workspace/runs /opt/app/runs
COPY deployment/docker/entrypoint.sh /usr/local/bin/maizegs-entrypoint
RUN chmod +x /usr/local/bin/maizegs-entrypoint && \
    useradd -u 10001 -m -s /bin/bash maizegs && \
    chown -R maizegs:maizegs /opt/app /workspace
USER maizegs
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s \
  CMD curl -fsS http://127.0.0.1:8501/_stcore/health || exit 1
ENTRYPOINT ["maizegs-entrypoint"]
CMD ["web"]
