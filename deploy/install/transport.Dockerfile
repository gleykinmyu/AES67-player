FROM local/aes67-builder:28ad64f AS builder
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747
RUN apt-get -o Acquire::Retries=3 update && apt-get install -y --no-install-recommends libboost-log1.83.0 libboost-program-options1.83.0 alsa-utils python3 && rm -rf /var/lib/apt/lists/*
COPY --from=builder /build/aes67-daemon /usr/local/bin/
RUN ldd /usr/local/bin/aes67-daemon > /tmp/libs && ! grep 'not found' /tmp/libs
WORKDIR /run/audio
ENTRYPOINT ["bash","/transport/run.sh"]
