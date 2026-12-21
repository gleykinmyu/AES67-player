FROM debian:trixie-slim
WORKDIR /lab
COPY packages deps.lock ./
COPY scripts/fetch.sh scripts/fetch.sh
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates git $(cat packages) && bash scripts/fetch.sh
COPY . .
ARG JOBS=1
RUN bash scripts/build.sh && python3 generators/files.py && mkdir -p results && chmod 1777 results inputs
ENV OPENBLAS_NUM_THREADS=1 HOME=/tmp
USER 65534
CMD ["release/engine","16","8","15","2","P"]
