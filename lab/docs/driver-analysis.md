# Аудит драйвера

Исходники проверены локально через Git. Ни один upstream-файл не изменялся.

| Компонент | SHA | Назначение |
|---|---|---|
| [aes67-linux-daemon](https://github.com/bondagit/aes67-linux-daemon/tree/28ad64f0fa9ed6d8f4b469afd322398346a5b53c) | 28ad64f0fa9ed6d8f4b469afd322398346a5b53c | Сборка |
| [ravenna-alsa-lkm v2.0](https://github.com/bondagit/ravenna-alsa-lkm/tree/b8dd5cd3a30e0d8c4cf999320379133e2674af1c/driver) | b8dd5cd3a30e0d8c4cf999320379133e2674af1c | Закреплённый gitlink, сборка |
| cpp-httplib | 07c6e58951931f8c74de8291ff35a3298fe481c4 | Заголовки демона |
| [ravenna-alsa-lkm HEAD](https://github.com/bondagit/ravenna-alsa-lkm/tree/30de2d555f3b0dc4acb2a764dfaa39ca13387821) | 30de2d555f3b0dc4acb2a764dfaa39ca13387821 | Срез основной ветки для сравнения |
| [ветка aes67-daemon v2.5](https://github.com/bondagit/ravenna-alsa-lkm/tree/62e52d5db98b9da0de86dbe6d139eedd523f9366) | 62e52d5db98b9da0de86dbe6d139eedd523f9366 | Ветка интеграции для сравнения |

Upstream build.sh после submodule update переключает драйвер на подвижную ветку aes67-daemon. Наш scripts/sources.sh проверяет точные SHA и вызывает сборку напрямую. Сохранён ранее использовавшийся комплект для сопоставления Ethernet и VLAN. В diff v2.0 → v2.5 меняются ALSA, PTP, таймер и обработка нулевой длины в c_wrapper_lib.c. EtherTubeNetfilter.c не менялся, в module_interface.c изменена версия. По [описанию демона](https://github.com/bondagit/aes67-linux-daemon/blob/28ad64f0fa9ed6d8f4b469afd322398346a5b53c/README.md) с 2.3 исправлялись гонка ALSA и выдача пакетов сериями на ядрах ≥6.15. Перед выбором релизной версии повторить A/B на одной Pi, измерить интервалы RTP, XRUN и перезапуски. Среднее 1000 pps может скрывать серии.

## Выбор и передача

- daemon/config.cpp 111–141 разбирает interface_name. В daemon/json.cpp точка допустима. daemon/interface.cpp 56–150 запрашивает индекс, MAC и IPv4 через ioctl, включая SIOCGIFINDEX, SIOCGIFHWADDR, SIOCGIFADDR. Проверки физического типа адаптера в этом пути нет.
- daemon/driver_manager.cpp около 165 передаёт MT_ALSA_Msg_SetInterfaceName, включая завершающий ноль. driver/manager.c 400–425 и 947–984 разбирает имя и активирует фильтр. EtherTubeNetfilter.h хранит 16 байт, в .c около 211 используется strcpy. Валидатор ограничивает имя 15 ASCII-символами, включая точку и VID.
- daemon/sap.cpp выбирает IP_MULTICAST_IF по IPv4. session_manager.cpp формирует SDP и вступает в PTP-группу. SAP и RTP проходят разные пути. Видимый источник в Controller сам по себе не доказывает доставку PCM.
- driver/EtherTubeNetfilter.c 89–123 и c_wrapper_lib.c 86–178 получают MAC и устройство по dev_get_by_name(&init_net, iface). Пакет помещается в skb через skb_put, задаются dev, PACKET_OUTGOING и длина, сбрасывается MAC header, смещение network header равно ETH_HLEN. Отправка через dev_queue_xmit. Ручной вставки 802.1Q в этом пути нет. Для VLAN net_device добавление тега ожидается от Linux и NIC. Это гипотеза до захвата на проводе.

## Приём и синхронизация

В c_wrapper_lib.c 55–77 зарегистрирован IPv4 NF_INET_PRE_ROUTING с приоритетом NF_IP_PRI_FIRST в init_net. module_interface.c 94–128 линеаризует нелинейный skb, читает state->in->name, учитывает совпадение MAC и network header, передаёт длину с ETH_HLEN. EtherTubeNetfilter.c 246–292 использует точный strcmp имени. Захваченный драйвером RTP может завершиться NF_DROP, PTP пропускается дальше. В manager.c около 1243 ожидается Ethernet IPv4/UDP. Если на входе окажутся имя родителя или заголовок с оставшимся 0x8100, фильтр может не увидеть PTP. Нужна проверка демультиплексирования и reorder_hdr.

PTP.c около 319, 399, 439 и 474 обрабатывает Announce, выбор мастера, домен, Sync и Follow_up. Путь использует программное get_clock_time. Наличие PHC и поддержка ethtool -T не доказывают аппаратную синхронизацию. Проверять статус API, реальный ход RTP и аудио у получателя.

В module_netlink.c 255–266 используется netlink_kernel_create(&init_net). Docker host networking в той же Linux-системе даёт нужное пространство. Перенос только передатчика в отдельный netns или обычный Docker bridge не переносит зарегистрированные hook, Netlink и поиск net_device. Поэтому модуль и VLAN размещены в init_net гостевого ядра.

## Платформы

ARM64 подтверждался ранее для обычного Ethernet на Pi 5 с 6.18.65+rpt-rpi-2712. Новый вариант не собирался на Pi. README демона указывает Linux ≥4.10, старый README модуля предупреждает о 5.2+, а последующие исправления учитывают API 6.12, 6.15 и 6.18. Это не матрица совместимости. Для 7.2+ upstream build.sh выбирает clang. Текущий сценарий ориентирован на Debian 13 и проверенные headers, для другого ядра требуется отдельная сборка и проверка компилятора, vermagic и политики подписей. Модуль вне дерева собирается строго под работающее ядро, Buildx его не переносит. На стадии исследования не отключаем RT throttling и не меняем планировщик хоста.

В основной ветке 30de2d5 проверены те же функции отдельно. c_wrapper_lib.c 64, 86, 132, 165 и module_netlink.c 255–268 также используют init_net и dev_queue_xmit. Отличается приём. В module_interface.c 115 передаётся skb_mac_header с длиной плюс ETH_HLEN, в EtherTubeNetfilter.c 271 пустое имя проходит без strcmp. Переносить на эту ветку выводы о специальной обработке совпадающих заголовков в закреплённой версии нельзя.
