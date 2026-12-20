# Изолированный стенд ARM64

**Текущая ВМ остановлена после ошибок ядра. Не использовать её диск для новых измерений.** Инструкции рассчитаны на чистый каталог проекта и исправного гостя. Архивы, диски и файлы обмена находятся в игнорируемом state/vm. Не очищайте его до сохранения нужных данных.

Mac arm64, macOS 15.5, 8 CPU, 8 ГиБ RAM, в начале около 9,6 ГиБ свободно, kern.hv_support=1. Найден Homebrew. Lima, Colima, UTM, QEMU, Multipass при проверке не обнаружены. Использованы Swift, codesign, mkisofs, Apple Virtualization.framework, 2 vCPU, 2304 МиБ, разреженный диск 6 ГиБ. Локальная подпись с entitlement виртуализации. Системные настройки и физические интерфейсы Mac не менялись.

Debian 13 generic arm64, Linux 6.12.122+deb13-arm64, HZ=250, Docker 26.1.5, Compose 2.26.1. SHA512 использованного debian-13-generic-arm64.tar.xz равен `4e95f6b1aef793c79ebb51151c85fe7f2c110a064fed3ebc8a717288d9a56e0a19a792a53475dc2d93ebf1d7c0ba2fc9b19095fd229a04f24babb545eabb2207`. Ссылка latest и пакеты Debian меняются. create проверяет SHA512 по опубликованной сумме. Для сравнения фиксируйте версию, конфигурацию ядра и доступность соответствующих headers.

## Исходники и тесты без ВМ

Из корня, Python 3.9+, Clang, patch, Git, Bash. Compose и PyYAML нужны для дополнительных проверок конфигурации.

```bash
bash scripts/sources.sh
git -C state/up/3rdparty/ravenna-alsa-lkm fetch --depth 1 https://github.com/bondagit/ravenna-alsa-lkm 62e52d5db98b9da0de86dbe6d139eedd523f9366
./audioctl test
python3 tests/driver/extract.py --long
python3 tests/ptp/check.py
python3 tests/driver/extract.py --patch
```

## Создание и подготовка

В первом терминале на Mac запустите следующие команды. ВМ занимает терминал до остановки.

```bash
vm/create.sh
vm/sync.sh
vm/start.sh provision
```

Только provision получает VZ NAT для установки пакетов. Тестовые сервисы здесь не запускать. Из второго терминала дождитесь непустого state/vm/exchange/boot. Единственный общий каталог VirtioFS доступен на запись гостю. Запрос выполняется внутри гостя от root. Не давайте посторонним доступ к каталогу, не помещайте туда секреты.

```bash
vm/exec.sh <<'GUEST'
cloud-init status --wait
mkdir -p /root/a67
cd /root/a67
for t in code up v25; do tar xf /exchange/$t.tar; done
cp .env.example .env
bash vm/provision.sh
bash vm/build.sh
GUEST
vm/stop.sh
```

Дождитесь выхода runner. В первом терминале выполните `vm/start.sh offline`. У гостя отсутствует виртуальный сетевой адаптер Mac, управление идёт через файлы. Сборка демона с FAKE_DRIVER=OFF, -O0 -g0, общим бинарным файлом и библиотеками Debian в локальном образе. Конфигурация отличается от оптимизированной сборки Pi. Модули собраны отдельно, без экспериментального патча.

## Запуск тестов

Сначала в чистой ВМ без LKM выполните контроль. При Oops, Bad RSS, зависании или ошибках файловой системы остановите серию. Дождитесь нового boot перед vm/exec.sh.

```bash
vm/exec.sh <<'GUEST'
cd /root/a67
test ! -e /sys/module/MergingRavennaALSA
ip -br link
ip route
stress-ng --vm 1 --vm-bytes 256M --verify --timeout 15s
dmesg --level=emerg,alert,crit,err
GUEST
```

Пример для исправного гостя. На Mac выполняется только обёртка vm/exec.sh. Внутренние команды ниже вводить в госте через эту обёртку.

```bash
vm/exec.sh <<'GUEST'
cd /root/a67
vm/session.sh 20 baseline
tests/vlan/capture.sh 8 >/exchange/A20
vm/session.sh 20 aes67
tests/vlan/capture.sh 8 >/exchange/B20
ethtool -K a67pi txvlan off rxvlan off
ethtool -k a67pi
tests/vlan/capture.sh 5 >/exchange/Boff20
vm/session.sh 20 load
tests/vlan/capture.sh 8 >/exchange/C20
ethtool -K a67pi txvlan off rxvlan off
tests/vlan/capture.sh 5 >/exchange/Coff20
tests/recovery/loss.sh 20
./audioctl lab down
GUEST
```

Для 2.5 замените 20 на 25 в аргументах версии и именах файлов, оставив VID 20. Начинайте каждую серию с чистой загрузки, сохраняйте логи до повторного использования имён. Профиль load создаёт две VLAN. Для C управляющая нагрузка не запускается. D добавляет tests/stress/levels.sh 20 и отдельно tests/stress/extra.sh 20. Первый задаёт 100 Мбит/с, TBF и HTB с flower VID, TCP 10/30/50/80/95 Мбит/с и соответствующие цели stress-ng на двух vCPU. Сверяйте достигнутую скорость iperf, счётчики классов и потери. Второй создаёт краткие SSH и HTTP внутри control, память и диск. Для отдельных серий после vm/session.sh 20 load используйте tests/recovery/events.sh short20, затем long20 для 300 с, tests/driver/buffer.sh 20 на отдельном запуске. Все эти серии требуют исправного ядра.

В init_net работают модуль, daemon и генератор с host network. a67pi соединён только с trunk моста br0 в a67sw. VLAN filtering включён, default PVID 0, snooping выключен. На access VID 20 находятся a67gm с ptp4l free_running и a67rx с независимым разбором пакетов, VID 10 ведёт в a67ctrl. Профиль baseline задаёт untagged PVID. На Mac нет сетевого моста. Включение NAT одновременно с экспериментом блокируется проверками интерфейсов. Физический SPAN не выполнялся.

На Mac `python3 tools/table.py > state/results.csv` обрабатывает сводки в exchange, `python3 tools/plot.py` выводит SVG по сохранённому docs/results/packets.csv. Полные снимки внутри гостя перезаписываются при следующем коротком захвате. Для повторного разбора сохраните их до следующего теста.

## Остановка

В госте выполните `./audioctl lab down` из /root/a67. На Mac выполните `vm/stop.sh` и дождитесь завершения процесса. При вынужденной остановке файл force-stop блокирует обычный повторный запуск. Аварийные direct и rescue требуют подготовленных vmlinuz и initrd.img, rescue.raw и соответствующего корневого раздела. Они не нужны для штатного создания. vm/repair.sh применялся только к отключённому образу проекта в отдельном rescue с проверенным смещением ext4 134217728. Не применять к работающей ВМ или произвольному образу. Для новых серий предпочтителен чистый гость. Только после сохранения результатов команда `vm/destroy.sh --confirm` удаляет весь принадлежащий проекту state/vm, включая обмен. В этой работе она не выполнялась.
