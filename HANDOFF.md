# AES67 Player v2 · продолжение на другом ПК

**22 декабря 2026. Рабочая ветка — `feature/player-runtime-v1`.** Она содержит поставку v2 и [протокол испытаний и отката](docs/PLAYER_V2_REPORT.md). Ветка по умолчанию на GitHub — `main`. Для работы с пилотом выбирайте рабочую ветку явно.

## Получить проект

На новом компьютере выполните в каталоге для проектов

```sh
git clone --branch feature/player-runtime-v1 https://github.com/gleykinmyu/AES67-player.git
cd AES67-player
git status -sb
git log -3 --oneline
git merge-base --is-ancestor 462acfe HEAD
```

Последняя команда должна вернуть код 0. Коммит `462acfe` содержит протокол поставки. Если клон уже есть, сначала проверьте `git status -sb` и сохраните собственные правки. В чистом рабочем дереве выполните

```sh
git fetch origin
git switch feature/player-runtime-v1
git pull --ff-only origin feature/player-runtime-v1
git status -sb
```

Прочитайте [AGENTS.md](AGENTS.md), [актуальное состояние](PROJECT_STATE.md), [карту требований](docs/INDEX.md), [план](docs/PANEL_ROADMAP.md) и [модель v2](docs/PANEL_V2.md). В [задании этапа 5](CODEX-STAGE5.md) сохранены исходные требования. При открытии проекта развёртывание не требуется.

## Что уже установлено

| Компонент | Последняя подтверждённая версия |
|---|---|
| Runtime на Pi | `v2-9eadc0a` |
| Control и веб-панель | `desk-1ea3edb` на базе `v2-13dc669`, HTTPS на порту 8443 |
| Наблюдатель RTP | `8ff6f03` |
| Транспорт RAVENNA | `28ad64f` |
| Установка | Редакция 23, черновик 21. Два плеера, пять треков, шесть маршрутов |

Доступы, адрес управления, сертификаты, медиатека, копия v1 и журнал прогона остаются вне Git. Для доступа к площадке нужен маршрут через VPN или сеть управления и проверенный ключ хоста.

## Первая проверка на Pi

**Сначала проверить 72-часовой прогон передатчика.** Он начался 22 декабря 2026 в 00:29:34 UTC. Плановое окончание 25 декабря около 00:30 UTC, 03:30 МСК.

На 29 854-й секунде — 2 985 проверок, 29 863 584 пакета, одна неуспешная проверка. При обновлении панели зафиксированы три отклонения RTP timestamp. Прогон не перезапускали. Требование нуля ошибок уже не выполнено. [Запись наблюдения](docs/PLAYER_V2_REPORT.md#отклонение-при-обновлении-панели). До завершения не пересоздавать контейнеры. Во время проверки интерфейса играл один плеер.

Предыдущая [проверка по SSH](docs/PLAYER_V2_REPORT.md#промежуточные-результаты) охватила журнал до 22 декабря 10:50:47 МСК. Прошло 7 ч 21 мин 12 с, выполнено 2 647 проверок без ошибок. Значения до обновления панели `elapsed=26472`, `packets=26482629`, `wraps=1`, `failedSamples=0`, `complete=false`. PTP синхронизирован, XRUN и drops равны нулю.

С другого ПК убедитесь, что журнал продолжает расти или содержит итоговую запись. Не запускайте второй прогон и не перезапускайте службы ради проверки. Команды ниже выполняются на Pi и только читают состояние.

```sh
cd ~/aes67-pilot
./pilot status
docker ps --filter name=player-sender-trial
tail -n 2 step4/monitor/trial-72h.jsonl
```

Контейнер наблюдения временный. После его завершения смотреть файл. Поля и формат задаёт [player/soak.py](player/soak.py). Проверить `complete=true`, `elapsed >= 259200`, `failedSamples=0`, хотя бы одно переполнение метки времени RTP (`wraps >= 1`), непрерывность счётчиков кадров и пакетов, интервалы между строками, PTP и отсутствие ошибок. Если `complete=false`, установить, идёт ли прогон и когда была последняя запись. Доступность панели сама по себе не подтверждает приём звука.

Зафиксировать обезличенный результат в [протоколе](docs/PLAYER_V2_REPORT.md) и [PROJECT_STATE.md](PROJECT_STATE.md). Далее нужны длительная нагрузка со звуком, проверка физического приёмника Dante/Radius, USB, интеграции и сценарии отказов по [матрице](docs/ACCEPTANCE.md). Для подачи звука и изменения сети согласовать окно. Резервную установку v1 сохранить до приёмки. Не добавлять Docker Healthcheck в аудиоконтейнер.

## Где работать

- Движок и IPC находятся в `player/runtime.cpp`, `player/runtime.hpp`, `player/ipc.py`. Общий DSP в `common/audio.cpp`.
- Модель, база и управление находятся в `player/model_v2.py`, `player/store_v2.py`, `player/control_v2.py`, `player/web.py`, `player/mqtt_v2.py`. См. [OpenAPI v2](docs/openapi-v2.json).
- Рабочая панель находится в `common/ui2/`. [Интерактивный макет](docs/prototype/player-panel.html) открывается как локальный HTML. Его правки не меняют панель на Pi.
- Сборка описана в [инструкции](docs/runtime-v1.md#сборка-из-исходников). Для проверки v2 на тестовых данных после настройки зависимостей и сборки выполните из корня репозитория `python -m pytest -q player/tests/test_runtime_v2.py player/tests/test_control_v2.py player/tests/test_browser.py::test_ui_v2`. Тесты создают временную установку. Для браузерной проверки нужны Playwright и Chrome.
- Схема запуска пилота находится в `player/compose.yaml` и `player/live.yaml`. Для v2 требуются флаг `PLAYER_V2=1` и [база v2](docs/SQLITE_V2.md). На работающей Pi миграция уже выполнена. При изменении только панели обновлять отдельно Control, сохраняя Runtime и RAVENNA.

## Исследования этапов 3 и 4

Оба направления опубликованы отдельными ветками с исходной историей. Их можно просмотреть на GitHub без переключения рабочего каталога.

| Этап | Ветка и результат |
|---|---|
| 3 · аудиодвижки | [research/audio-engine-comparison](https://github.com/gleykinmyu/AES67-player/tree/research/audio-engine-comparison/research/audio-engines) · `78f2013` · [miniaudio и RAVENNA](https://github.com/gleykinmyu/AES67-player/blob/78f20134b1b1f9cf4d688055952e06d386779be2/research/audio-engines/docs/ravenna-miniaudio.md) |
| 4 · DSP | [research/dsp-comparison](https://github.com/gleykinmyu/AES67-player/tree/research/dsp-comparison/research/dsp) · `8236f0a` · [результаты испытаний](https://github.com/gleykinmyu/AES67-player/blob/8236f0a63cec04be9dc4755f5c5ae18560ad3b2e/research/dsp/docs/test-report.md) |

[Архив передачи v1](https://github.com/gleykinmyu/AES67-player/blob/462acfee662421bc59255f96e9222810c5458c25/HANDOFF.md) содержит прежние версии и историю эксплуатации до перехода на v2.
