# Micro Dante · подготовка и проверка наблюдателя B

[Наблюдатель](../lab/dante_monitor/README.md) — отдельный эксперимент для Linux ARM64. Он показывает назначения TX и RX, объявления AES67 и доступные признаки синхронизации. Матрица позволяет изучать назначения. Изменение маршрутов через неё недоступно. Наблюдатель не входит в комплект плеера v2.0.0-rc1.

## Почему выбран гибридный вариант

Полный Engine NetAudio 0.6.6 хранит состояние в SQLite и содержит фоновые обработчики управления. Отключение HTTP само по себе не исключает их работу. Для наблюдения выбран меньший набор компонентов. Python выполняет обнаружение и опрос ARC, отдельный процесс Rust разбирает сообщения и сопоставляет наблюдения. Он использует части netaudio-core и netaudio-daemon. Запуск штатного демона не требуется.

Ранние изолированные пробы проверяли отдельные функции на синтетических данных. Для сборки текущего варианта нужны файлы из `lab/dante_monitor` одной редакции. Замеры памяти ранних проб нельзя переносить на длительную работу наблюдателя в сети.

## Автономная сборка

Понадобятся Rust 1.95.0, стандартная библиотека `aarch64-unknown-linux-musl`, `rust-lld` в PATH, GNU tar и sha256sum. Исходный архив — `netaudio-0.6.6.tar.gz` из PyPI. Отдельно подготовьте каталог `vendor` с зависимостями и контрольными суммами по `lab/dante_monitor/Cargo.lock`. При наличии локального кэша Cargo этот каталог можно получить командой `cargo vendor --locked --offline --manifest-path lab/dante_monitor/Cargo.toml "$VENDOR"` из корня репозитория. При неполном кэше потребуется заранее подготовленный комплект зависимостей.

Задайте в оболочке три переменные с полными путями вне репозитория. `SDIST` указывает на исходный архив, `VENDOR` на подготовленный каталог зависимостей, `WORK` на новый каталог сборки, который ещё не существует. Запустите из корня репозитория в sh.

```sh
set -eu
: "${WORK:?}" "${SDIST:?}" "${VENDOR:?}"
test -d "$VENDOR"
test "$(sha256sum "$SDIST" | cut -d' ' -f1)" = 4ef6d3db9af93db8837e6005d521153c865f6f95111fd2eaba83638a41525a8a
mkdir "$WORK"
mkdir "$WORK/unpacked" "$WORK/.cargo" "$WORK/diag"
tar -xzf "$SDIST" -C "$WORK/unpacked"
core=$(find "$WORK/unpacked" -type d -path '*/packages/netaudio-core')
test -d "$core"
source_root=$(dirname "$(dirname "$core")")
test -f "$source_root/Cargo.lock"
test -d "$source_root/packages/netaudio-daemon"
cp -R "$source_root" "$WORK/src"
cp -R "$VENDOR" "$WORK/vendor"
cp lab/dante_monitor/Cargo.toml lab/dante_monitor/Cargo.lock lab/dante_monitor/main.rs lab/dante_monitor/*.py lab/dante_monitor/index.html lab/dante_monitor/matrix.js "$WORK/"
cd "$WORK"
cat > .cargo/config.toml <<'CONFIG'
[source.crates-io]
replace-with = "local"
[source.local]
directory = "vendor"
[net]
offline = true
CONFIG
cp src/packages/netaudio-daemon/src/monitoring/diagnostics.rs diag/mod.rs
cp src/packages/netaudio-daemon/src/monitoring/diagnostics/presentation.rs diag/presentation.rs
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
cargo metadata --locked --offline --format-version 1 > metadata.json
cargo build --release --offline --locked --target aarch64-unknown-linux-musl
cp target/aarch64-unknown-linux-musl/release/monitor ./monitor
sha256sum ./monitor
```

В корне сборки должен остаться Cargo.lock наблюдателя. Файл `src/Cargo.lock` относится к исходникам NetAudio. При ошибке разрешения зависимостей проверьте содержимое `vendor` и версию исходников. Сохраните SHA-256 полученного файла для сверки после переноса. Обёртка `ssh_watch.py` сверяет файл с закреплённой контрольной суммой и отклонит отличающуюся сборку.

## Проверка без обращения к оборудованию

На Linux ARM64 поместите `monitor`, файлы Python, `index.html` и `matrix.js` рядом в доверенном каталоге. Выполните там с Python 3.11 или новее без оптимизации.

```sh
python -IB check.py
```

Ожидается `offline_checks_ok` и код завершения 0. Тест проверяет обработку синтетических сообщений, изменения счётчиков и устаревание статусов. Он не подтверждает сетевую совместимость, приём PCM или непрерывность звука. Сборка для AMD64 здесь не проверяется.

## Границы наблюдения

Для сетевого режима требуются NetAudio 0.6.6, dbus-fast, Avahi и iproute2. До запуска сверьте выбранный в коде интерфейс, наличие на нём одного глобального IPv4 и прямого маршрута. Даже без `--active` наблюдатель выполняет опрос ARC. Параметр `--active` добавляет запросы статуса. Запускайте наблюдатель только в согласованной сети. Локальная панель и API показывают имена устройств, потоков и каналов. Сохраняйте эти данные внутри площадки.

- Объявление SAP показывает, что поток объявлен. Для подтверждения звука нужен независимый приём аудиоданных.
- Устаревший статус означает отсутствие свежего показания. Если сокет PTP недоступен, `ptp_unavailable` и `ptp=null` означают отсутствие измерения. Нулевое количество пакетов из этого не следует.
- Пропуск Announce в одной точке наблюдения не позволяет определить место потери. Для локализации сравнивают один домен, источник и последовательность сообщений у передатчика и приёмника, учитывают потери при захвате и расхождение часов. Время обработки сообщения может отличаться от времени приёма. Одной смены объявленного источника времени недостаточно для вывода о причине сбоя.

См. также [архитектуру гибридного варианта](netaudio-hybrid.md), [первую проверку](netaudio-live-b.md) и [повторные циклы](netaudio-cycles.md).
