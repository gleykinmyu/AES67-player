# Сравнение DSP для театрального плеера

Этап 4, ветка research/dsp-comparison от 78f2013. [Краткое решение](docs/recommendation.md) · [Технический отчёт](docs/dsp-comparison.md) · [Матрица испытаний](docs/test-report.md) · [Результаты Pi](results/aarch64) · [Результаты WSL](results/amd64).

Весь стенд ограничен тестовыми файлами, памятью и ALSA null. Сетевой аудиовыход отсутствует. Штатные compose-файлы не нужны. Исполняемые файлы, сторонние исходники и генерируемые аудиофайлы исключены из архива. Для повторения нужен доступ к репозиториям зависимостей на этапе подготовки. Команды выполнять из research/dsp в отдельной копии результатов. Скрипты перезаписывают одноимённые таблицы.

## Debian WSL2 AMD64

Нужны git, bash, tar и поддержка пользовательских пространств имён bubblewrap. При первом запуске скрипт извлекает пакеты в кэш пользователя. Путь /tmp/lab внутри окружения хранится в ~/.cache/a67-dsp-v1/lab. В Windows-каталоге создаётся work с деревьями по [зафиксированным SHA](deps.lock). При переносе ветки с другой версией зависимостей использовать свежий кэш.

```bash
bash scripts/fetch.sh
bash scripts/wsl.sh bash -c 'source /tmp/src/scripts/sync.sh && bash scripts/all.sh'
bash scripts/check-memory.sh
bash scripts/wsl.sh bash -c 'bash scripts/soak.sh 2'
bash scripts/wsl.sh bash -c 'python3 tests/verify.py results --soak'
bash scripts/wsl.sh bash -c 'mkdir -p /tmp/src/results/amd64 && cp -r results/. /tmp/src/results/amd64/'
bash scripts/wsl.sh bash -c 'cd /tmp/src && python3 analyzers/plots.py'
```

Графики строятся из CSV, включая уже сохранённые ARM64, при наличии соответствующей папки. Для перепроверки архивных данных без сборки из research/dsp достаточно Python 3 и двух команд.

```bash
python3 tests/verify.py results/amd64 --soak
python3 tests/verify.py results/aarch64
```

[Длительное испытание](scripts/soak.sh) принимает 2, 24 или 72. Запускать серии по отдельности без сна хоста. Для длительных прогонов текущая версия использует P. Сохранённый двухчасовой опыт запущен на d3a40fc, режим B с запасом −1,2 dBFS. Для сравнения именно с тем рендером использовать его сборку и команду `release/engine 16 8 7200 2 B`. За время опыта была добавлена защита P, уточнены EOF и очистка ALSA. Запущенный процесс не перезагружался.

```bash
bash scripts/wsl.sh bash -c 'bash scripts/soak.sh 24'
bash scripts/wsl.sh bash -c 'bash scripts/soak.sh 72'
```

## ARM64 с Docker

Самодостаточный рецепт для отдельного стенда. Сборка образа требует сети и ресурсов. На занятом устройстве предпочтительна подготовка заранее. Во время исследования использовался уже имевшийся базовый образ trixie с дополнительными dev-пакетами и переданными деревьями исходников. Сам Dockerfile как отдельная сборка с нуля на Pi не проверялся.

```bash
docker build --build-arg JOBS=1 -t local/a67-dsp:study .
mkdir -p results/repeat
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --cpus 0.65 --pids-limit 80 --user "$(id -u):$(id -g)" \
  -v "$PWD/results/repeat:/lab/results" local/a67-dsp:study \
  bash -ec 'bash scripts/versions.sh
    bash benchmarks/load.sh 15
    release/probe >results/control.json
    python3 analyzers/files.py
    python3 analyzers/automation.py
    bash benchmarks/suite.sh release 400
    bash benchmarks/paced.sh
    release/engine 16 8 180 2 P >results/protected-solo.csv'
```

Не передавать контейнеру устройства, сеть хоста, каталоги управления или медиатеку. На площадке для этапа 4 использовался отдельный каталог tmpfs. На Pi выполнялись только ограниченные серии. Для стресс-теста, Debug и санитайзеров используется AMD64. Архивная проверка ожидает дополнительные файлы исторических прогонов, в том числе protected.csv и final.csv.

## Устройство опыта

* [Маршрутизация и рендер](prototypes/engine.cpp) объединяют FFmpeg, кольца miniaudio, фейдеры, duck, независимые лимитеры и упаковку S24_3LE перед записью в null.
* [render](prototypes/render.cpp) читает interleaved Float32 из stdin и выдаёт такой же формат. Аргументы — режим, каналы, кадры в блоке и необязательный вариант raw/knee/change/toggle. Raw предназначен только для отдельного процесса с тайм-аутом.
* [decode](prototypes/decode.cpp), [probe](prototypes/probe.cpp), [test](prototypes/test.cpp) измеряют декодирование, компоненты и повторные операции. [bench](prototypes/bench.cpp) измеряет один режим за запуск. [Генератор](generators/files.py) создаёт синтетические дорожки и речь.
* В файлах CSV времена указаны в заголовке. В files.csv nan означает отсутствие метрики, −inf соответствует неопределённому уровню. Разделитель запятая, десятичная точка. Максимум RSS накопительный. Первичные результаты хранятся отдельно для каждой архитектуры.
