# Сеть, запуск и наблюдение

## Host Agent для v2

Служба `player-agent.service` поставляется в `player-host-agent`. Для проверки конфликта до записи запустите под root `bash deploy/host-agent/install.sh "$PLAYER_UID" "$PLAYER_GID" --check` с фактическими числовыми идентификаторами Control. Сборка из корня репозитория выполняется командой `sh deploy/host-agent/build.sh`, установка через `sudo ./audioctl agent-install`. Требуются Debian с systemd и NetworkManager, Python от 3.10, системный пакет python3-dbus (лицензия MIT) и util-linux. Пакет не обновляет ядро, прошивки или драйвер.

Установщик сохраняет `/etc/aes67-player/agent.conf`. Несовпадение UID/GID, локальный unit прежней версии или занятый другим агентом сокет требуют остановиться до переключения. Порядок перехода для изолированной машины в согласованном окне следующий.

1. Сверить `systemctl cat`, `systemctl is-enabled` и `systemctl is-active` для `aes67-player-host-agent.service` и `player-agent.service`. Сохранить прежний unit, drop-in, EnvironmentFile, программу из ExecStart, пакет, образ Control и настройки доступа в закрытом резерве вне Git. Проверить SHA-256 и восстановление копии на отдельной машине.
2. Убедиться, что нет ожидающих подтверждения изменений сети и длительного прогона. Сохранить резервный доступ. Только в согласованное время отключить и остановить прежний unit, переместить его локальный файл из `/etc/systemd/system` в резерв, выполнить `systemctl daemon-reload`. Если неизвестный процесс держит сокет, отказаться от установки. Старый Control не поддерживает версионированный протокол.
3. Выполнить проверку и установку. Сверить `systemctl is-active player-agent.service`, `dpkg-query -W player-host-agent`, `stat /run/player-agent/host.sock` и запрос `GET /api/v2/device` после входа в панель. Повторить запрос после перезапуска агента без пересоздания Control.
4. При отказе остановить и отключить новый unit, восстановить прежний пакет, файлы, владельцев и образ Control, выполнить `systemctl daemon-reload`, вернуть сохранённые состояния enabled/active. Сверить API и доступ. Не перезапускать аудиодвижок или транспорт при смене одного агента.

Control монтирует каталог `/run/player-agent` только для чтения. Каталог сохраняется между пусками. Сокет `host.sock` (0660) доступен группе CONTROL_GID, агент проверяет UID через SO_PEERCRED. Один запрос на соединение, UTF-8 JSON с переводом строки, до 4096 байтов. Запрос и ответ содержат `version: 1`. Запрос `{"version":1,"op":"status"}` возвращает состояние интерфейсов, температуру, свободное место, USB и разрешённые операции. Недоступные измерения имеют значение null.

По умолчанию изменения выключены. В `agent.conf` администратор Linux задаёт через пробел **AUDIO_INTERFACES** (разрешённые физические адаптеры) и **HOST_ACTIONS** (подмножество restart-control, restart-engine, restart-aes67, reboot, poweroff). После изменения перечитать настройки перезапуском агента. Прикладной API требует подтверждения и пароля. Операция `action` допускает только заданные имена. Перезапуск контейнера обслуживает отдельный systemd unit, требующий ровно один запущенный экземпляр указанной службы проекта aes67-v1. Ответ accepted означает принятие запроса systemd. Завершение сверять по журналу службы и состоянию контейнера. Docker socket не передаётся панели.

### Пробное подключение аудиосети

