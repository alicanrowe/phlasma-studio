# On-prem image. Build on a connected host from the offline bundle, then `docker save` and `docker load` inside.
#   python tools/airgap_bundle.py --out bundle --extras cad,sign && docker build -t phlasma:0.2 .
# CI (.github/workflows/docker.yml) builds this and runs doctor and demo with --network none.
FROM python:3.13-slim
RUN useradd -m -u 10001 phlasma
COPY bundle/wheelhouse /opt/wheelhouse
COPY bundle/requirements.lock /opt/requirements.lock
RUN pip install --no-index --find-links /opt/wheelhouse --require-hashes -r /opt/requirements.lock && rm -rf /opt/wheelhouse
USER phlasma
WORKDIR /work
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["phlasma"]
CMD ["list"]
