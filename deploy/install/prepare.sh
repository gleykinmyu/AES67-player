#!/bin/bash
# Helpers sourced only by audioctl. Never change an installed kernel or load a module.
fail_install() {
    echo "$*" >&2
    exit 2
}

smoke_installed() (
    set -eu
    local manifest control actual expected engine runtime
    control=$("${compose[@]}" ps -q control)
    engine=$("${compose[@]}" ps -q engine)
    [[ -n $control && -n $engine ]]
    runtime=$(docker image inspect -f '{{.Id}}' "local/player-runtime:$PLAYER_VERSION")
    [[ $(docker inspect -f '{{.Image}}' "$engine") == "$runtime" ]] || fail_install "Образ Runtime изменён вне установщика"
    actual=$(docker inspect -f '{{.Image}}' "$control")
    expected=$(docker image inspect -f '{{.Id}}' "local/player-control:$PLAYER_VERSION")
    [[ $actual == "$expected" ]] || fail_install "Образ Control изменён вне установщика"
    manifest=$(mktemp)
    trap 'rm -f "$manifest"' EXIT
    docker cp "$control:/app/player/ui2.sha256" "$manifest"
    python3 -B -m deploy.install.verify smoke "$manifest" </dev/null
)

check_platform() {
    [[ $EUID == 0 && $(uname -s) == Linux && $(uname -m) == aarch64 &&
        $(dpkg --print-architecture) == arm64 ]] || fail_install "Нужны root и Linux ARM64"
    grep -aq 'Raspberry Pi 5' /proc/device-tree/model || fail_install "Нужна Raspberry Pi 5"
    grep -Eq '^VERSION_CODENAME="?trixie"?$' /etc/os-release || fail_install "Поддерживается Raspberry Pi OS Lite на базе Debian 13"
    systemctl is-active --quiet NetworkManager || fail_install "Сначала проверьте действующую службу NetworkManager"
    [[ ${DOCKER_HOST:-unix:///var/run/docker.sock} == unix:///var/run/docker.sock && ${DOCKER_CONTEXT:-default} == default ]] ||
        fail_install "Установка требует локального Docker"
    export DOCKER_HOST=unix:///var/run/docker.sock
    bash deploy/host-agent/install.sh "$PLAYER_UID" "$PLAYER_GID" --check
    if [[ -n ${PLAYER_USB_UUID:-} && -z ${PLAYER_USB_ROOT:-} ]]; then
        bash deploy/host-agent/usb-install.sh "$PLAYER_USB_UUID" --check
    fi
}

guard_install() {
    # Fail before package installation if the Compose name belongs to another tree.
    [[ ! -e player/.env && ! -e .env ]] || fail_install "Найден прежний .env. Сначала сверить установку и выполнить миграцию"
    if [[ ! -e state/install.env && ( -e $base/data/library.db || -e $base/data/active || -e $base/data/admin.hash ) ]]; then
        fail_install "Найдены прежние данные. Для них требуется проверка снимка и миграция"
    fi
    if command -v docker >/dev/null; then
        local projects existing
        projects=$(docker ps -a --filter label=com.docker.compose.project=aes67-v1 -q)
        if [[ -n $projects ]]; then
            [[ -f state/install.env ]] || fail_install "Обнаружен существующий проект aes67-v1"
            for id in $projects; do
                existing=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id")
                [[ $existing == "$PWD/player" ]] || fail_install "Обнаружен проект из другого каталога"
            done
        fi
        existing=$(docker ps --filter label=com.docker.compose.service=audio -q)
        [[ -z $existing ]] || fail_install "Обнаружен действующий аудиопрофиль"
    elif [[ -d /var/lib/docker/containers ]]; then
        fail_install "Найдены данные Docker без доступного клиента"
    fi
}

prepare_dependencies() {
    local -a packages=(build-essential git ca-certificates openssl kmod python3 python3-dbus psmisc tcpdump patch binutils)
    if [[ ! -d /lib/modules/$(uname -r)/build ]]; then
        packages+=("linux-headers-$(uname -r)")
    fi
    if ! command -v docker >/dev/null; then
        packages+=(docker.io docker-cli docker-compose docker-buildx)
    fi
    apt-get update
    local transaction
    transaction=$(LC_ALL=C apt-get -s install --no-upgrade --no-remove --no-install-recommends "${packages[@]}")
    if grep -Eq '^Inst (linux-image|rpi-eeprom|raspberrypi-(kernel|bootloader)|firmware-|network-manager|openssh-server)' <<<"$transaction"; then
        fail_install "Зависимости затрагивают ядро, прошивки или доступ. Нужна отдельная подготовка ОС"
    fi
    apt-get install --no-upgrade --no-remove --no-install-recommends -y "${packages[@]}"
    [[ -d /lib/modules/$(uname -r)/build ]] || fail_install "Нет заголовков запущенного ядра"
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'
    docker compose version
    docker buildx version
    docker info >/dev/null
}

build_fc21() (
    set -eu
    local rev=b8dd5cd3a30e0d8c4cf999320379133e2674af1c repo=$1 tmp
    if [[ ! -e $repo ]]; then
        git init -q "$repo"
    fi
    [[ -e $repo/.git ]] || fail_install "Неверный каталог исходников драйвера"
    if [[ -f vendor/lkm.pack ]]; then
        git -C "$repo" index-pack --stdin <vendor/lkm.pack
    elif ! git -C "$repo" cat-file -e "$rev^{commit}" 2>/dev/null; then
        git -C "$repo" fetch --depth 1 https://github.com/bondagit/ravenna-alsa-lkm "$rev"
    fi
    git -C "$repo" cat-file -e "$rev^{commit}"
    # The upstream kernel Makefile passes M=$(pwd) without quoting it.
    tmp=$(mktemp -d /tmp/aes67-build-fc21.XXXXXXXX)
    trap 'rm -rf -- "$tmp"' EXIT
    bash lab/patches/build-holdover.sh "$repo" "$tmp/out"
    install -D -m 0600 "$tmp/out/driver/MergingRavennaALSA.ko" state/fc21/driver/MergingRavennaALSA.ko
)

prepare_transport() {
    local revision=28ad64f0fa9ed6d8f4b469afd322398346a5b53c
    local repo=state/up/3rdparty/ravenna-alsa-lkm
    if [[ ${PLAYER_PREBUILT:-0} == 1 ]]; then
        # The package must already contain an fc2.1 binary for this kernel.
        if [[ ! -e state/fc21/driver/MergingRavennaALSA.ko ]]; then
            install -D -m 0600 "$repo/driver/MergingRavennaALSA.ko" state/fc21/driver/MergingRavennaALSA.ko
        fi
    elif [[ ${PLAYER_IMAGES_READY:-0} == 1 ]]; then
        build_fc21 state/fc21-source
    else
        if [[ ! -d state/up/.git ]]; then
            [[ ! -e state/up ]] || fail_install "Проверьте имеющийся каталог state/up"
            git init -q state/up
            git -C state/up fetch --depth 1 https://github.com/bondagit/aes67-linux-daemon "$revision"
            git -C state/up checkout --detach FETCH_HEAD
        fi
        [[ $(git -C state/up rev-parse HEAD) == "$revision" ]]
        git -C state/up diff --quiet HEAD --
        git -C state/up submodule update --init --recursive --depth 1
        git -C state/up submodule foreach --recursive 'git diff --quiet HEAD --'
        build_fc21 "$repo"
        if ! docker image inspect local/aes67:28ad64f >/dev/null 2>&1; then
            docker build --target build -t local/aes67-builder:28ad64f .
            docker build -f deploy/install/transport.Dockerfile -t local/aes67:28ad64f deploy/install
        fi
    fi
    bash deploy/install/fc21.sh verify
    docker run --rm --pull never --network none --cap-drop ALL --entrypoint bash local/aes67:28ad64f \
        -ec 'command -v aes67-daemon && python3 -c "import json, urllib.request, pathlib"'
}

prepare_certificate() {
    local cert=$base/cert/server.crt key=$base/cert/server.key
    if [[ ! -e $cert && ! -e $key ]]; then
        openssl req -x509 -nodes -newkey rsa:3072 -days 365 -subj /CN=localhost \
            -addext "subjectAltName=DNS:localhost,IP:$PLAYER_BIND" -keyout "$key" -out "$cert"
        chown "$PLAYER_UID:$PLAYER_GID" "$cert" "$key"
    fi
    [[ -s $key && -s $cert && ! -L $key && ! -L $cert ]]
    openssl x509 -checkend 0 -noout -in "$cert"
    openssl verify -CAfile "$cert" -verify_ip "$PLAYER_BIND" "$cert"
    cmp <(openssl x509 -in "$cert" -pubkey -noout) <(openssl pkey -in "$key" -passin pass: -pubout)
}

save_install() {
    local key tmp
    tmp=$(mktemp state/install.env.XXXXXX)
    for key in PLAYER_UID PLAYER_GID PLAYER_BIND PLAYER_ORIGIN PLAYER_VERSION PLAYER_AGENT PLAYER_USB_ROOT PLAYER_USB_UUID; do
        if [[ -n ${!key:-} ]]; then
            [[ ${!key} != *$'\n'* ]]
            printf '%s=%s\n' "$key" "${!key}"
        fi
    done >"$tmp"
    mv -T "$tmp" state/install.env
}
