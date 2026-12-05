# syntax=docker/dockerfile:1
ARG BASE_IMAGE=maizegs-dev:baseline-20261028-165347
FROM ${BASE_IMAGE}
USER root
COPY --from=app_source . /opt/app/
COPY release_entrypoint.sh /usr/local/bin/maizegs-release
COPY check_release.py /opt/release/check_release.py
RUN python /opt/release/check_release.py --source-only \
    && mkdir -p /opt/app/00_input/reference /opt/app/00_input/prior \
       /opt/app/results /opt/app/runs /opt/app/models/bge-m3 \
       /opt/app/knowledge/papers /opt/app/knowledge/vector_db \
    && ln -s /workspace/home/default.run.lock /opt/app/.run.lock \
    && chmod -R a+rX /opt/app /opt/release \
    && chmod 755 /usr/local/bin/maizegs-release
LABEL org.opencontainers.image.title="MaizeGS" \
      org.opencontainers.image.version="1.0.0-beta.1"
ENV GS_WEB_HOST=0.0.0.0 GS_WEB_PORT=8501 GS_WEB_AUTH_MODE=local
USER maizegs
WORKDIR /opt/app
ENTRYPOINT ["maizegs-release"]
CMD ["web"]
