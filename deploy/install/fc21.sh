#!/bin/bash
# A dedicated Pi only. Never load/unload modules, reboot, or replace stock files.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

fail() { echo "$*" >&2; exit 2; }
name=MergingRavennaALSA
version=bondagit-2.0-fc2.1
module=/sys/module/$name
parent=/etc/aes67-player
dir=$parent/fc21
drop=/etc/systemd/system/systemd-modules-load.service.d
unit=81-aes67-fc21.conf
src=lab/patches
ko=state/fc21/driver/$name.ko
kernel=$(uname -r)

verify_loaded() {
    [[ $(cat "$module/version") == "$version" &&
       $(cat "$module/srcversion") == "$revision" &&
       ! -e $module/parameters/test_gap_ms && -r $module/parameters/transport_state &&
       $(readlink /proc/asound/RAVENNA) == card2 ]] ||
        fail "Нужен загруженный fc2.1 на карте 2. Проверьте загрузчик и версию ядра"
}

verify_binary() {
    local magic params
    [[ -f $ko && ! -L $ko ]] || fail "Нет модуля fc2.1 для проверки"
    magic=$(modinfo -F vermagic "$ko")
    revision=$(modinfo -F srcversion "$ko")
    [[ $(modinfo -F name "$ko") == "$name" && $(modinfo -F version "$ko") == "$version" &&
       $revision =~ ^[A-Fa-f0-9]+$ && $magic == "$kernel "* &&
       $magic == "$(modinfo -F vermagic snd-pcm)" ]] ||
        fail "Неверный драйвер или несовместимое ядро"
    params=$(nm "$ko")
    grep -q ' __param_transport_state$' <<<"$params" || fail "Нет transport_state"
    if grep -q ' __param_test_gap_ms$' <<<"$params"; then fail "Диагностическая сборка запрещена"; fi
    if [[ -e $module ]]; then verify_loaded; fi
}

verify_files() {
    cmp "$src/fc21-boot.sh" "$dir/boot.sh"
    cmp "$src/$unit" "$drop/$unit"
    cmp "$ko" "$dir/fc21.ko"
    /bin/sh "$dir/boot.sh" check
}

stage() (
    # Only remove paths created by this attempt if boot validation fails.
    local created=0
    for path in "$dir" "$parent/fc1/enabled" "$parent/fc1/pending" "$drop/$unit" "$drop/81-aes67-fc2-once.conf" /etc/modules-load.d/aes67-ravenna.conf; do
        [[ ! -e $path && ! -L $path ]] || fail "Найдена другая конфигурация драйвера. Установка отменена"
    done
    [[ ! -e $module && ! -e /proc/asound/card2 ]] || fail "Карта 2 занята или модуль уже загружен"
    mkdir -p -m 0755 "$parent" "$drop"
    mkdir -m 0700 "$dir"
    cleanup() {
        rm -f -- "$dir"/{enabled,fc21.ko,kernel,srcversion,checksums,boot.sh}
        rmdir "$dir"
        if [[ $created == 1 ]]; then
            rm -f -- "$drop/$unit"
            systemctl daemon-reload
        fi
    }
    trap cleanup EXIT
    install -m 0600 "$ko" "$dir/fc21.ko"
    install -m 0600 "$src/fc21-boot.sh" "$dir/boot.sh"
    printf '%s\n' "$kernel" >"$dir/kernel"
    printf '%s\n' "$revision" >"$dir/srcversion"
    (cd "$dir" && sha256sum fc21.ko >checksums)
    /bin/sh -n "$dir/boot.sh"
    (set -C; : >"$drop/$unit")
    created=1
    install -m 0644 "$src/$unit" "$drop/$unit"
    systemd-analyze verify systemd-modules-load.service
    systemctl daemon-reload
    [[ $(systemctl show -p ExecStartPre --value systemd-modules-load.service) == *"$dir/boot.sh load"* ]]
    touch "$dir/enabled"
    verify_files
    sync -f "$dir"
    trap - EXIT
)

op=${1:-}
if [[ $op != verify ]]; then
    [[ $EUID == 0 && -s state/install.env ]] || fail "Нужна установленная система и права root"
fi
if [[ $op == install || $op == disable ]]; then
    [[ ${WINDOW_CONFIRMED:-} == yes && ! -e state/live.env ]] ||
        fail "Нужно согласованное окно и остановленный транспорт"
fi
if [[ $op == disable ]]; then
    # Must still work after a kernel upgrade or a damaged module.
    /bin/sh "$dir/boot.sh" disable
    echo "Автозагрузка fc2.1 отключена. Загруженный модуль остаётся до перезагрузки"
    exit 0
fi
verify_binary
case "$op" in
    verify) ;;
    install)
        [[ ${CARD:-2} == 2 ]] || fail "Загрузчик fc2.1 требует карту 2"
        if [[ -f $dir/disabled ]]; then
            [[ ! -e $dir/enabled ]] || fail "Конфликт флагов автозагрузки"
            mv "$dir/disabled" "$dir/enabled"
            trap 'mv "$dir/enabled" "$dir/disabled"' EXIT
            verify_files
            sync -f "$dir"
            trap - EXIT
        elif [[ -e $dir/enabled ]]; then
            verify_files
        else
            stage
        fi
        echo "Автозагрузка fc2.1 подготовлена. После согласованной перезагрузки выполните sudo ./audioctl driver-check"
        ;;
    check)
        [[ ${CARD:-2} == 2 ]] || fail "Проверьте номер карты fc2.1"
        verify_files
        verify_loaded
        echo "fc2.1 на карте 2, ранняя загрузка включена"
        ;;
    *) fail "Ожидалось verify, install, check или disable" ;;
esac
