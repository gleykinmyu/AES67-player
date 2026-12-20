# Сеть, запуск и наблюдение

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
