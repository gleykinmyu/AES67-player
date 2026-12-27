# Наблюдатель Dante и SAP · прототип B

Отдельный эксперимент для Linux ARM64, без интеграции в плеер. Старт вручную, один снимок ARC и ограниченное окно Heartbeat и SAP. Выход JSON Lines в stdout без адресов и имён. Порядковые номера действуют только в одном запуске. [Результаты испытания](../../docs/netaudio-live-b.md).

## Сборка

В отдельный пустой каталог скопировать Cargo.toml, Cargo.lock, main.rs и файлы Python из этой папки. Использовать Rust 1.95.0 с целью aarch64-unknown-linux-musl, rust-lld и исходники NetAudio 0.6.6 по [описанию подготовки](../../docs/netaudio-light-tests.md). Дерево src/packages и зависимости Cargo должны быть доступны локально. Команды для sh с rust-lld в PATH.

```sh
set -eu
mkdir -p diag
cp src/packages/netaudio-daemon/src/monitoring/diagnostics.rs diag/mod.rs
cp src/packages/netaudio-daemon/src/monitoring/diagnostics/presentation.rs diag/presentation.rs
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
cargo build --release --offline --locked --target aarch64-unknown-linux-musl
cp target/aarch64-unknown-linux-musl/release/monitor ./monitor
```

## Проверка

Рядом с monitor нужны check.py, discover.py, inventory.py и watch.py. На Pi с готовым окружением NetAudio 0.6.6, dbus-fast, Avahi и iproute2 запускать обычным пользователем из доверенного каталога. В испытании файлы передавались в память, команды ниже эквивалентны для локальной копии.

```sh
python -IB check.py
```

Этот тест использует только синтетические данные. Следующая команда обращается к реальным устройствам через eth0.10. Использовать только в согласованной сети. Нужны один глобальный IPv4 на интерфейсе и прямой маршрут без шлюза.

```sh
timeout -k 2 140 python -EBs watch.py
```

Время наблюдения по умолчанию 45 секунд. На стенде использовался вызов run с duration 22, 60 и 65 секунд. При ошибке ARC проверять errors, при отсутствии Heartbeat — missing_heartbeat, при отсутствии новых данных — признаки fresh. Счётчик retained_diagnostics отражает сохранённые записи на конец окна. Поле range_us содержит минимум и максимум отчётных максимумов в микросекундах и число различных последовательностей. В subscriptions идут номер RX, код статуса, пара «номер устройства и TX» либо null. Для внешней сессии смотреть flows, где slots перечисляет RX для каждого канала с первого. Метка sap ставится при совпадении по Core, назначению, частоте и заполненной карте MANUAL. Частичные карты и другие режимы требуют отдельной интерпретации.

## Границы

В Rust нет сетевого ввода, штатного HTTP, Shure и команд управления. Python использует установленную полную библиотеку Core по закрытому перечню вызовов чтения. Не открывать внутренний протокол произвольным внешним клиентам. Обновление зависимостей требует повторной проверки ABI и состава отправок. Для постоянной службы нужны обновление инвентаря, обработка смены адреса, срока действия SAP и длинной истории. Не включать в автозапуск.
