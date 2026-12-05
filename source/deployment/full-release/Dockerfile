# syntax=docker/dockerfile:1
ARG BASE_IMAGE=maizegs:1.0.0-beta.1
FROM ${BASE_IMAGE}
USER root
COPY --from=resource_bundle --chmod=0755 . /opt/bundle/
COPY init_full.py /opt/full/init_full.py
COPY full_entrypoint.sh /usr/local/bin/maizegs-full
RUN python /opt/full/init_full.py --verify-bundle \
    && rmdir /opt/app/models/bge-m3 /opt/app/knowledge/papers \
    && ln -s /opt/bundle/bge-m3 /opt/app/models/bge-m3 \
    && ln -s /opt/bundle/papers /opt/app/knowledge/papers \
    && chmod 755 /usr/local/bin/maizegs-full
LABEL org.opencontainers.image.version="1.0.0-beta.2-full-v3" \
      org.opencontainers.image.description="MaizeGS with seeded literature RAG and B73 v3 analysis resources"
USER maizegs
WORKDIR /opt/app
ENTRYPOINT ["maizegs-full"]
CMD ["web"]
