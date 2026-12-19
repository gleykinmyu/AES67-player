FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747 AS build
RUN apt-get -o Acquire::Retries=3 update && apt-get install -y --no-install-recommends build-essential cmake libboost-log-dev libboost-program-options-dev libasound2-dev
COPY state/up /up
RUN cmake -S /up/daemon -B /build -DCPP_HTTPLIB_DIR=/up/3rdparty/cpp-httplib -DRAVENNA_ALSA_LKM_DIR=/up/3rdparty/ravenna-alsa-lkm -DWITH_STREAMER=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O1 -DNDEBUG" && cmake --build /build -j3
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747
RUN apt-get -o Acquire::Retries=3 update && apt-get install -y --no-install-recommends libboost-log1.83.0 libboost-program-options1.83.0 alsa-utils python3-minimal curl && rm -rf /var/lib/apt/lists/*
COPY --from=build /build/aes67-daemon /usr/local/bin/
RUN ldd /usr/local/bin/aes67-daemon > /tmp/libs && ! grep 'not found' /tmp/libs
COPY src /app
COPY config /config
WORKDIR /run/audio
ENTRYPOINT ["bash","/app/run.sh"]
