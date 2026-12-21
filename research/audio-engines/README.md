# Лаборатория аудиодвижков

**Последующая проверка 21.12.2026.** [miniaudio прошёл короткое испытание на реальной RAVENNA с проверкой исходящего RTP](docs/ravenna-miniaudio.md). Рабочий плеер восстановлен. Ниже сохранены выводы предыдущего этапа, включая прежний статус аппаратных проверок.

[Итоговый отчёт](docs/engine-comparison.md) · [ARM64](results/aarch64/matrix.csv) · [AMD64](results/x86_64/matrix.csv)

Ветка research/audio-engine-comparison. Рабочие сервисы не требуются. В каталоге results находятся результаты измерений, для новых запусков задайте отдельный RESULTS. Ниже команды для Linux, в том числе Debian в WSL2. Запускайте из корня репозитория. Нужны интернет при сборке и Docker Engine с Linux-контейнерами.

```bash
docker build -f research/audio-engines/docker/Dockerfile -t aes67-research:local .
mkdir -p runs
# Make runs writable by uid 1000 or choose a compatible --user.
for engine in base gst ma liq; do
  docker run --network none --cpus 0.8 --pids-limit 200 --log-opt max-size=1m \
    -v "$PWD/runs:/data" aes67-research:local "$engine"
done
```

Стенд Pi собирался по частям. Для ускорения использовался заранее загруженный debian:trixie-slim, зависимости из docker/packages в отдельном контейнере, сохранение образа через docker commit, передача исходников в tmpfs и запуск bash scripts/build.sh с уже проверенным заголовком. Dockerfile объединяет эти операции для повторения, полная сборка именно через docker build не проверена. Варианты использовали одинаковый образ, разные контейнеры на Pi, один лимит CPU и отсутствие устройств. Все большие файлы создаются во время опыта. На Raspberry Pi с рабочим плеером не подключайте /dev/snd и не запускайте проектный compose.

Для дополнительных проб удобно оставить отдельный контейнер работающим. Используйте новый каталог runs, чтобы не смешивать серии. Следующие команды предполагают, что контейнер с таким именем ещё не существует.

```bash
docker run -d --name aes67-file-lab --network none --cpus 0.8 --pids-limit 200 \
  --log-opt max-size=1m -v "$PWD/runs:/data" --entrypoint sleep aes67-research:local infinity
docker exec aes67-file-lab python3 tests/generate.py --long
docker exec aes67-file-lab python3 tests/extra.py base gst ma
docker exec aes67-file-lab python3 tests/sink.py
docker exec aes67-file-lab python3 tests/continuous.py check ma gst base
docker exec aes67-file-lab python3 tests/liq_formats.py
docker exec aes67-file-lab bash scripts/soak.sh start 30m
docker exec aes67-file-lab bash scripts/soak.sh status
docker exec aes67-file-lab bash scripts/soak.sh results
docker exec aes67-file-lab bash scripts/soak.sh stop
```

Для длительного режима допустимы 30m, 1h, 8h, 26h и 72h. Короткая проверка запуска и остановки в WSL длилась 7,29 с и дала 729 блоков без ошибок. Длительные интервалы не выполнены. После завершения снова вызовите status для освобождения отметки запуска. В work/soak.*/latest.json каждые пять секунд обновляется один снимок. Ограничение лога около 1 МиБ, остановка при свободном месте менее 64 МиБ. Контроль формы на CH2–8, CH1 служит для команд. При завершении остановите только свой лабораторный контейнер.

## Без Docker в Debian 13 WSL2

Из PowerShell в папке research/audio-engines, где ../.. содержит experiments. Сценарий использует user namespaces, bubblewrap и отдельное дерево пакетов в кэше пользователя. Требуется несколько ГБ. Если политика WSL не разрешает bwrap, используйте Docker.

```powershell
wsl -d Debian -- bash scripts/wsl.sh bash scripts/build.sh
wsl -d Debian -- bash scripts/wsl.sh python3 tests/generate.py --long
wsl -d Debian -- bash scripts/wsl.sh env RESULTS=work/new python3 tests/run.py ma gst base liq
python scripts/report.py
```

Последняя команда строит CSV из сохранённых results/aarch64 и results/x86_64. Для нового прогона передайте скрипту путь к каталогу конкретной архитектуры, например python scripts/report.py work/new/x86_64 из Linux или Windows. Если каталог вне results, передайте абсолютный путь. Первые тесты требуют полную копию репозитория, Python 3, NumPy и FFmpeg. В CSV отсутствующее измерение оставляется пустым. Базовые JSON, extra-*, control-* и null-* описывают разные пробы.

## Границы

C++ использует внутренний построчный протокол теста и двоичный Float32 по stdout. Файлы задаются путями без пробелов из work. Адаптер синхронный, запрашивает 480 кадров, клиент не должен быть рабочим источником тактов. В реальном времени тестовый UDS обслуживает только status, half, full и stop, прочие операции вызываются из Python. Liquidsoap проверяется отдельным сценарием, единого API для него нет. Коды выхода процесса не заменяют чтение матрицы. Сценарий scripts/rtp.sh применяется только вручную на подготовленном сервере. По умолчанию он пассивный. Не используйте флаг тонов без согласования конкретного запуска.