Проводной аудиоинтерфейс создаётся на свободном Ethernet или как новый VLAN. Адрес управления при этом остаётся прежним. В `profile` передаются parent, при необходимости vid (1…4094), address с префиксом, method (manual, auto или link-local), metric. Профиль не назначает шлюз по умолчанию, игнорирует маршруты и DNS от DHCP. Предпросмотр `plan` только проверяет параметры. При `stage` проверяются конфликты профилей. Агент создаёт [checkpoint NetworkManager](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html) на 60 секунд и активирует сохранённый только в памяти профиль. Откат при сбое Control или агента выполняет сам NetworkManager. Во время этих 60 секунд запрещены параллельные изменения сети на хосте. Флаг [DELETE_NEW_CONNECTIONS](https://networkmanager.dev/docs/api/latest/nm-dbus-types.html) при откате удаляет **все** профили, созданные после checkpoint.

Для `confirm` нужны идентификатор операции, повторная связь с панели (тот же адрес клиента, новый TCP-порт), активный профиль с ожидаемым UUID и назначенный IPv4. Только после подтверждения включается автоподключение и профиль записывается на диск. `rollback` с идентификатором позволяет отменить раньше. После сбоя агента старый идентификатор недействителен. Дождитесь тайм-аута, сверьте `nmcli con show` и `ip -br address`, затем снова после перезагрузки. Этот сценарий проверяет сохранение доступа к управлению. Приём пакетов через новую аудиосеть, смена самого адреса управления, Wi-Fi и передача тегов требуют отдельных испытаний.

В изолированной Debian ARM64 под QEMU без сетевых адаптеров проверен путь `bash deploy/host-agent/build.sh`, `dpkg-deb -x state/player-host-agent.deb /` в пустом гостевом initramfs и `python3 -IB deploy/host-agent/test-vm.py`. Тест требует служебной метки гостя, D-Bus, NetworkManager и виртуальных dummy0/lab0. Проверены создание VLAN, автоматическое удаление после SIGKILL агента, новый сокет в прежнем каталоге, ручная отмена и запись подтверждённого профиля. Это не проверка автозагрузки systemd или физической сети.

## Исторический профиль до v2

На коммутаторе порт Pi должен передавать VLAN 10 и 20 с тегами в обоих направлениях. В SwOS включите его в обе группы Members и выберите strict и only tagged. Подключите Dante и PTP к VLAN 10, управление к VLAN 20. На порту обычного нетегированного устройства задайте соответствующий PVID. Ограничьте доступ к SSH и панели политикой сети. Публикация на определённом IP сама по себе не изолирует маршрутизируемые сети.

## Пример для отдельной сети управления

Команды создают новые профили NetworkManager на чистом устройстве. Замените адреса из документальных диапазонов на выделенные свободные адреса. Сначала обеспечьте доступ к локальной консоли или резервный SSH. Активация профиля eth0 меняет проводное соединение. Не дублируйте уже настроенные профили.

```bash
sudo nmcli con add type ethernet ifname eth0 con-name aes67-trunk connection.autoconnect-priority 90 ipv4.method disabled ipv6.method link-local ipv6.never-default yes
sudo nmcli con add type vlan con-name aes67-audio10 ifname eth0.10 dev eth0 id 10 ipv4.method manual ipv4.addresses 192.0.2.2/24 ipv4.never-default yes ipv4.ignore-auto-dns yes ipv6.method disabled
sudo nmcli con add type vlan con-name aes67-control20 ifname eth0.20 dev eth0 id 20 ipv4.method manual ipv4.addresses 198.51.100.2/24 ipv4.never-default yes ipv4.ignore-auto-dns yes ipv6.method disabled
sudo nmcli con up aes67-trunk
sudo nmcli con up aes67-audio10
sudo nmcli con up aes67-control20
ip -br addr
ip -4 route
```

Если Wi-Fi и управление находятся в одной IP-подсети, используйте отдельную таблицу для ответов с проводного адреса. Пример предполагает свободную таблицу и приоритет 120, метрику Wi-Fi ниже 950 и клиентов в локальной сети. Адаптируйте сеть, маску и IP во всех полях. Правила ARP приведены для eth0.10, eth0.20 и wlan0.

```bash
ip rule
sudo nmcli con modify aes67-control20 ipv4.route-table 120 ipv4.routing-rules 'priority 120 from 198.51.100.2/32 table 120' ipv4.routes '198.51.100.0/24 0.0.0.0 950 table=254'
sudo install -m 0644 deploy/90-aes67-multihome.conf /etc/sysctl.d/
sudo nmcli con up aes67-control20
sudo sysctl -p /etc/sysctl.d/90-aes67-multihome.conf
ip route get 198.51.100.3 from 198.51.100.2
```

Для обычного нетегированного Ethernet укажите AUDIO_IF=eth0. Пример для trunk использует eth0.10. Проверьте домен часов и адрес приёмника перед первым запуском. На новых установках не нужен отдельный ptp4l.

## Автозагрузка

После успешного запуска проверьте `readlink /proc/asound/RAVENNA`. Скрипт ravenna-boot.sh проверяет версию модуля и закрепляет индекс карты за текущим ядром. При смене ядра пересоберите модуль и повторите проверку. Для доступа через сеть задайте PANEL_IP в .env и при необходимости BACKUP_PANEL_IP. Используйте адреса управления. Передача HTTP и WebSocket без TLS допустима только в доверенной сети.

```bash
scripts/ravenna-boot.sh check
scripts/ravenna-boot.sh apply
sudo systemctl enable docker NetworkManager
scripts/install-monitor.sh
systemctl is-active aes67-panel.socket aes67-host-health
journalctl -u aes67-host-health -n 10 --no-pager
```

Установщик заменяет файлы служб панели и монитора, затем перезапускает только их. Сохраните локальные изменения заранее. Сокеты systemd принимают подключения на 8067 и направляют их на локальный порт 18070. Монитор проверяет основной адрес каждые 10 секунд. Код 401 при запросе API без ключа ожидаем. Состояние ready требует также PTP locked, ALSA RUNNING и HTTP 200. Не запускайте общий compose up во время выступления.

После штатной перезагрузки проверьте `scripts/status.sh`, журнал монитора и подписки на DSP. Если контейнер остановлен вручную, политика unless-stopped сохранит остановку.
