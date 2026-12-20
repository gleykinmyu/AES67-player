FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 iproute2 linuxptp tcpdump iputils-ping && rm -rf /var/lib/apt/lists/*
CMD ["sleep","infinity"]
