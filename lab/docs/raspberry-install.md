# Развёртывание на Raspberry Pi

Только после разрешения на подключение. Используйте отдельный тестовый порт, отключите тестовые входы от выходов зала, сохраните действующие настройки и проверьте независимый вход по Wi-Fi. Код предполагает Linux, NetworkManager, Bash, пользователя с sudo и доступом к Docker. Для панели ожидается UID/GID 1000. Значения примера не предназначены для оборудования.

## С Mac

В локальном .env задайте DEPLOY_HOST, MODE, PARENT_IF и WIFI_IF, реальные AUDIO_CIDR и RECEIVER_IP. Для tagged укажите согласованные VID, для dual/load также CONTROL_CIDR, CONTROL_PEER и при необходимости CONTROL_GATEWAY. GM_IP относится к эмулятору. Для одного сегмента выберите PANEL_IP на Wi-Fi или оставьте loopback. Пароль вводится только средствами SSH. Проверьте ключ сервера при первом входе.

```bash
./audioctl deploy
# After reviewing the read-only diagnostics and the real address plan
./audioctl deploy apply
```

Первая команда выводит систему, интерфейсы, маршруты, дисковое место, Docker, NetworkManager, headers и наличие инструментов. При нехватке пакетов сначала подготовьте хост. Вторая команда повторяет диагностику, проверяет настройки и маршрут, передаёт рабочие файлы из локального Git HEAD и отдельно .env в ~/aes67-audio-server. Предыдущая .env получает резервную копию. Удалённое дерево должно быть выделено под этот проект, одноимённые файлы обновляются. Файлы state/media и ключ панели не передаются. Установка требует доступа к GitHub и репозиториям Debian. Существующий Compose-проект останавливается перед изменением сети. При single установка завершается проверкой сети без запуска звука. В остальных профилях требуется PTPv2. При сбое запуска выполняется попытка отката сети.

## Непосредственно на Pi в SSH через Wi-Fi

```bash
cd ~/aes67-audio-server
./audioctl diagnose
# Only if prerequisites are missing on Debian 13
scripts/dependencies.sh
./audioctl install
./audioctl stop
./audioctl network-apply
./audioctl vlan-check
# Except in single
./audioctl start
./audioctl status
./audioctl test-rtp silence
```

Установка привязана к /lib/modules/$(uname -r)/build. Не меняйте ядро ради стенда. Проверьте совпадение заголовков и Module.symvers. При повторной установке сохраняются ключ и медиа. Уже загруженный модуль автоматически не заменяется. Сравните modinfo и /sys/module/MergingRavennaALSA/version перед сравнением версий. После перезагрузки повторите start. Сборка без загрузки модуля — ./audioctl build. Для OCI-архивов под linux/amd64 и linux/arm64 выполните ./audioctl build multi на машине с Docker Buildx, драйвером docker-container и поддержкой обеих платформ через нативные узлы или binfmt. Получатся state/audio.tar и state/tools.tar.

Перед запуском подтвердите свободную multicast-группу по плану сети. Скрипт 90 секунд слушает RTP, SAP, PTPv2 Announce и Sync, затем ждёт healthy. Отключённые источники таким способом не обнаруживаются. При обнаружении конфликта выберите согласованную группу. Не запускайте docker compose up вручную в обход проверок.

```bash
./audioctl tone 1 on
./audioctl volume 1 -36
./audioctl tone 1 off
./audioctl test-rtp tones
./audioctl tone all off
./audioctl test-long 72h
```

Тоны допускаются только на безопасном измерительном тракте. Test-rtp меняет уровни всех каналов. Test-long выполняйте в устойчивой сессии, проверяйте [state/observations-…](recovery-analysis.md), XRUN, поведение PTP и счётчики tcpdump. Этот сценарий не создаёт искусственных отказов.

## Возврат

Пока .env соответствует активному профилю, из резервного SSH выполните

```bash
./audioctl stop
./audioctl rollback
```

NetworkManager сохраняет прежний профиль. Скрипт записывает UUID в state/network, удаляет только созданные им подключения и возвращает прежний UUID или отключённое состояние. Повторный network-apply с теми же параметрами проверяет действующую сеть. Для смены настроек сначала сделайте rollback. После прерывания проверьте nmcli con show, state/network/old и маршрут SSH. При необходимости активируйте прежний профиль командой `sudo nmcli con up uuid "$(cat state/network/old)"` при наличии UUID. Откат не удаляет образы, пакеты, файлы и модуль, прежнюю версию приложения он не возвращает. Если требуется выгрузка модуля, отдельно проверьте отсутствие пользователей ALSA и изучите scripts/uninstall.sh. Старый ethernet-restore.sh относится только к историческому профилю и для VLAN не используется.

## Автозагрузка для установленного ядра

Обычный insmod действует до перезагрузки. Если Docker восстанавливает контейнер с привязкой к card2 раньше появления карты, проверка источника bind mount /proc/asound/card2/pcm0p/sub0/status завершается ошибкой. Панель при этом может оставаться healthy.

На исправном работающем экземпляре сравните номер карты и устройства контейнера. Выполните `scripts/ravenna-boot.sh` для предварительной проверки и `scripts/ravenna-boot.sh apply` для установки текущей проверенной сборки. Скрипт копирует .ko в extra для текущего ядра, выполняет depmod, закрепляет действующий индекс ALSA через /etc/modprobe.d/aes67-ravenna.conf и регистрирует имя в /etc/modules-load.d/aes67-ravenna.conf. Уже загруженный модуль не перезапускается. При расхождении существующих файлов скрипт остановится. Контейнеру требуется активная политика рестарта, доступность сети и PTP. Перед обновлением ядра обеспечить сборку модуля для новой версии и проверить автозапуск заново. DKMS не установлен этим скриптом.

Проверки после согласованной перезагрузки выполняются до любого ручного start.

```bash
systemctl status systemd-modules-load --no-pager
modinfo -n MergingRavennaALSA
cat /sys/module/MergingRavennaALSA/parameters/index
readlink /proc/asound/RAVENNA
docker compose ps
cat /proc/asound/RAVENNA/pcm0p/sub0/hw_params
curl -fsS http://127.0.0.1:18067/api/ptp/status
```

Для отката убрать только созданные при установке два файла конфигурации и копию .ko из extra соответствующего ядра, повторить depmod для этого ядра. Не выгружать модуль во время работы плеера.
