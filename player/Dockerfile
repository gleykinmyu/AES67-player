FROM debian:bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates build-essential cmake ninja-build git libavcodec-dev libavformat-dev libswresample-dev libavutil-dev libasound2-dev libebur128-dev
WORKDIR /build
COPY CMakeLists.txt .
COPY common common
COPY player player
RUN cmake -S . -B out -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build out -j2 && ctest --test-dir out --output-on-failure
FROM debian:bookworm-slim AS engine
RUN apt-get update && apt-get install -y --no-install-recommends libavformat59 libavcodec59 libavutil57 libswresample4 libasound2 libebur128-1 && rm -rf /var/lib/apt/lists/*
COPY --from=build /build/out/runtime /usr/local/bin/runtime
WORKDIR /data
ENTRYPOINT ["runtime"]
FROM node:24-bookworm-slim AS panel
WORKDIR /build/common/ui-vue
COPY common/ui-vue/package*.json ./
RUN npm ci --no-audit --no-fund
COPY common/ui-vue ./
COPY common/ui2 /build/common/ui2
COPY player/ui2.sha256 /build/player/ui2.sha256
RUN npm run build -- --check

FROM python:3.12-slim-bookworm AS control
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libebur128-1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY player/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=build /build/out/analyse /usr/local/bin/analyse
COPY common/auth.py common/diagnostics.py common/host_client.py common/storage.py common/
COPY --from=panel /build/common/ui2 common/ui2
COPY player/control_v2.py player/ipc.py player/migration.py player/model.py player/model_v2.py \
     player/mqtt_transport.py player/mqtt_v2.py player/snapshot.py player/soak.py player/store_v2.py \
     player/types_shared.py player/upgrade_data.py player/web.py player/ui2.sha256 player/
RUN chmod 755 common common/ui2 player && chmod 644 common/ui2/* && sha256sum -c player/ui2.sha256
ENV PLAYER_V2=1 ANALYSE=/usr/local/bin/analyse PLAYER_HOME=/data PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python","-m","uvicorn","player.web:create","--factory","--host","0.0.0.0","--port","8443","--ssl-keyfile","/cert/server.key","--ssl-certfile","/cert/server.crt","--no-access-log","--no-proxy-headers"]
