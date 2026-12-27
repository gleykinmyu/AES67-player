#!/bin/bash
# Called after platform checks and verification of the entire kit.
load_kit() {
    local tag name id actual
    local -a names hashes
    read -r tag <vendor/version
    [[ $tag =~ ^v2-fc21-[0-9a-f]{7,40}$ && $(cat REVISION.txt) =~ ^[0-9a-f]{40}$ ]] ||
        fail_install "Неверная версия установочного пакета"
    names=("local/player-runtime:$tag" "local/player-control:$tag" local/aes67:kit-28ad64f local/aes67:28ad64f)
    mapfile -t hashes <vendor/image-ids
    [[ ${#hashes[@]} == 3 ]] || fail_install "Неверный список образов"
    hashes+=("${hashes[2]}")
    local i
    for i in "${!names[@]}"; do
        name=${names[i]}
        id=${hashes[i]}
        [[ $id =~ ^sha256:[0-9a-f]{64}$ ]] || fail_install "Неверный идентификатор образа"
        actual=$(docker image ls --no-trunc -q "$name")
        [[ -z $actual || $actual == "$id" ]] || fail_install "Тег $name уже занят другим образом"
    done
    docker load -i vendor/images.tar.gz
    for i in 0 1 2; do
        actual=$(docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' "${names[i]}")
        [[ $actual == "${hashes[i]} linux/arm64" ]] || fail_install "Неверный образ ${names[i]}"
    done
    docker tag "${names[2]}" "${names[3]}"
    export PLAYER_VERSION="$tag" PLAYER_IMAGES_READY=1 PLAYER_PREBUILT=0
}
