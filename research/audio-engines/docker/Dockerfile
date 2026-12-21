FROM debian:trixie-slim
COPY research/audio-engines/docker/packages /tmp/packages
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $(cat /tmp/packages) && apt-get clean
WORKDIR /lab
COPY experiments/eight/src /lab/experiments/eight/src
COPY research/audio-engines /lab/research/audio-engines
WORKDIR /lab/research/audio-engines
RUN bash scripts/build.sh && mkdir -p /data/results && chown -R 1000:1000 work /data
ENV RESULTS=/data/results
ENV HOME=/tmp OPENBLAS_NUM_THREADS=1
USER 1000:1000
ENTRYPOINT ["python3","tests/run.py"]
