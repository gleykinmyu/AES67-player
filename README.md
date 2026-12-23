# AES67 Player v2.0 для Raspberry Pi 5

Подготовка RC1 идёт в release/player-v2.0. См. [реестр 32 пунктов](PROJECT_STATE.md), [программные проверки](docs/rc1-checks.md) и [условия квалификации](docs/qualification.md).

Одиночный плеер для музыки и сообщений. Один источник можно включить в несколько групп. Матрица направляет источники на восемь выходов. Внешний профиль AES67 передаёт L24 при 48 кГц, по 48 отсчётов на канал за 1 мс.

Ветка `release/player-v2.0` в разработке. **Приёмка открыта.** [Состояние, версии и результаты](PROJECT_STATE.md) · [Передача проекта](HANDOFF.md) · [Карта решений](docs/INDEX.md).

## Начало работы

На отдельной чистой Raspberry Pi OS Lite ARM64 на базе Debian 13 проверьте [условия установки](docs/install-v2.md). Из корня клона выполните

```sh
sudo ./install.sh
```

Первый запуск создаёт пустую конфигурацию, локальную панель HTTPS на порту 8443 и выход Null без передачи в сеть. Сохраните показанный один раз пароль. Сверьте отпечаток сертификата. Вход по умолчанию доступен с устройства или через доверенный туннель. Для включения ALSA и AES67 нужен отдельный подготовленный стенд. Не запускайте чистую установку поверх пилота.

- [Host Agent, USB и сеть](docs/host.md)
- [Миграция, проба на копии и восстановление](docs/SQLITE_V2.md)
- [Подписанное обновление и откат](docs/update-v2.md)
- [Проверки передатчика и автономные прогоны](docs/qualification.md)

## Устройство проекта

Runtime на C++20 владеет звуком и текущими уровнями. Control на FastAPI управляет редакциями SQLite и передаёт команды в Runtime через IPC. HTTP и MQTT обращаются к одному прикладному API. События и снимки передаются через WebSocket. Отдельная служба systemd обслуживает операции хоста. В контейнер Control не передаётся сокет Docker.

[Модель и пульт](docs/PANEL_V2.md) · [OpenAPI v2](docs/openapi-v2.json) · [MQTT](docs/MQTT_API.md) · [Критерии приёмки](docs/ACCEPTANCE.md)

## Проверка без аудиосети

Нужны CMake, компилятор C++20, зависимости из [Dockerfile](player/Dockerfile), Node.js 24 с npm, Python 3.12 с пакетами из [requirements.txt](player/requirements.txt), pytest, httpx, Playwright и Chrome, FFmpeg, Mosquitto и OpenSSL. Выполняйте из корня чистого клона. Для Windows укажите полный путь к runtime.exe в переменной RUNTIME. Для тестов нужны доступ к loopback и свободные локальные порты.

```sh
npm --prefix common/ui-vue ci
npm --prefix common/ui-vue run build -- --check
cmake -S . -B state/build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build state/build --target all slow_runtime
ctest --test-dir state/build --output-on-failure
python -m player.openapi
git diff --exit-code -- docs/openapi-v2.json docs/openapi-v1.json
python -m pytest -q player/tests tests/browser tools/test_check_trial.py tools/test_run_trial.py
```

Исходники панели находятся в `common/ui-vue`, локальная статика в `common/ui2`. Сборка сверяет хеши с `player/ui2.sha256`. Исторические материалы доступны в [README предыдущей версии](https://github.com/gleykinmyu/AES67-player/blob/9d291f6/README.md) и [отчёте этапа 6](docs/stabilization-v2.md).
