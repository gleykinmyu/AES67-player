# AES67 Audio Server · журнал этапа 5

База origin/main 79ba505, ветка feature/player-runtime-v1. Состояние на 21.12.2026. [Испытания на Pi](pi-validation.md) продолжены пилотной установкой 7e08489. В работе новый проигрыватель. В рабочей папке изначально отсутствовал клон. Git fetch выполнен в новом репозитории. Локальный поиск не обнаружил другую копию с этим origin, bundle проекта и iptv-common-ui.zip. SHA 78f2013 и 8236f0a отсутствуют. Исследования lab, experiments и исходный профиль сохранены без изменений. Публикации не было.

Windows AMD64, Python 3.12.10, LLVM MinGW 23.1.6, CMake 4.4.0, FFmpeg 8.1.2. WSL2 и Docker Desktop на хосте отсутствуют. Альтернативный стенд — QEMU AArch64 virt и x86-64 pc без NIC, ядра Debian 6.1.0-50-cloud-amd64, 6.1.0-50-cloud-arm64 и 6.1.0-50-arm64 с snd-aloop, библиотеки Bookworm, временный initramfs, Docker Engine 27.5.1 внутри гостя. Кросс-компилятор Zig 0.14.1, GNU ABI 2.36. Измерения времени под эмуляцией для оценки Pi непригодны.

## Как читать статусы

PASS относится только к указанному сценарию. PARTIAL обозначает проверенную часть с перечисленным пробелом. BLOCKED означает отсутствие стенда или согласованного окна. Матрица не даёт допуска к эксплуатации. Команды в [руководстве](runtime-v1.md), результаты в [протоколе](stage5-results.md). В таблицах сокращение T обозначает каталог player/tests, R — player/runtime.hpp и player/runtime.cpp, S — player/service.py, UI — common/ui, API — player/web.py.

## Решения продукта

| № | Реализация | Проверка и результат | Ограничение |
|---|---|---|---|
| 1 | player/model.py, S | T/test_api.py PASS | Ссылка на блок в пределах шоу |
| 2 | UI, S | T/test_api.py, T/test_browser.py PARTIAL | Проверены копирование, назначение, удаление с зависимостями в двух шоу и фильтр свободных блоков. Не все действия автоматизированы |
| 3 | common/audio.cpp, R | T/capture.cpp, T/scenarios.cpp PASS | PCM без DSP приёмника |
| 4 | R, S | T/scenarios.cpp, T/test_api.py PASS | Доступность зависит от носителя |
| 5 | R | T/scenarios.cpp PASS | Проверены цикл и выбор по времени, 180 выборок на 90 треках в T/test_playlist.py |
| 6 | common/audio.cpp | T/pcm_check.py PASS | Ограничение по отсчётам, не dBTP |
| 7 | player/config.hpp, UI | T/test_browser.py PARTIAL | В Chrome проверена очистка ручного триггера при удалении блока. Сложные связи не проверены на площадке |
| 8 | player/media.cpp, analyse.cpp, common/storage.py | T/decode.cpp, T/formats.py PARTIAL | Нет физического извлечения, сырой AAC с padding |
| 9 | player/mqtt.py | T/test_mqtt.py PARTIAL | Два локальных брокера, независимые ACL и TLS, без внешних серверов |
| 10 | player/mqtt.py | T/test_mqtt.py PASS | MQTT 5, ACL тестовой конфигурации |
| 11 | S, player/mqtt.py | T/test_mqtt.py PASS | Арбитраж остаётся внешним |
| 12 | R | T/scenarios.cpp PASS | 21 комбинация и повтор речи |
| 13 | player/mqtt.py | T/ha_fixture.py и T/test_mqtt.py PARTIAL | HA Discovery в Docker, WB только контракт |
| 14 | player/model.py | T/test_mqtt.py PARTIAL | Смена системных ID требует перезапуска Control |
| 15 | standalone | T/ha_fixture.py PASS | Резерв вынесен из v1 |
| 16 | S, R, UI | T/test_api.py PARTIAL | Нет выбора корня конфигурации в панели |
| 17 | R | T/test_boot.py, T/test_runtime.py PARTIAL | Сбои питания на носителе не воспроизведены |
| 18 | common/diagnostics.py | T/test_diagnostics.py PARTIAL | Источник данных RTP проверяется отдельно |
| 19 | player/live.yaml, transport.sh, R | T/scenarios.cpp PARTIAL | На Pi измерены PTP и исходящий RTP с музыкой по всем восьми каналам. Не проверены trunk и приёмник |
| 20 | player/ipc.hpp, ipc.py, R | T/test_runtime.py и ARM64 PASS | На Windows тестовый TCP только loopback |
| 21 | API, common | T/test_api.py PASS | Проверена одна инсталляция |
| 22 | S, player/packages.py | T/test_package.py PARTIAL | Полный перенос секретов исключён |
| 23 | S, API | T/test_api.py PASS | MQTT не активирует шоу |
| 24 | common/host_agent.py | T/test_host.py PARTIAL | QEMU ARM64 с NetworkManager и перезапуском Control. Нет управления Wi-Fi и SSH |
| 25 | API | T/test_api.py PARTIAL | Предварительная проверка пакета и экспорт синхронны, подтверждённый импорт через UI в фоне |
| 26 | common/auth.py | T/test_api.py PARTIAL | Проверены подсети и отзыв после рестарта в T/test_auth.py. Конфигурация токенам закрыта |
| 27 | UI | T/test_browser.py PARTIAL | Адаптация панели проекта без общего архива |
| 28 | audioctl, install.sh, uninstall.sh | docker compose config PARTIAL | На Pi установка и удаление приложения. Нет автоматической установки модуля и полного обновления |

## Решения движка

| № | Код | Результат и граница |
|---|---|---|
| 1 | CMakeLists.txt, common/audio.hpp | PASS, отдельная библиотека и процесс, T/capture.cpp |
| 2 | R, common/sink.hpp | PARTIAL, 64 блока, 32 голоса, переносимое ядро с переменным числом выходов, Runtime v1 фиксирует 8 |
| 3 | player/media.cpp, config.hpp | PARTIAL, T/decode.cpp, T/formats.py. Потоки с отдельными очередями на 2 с и подготовкой 500 мс, T/stall.cpp проверяет зависание, нет полного планировщика USB |
| 4 | R, player/config.hpp | PARTIAL, T/scenarios.cpp. Сохраняется позиция неизменённых источников, закрытие маршрута за 240 кадров. При другой структуре треков требуется новый запуск |
| 5 | common/audio.cpp, player/analyse.cpp | PASS, T/pcm_check.py и измерение LUFS ARM64, точность независимого True Peak не проверена |
| 6 | R, common/queue.hpp | PARTIAL, T/rtcheck.cpp. Перехваты вызовов в статически слинкованных объектах, внешние DSO не охвачены |
| 7 | R, player/config.hpp | PARTIAL, T/rtcheck.cpp, T/scenarios.cpp. Ограничения пулов заданы при сборке, нет точного RSS |
| 8 | player/ipc.hpp, R | PARTIAL, T/test_runtime.py. Нумерация событий и снимки, кэш на экземпляр, нет полной истории исполнения |
| 9 | R, S | PARTIAL, T/scenarios.cpp и T/test_api.py. Пакет до 16, граница до фрейма, RTP latency не измерена |
| 10 | S, player/config.hpp | PARTIAL, T/test_api.py. Черновик и последние 10, не все изменения сглаживаются |
| 11 | common/diagnostics.py | PARTIAL, T/test_diagnostics.py. Метрики без аудио, нет непрерывного мониторинга GM |
| 12 | R, player/config.hpp | PARTIAL, T/test_runtime.py. Атомарный снимок CRC32 и предыдущая копия, выбор USB для активной редакции, SQLite остаётся внутри |
| 13 | R, common/sink.hpp | PARTIAL, T/test_boot.py и ALSA null. snd-aloop ARM64, после SIGSTOP 250 мс XRUN 0→1, музыка играет, речь interrupted. Нет доказательства восстановления RAVENNA |
| 14 | player/rtp.py | BLOCKED для Radius, T/test_diagnostics.py проверяет арифметику |
| 15 | player/live.yaml | BLOCKED для 24/72 ч реального тракта. Координатор и резерв отложены |

## Приёмка

Из 33 сценариев пройдены 25, частично проверены 5, заблокированы 2, отложен 1. Подробности по ARM64 и отдельным испытаниям приведены в [протоколе Pi](pi-validation.md).

| ID | Статус | Код и доказательство | Факт и оставшаяся проверка |
|---|---|---|---|
| A01 | PASS | R, T/test_runtime.py, T/pcm_check.py | Сохраняется процесс, первые 720 кадров тишины включая lookahead, только назначенные выходы |
| A02 | PASS | S, T/test_api.py | 2, 4, 6 показывают одну позицию, после отделения сцены 2 остальные продолжают |
| A03 | PASS | R, T/scenarios.cpp, T/test_speech.py | 1000 замен и повтор, сверка PCM и событий при двух разных ID и дубле |
| A04 | PASS | R, T/scenarios.cpp | 7×3, PLAY после паузы отличается от RESUME |
| A05 | PASS | R, T/scenarios.cpp, T/test_playlist.py | Плейлист 3+1+3 с, повтор файла, границы seek, пересчёт суммарной позиции, loop и STOP |
| A06 | PASS | R, T/scenarios.cpp, T/duck.cpp, T/test_isolation.py | Два триггера, отдельные DUCK, MUTE и OFF, Hold и Release после последнего, проверка по PCM |
| A07 | PASS | common/audio.cpp, T/capture.cpp, T/pcm_check.py | Сумма 2.0, защита, задержка 240, сохранение соседних каналов |
| A08 | PASS | player/media.cpp, T/formats.py | T/matrix.py, T/decode.cpp, T/test_continuity.py. На ARM64 60/60, seek, LUFS и SHA-256, отключение коррекции. Сырой AAC включает дополнение кодировщика |
| A09 | PASS | R, T/test_browser.py, T/test_mqtt.py, T/test_isolation.py | Остановка процесса команд во время речи и музыки. Один старт, ровно один фрагмент речи, возврат уровня и совпадение 4800 отсчётов соседнего канала после цикла |
| F01 | PARTIAL | common/storage.py, T/test_api.py | Внутреннее хранилище, проверка ссылок и защиты путей в T/test_storage.py. RAM через Docker tmpfs подтверждена. Физический USB не проверен |
| F02 | PASS | common/storage.py, T/test_api.py | T/test_continuity.py, T/test_versions.py, T/test_browser.py. Переименование во время PLAY, замена со следующего старта, два проекта в списке, отказ удаления и отмена в UI |
| F03 | PARTIAL | player/config.hpp, T/test_runtime.py | T/test_versions.py изолирует повреждение, возврат после применения исправного файла, T/test_versions.py также проверяет пропуск недоступного трека и его возврат после восстановления каталога. Физический носитель не испытан |
| F04 | PASS | player/packages.py, T/test_package.py | T/test_continuity.py. Конфликт messages/1, отказ подтверждённого импорта, сохранены сцены и позиция активного блока |
| F05 | PASS | S, T/test_api.py | T/test_continuity.py, T/scenarios.cpp. Ошибка подготовки сохраняет старый блок, затухание проверено по PCM. На Pi при переключении без сигнала 15 000 RTP без потерь |
| F06 | PASS | S, T/test_api.py | Два запроса с одной редакцией дают 200 и 409, сохранение SQLite |
| F07 | PASS | R, player/bootstrap.py, T/test_bootstrap.py | Том tmpfs в ARM64, сохранение и сверка копии, размонтирование, оба режима и ошибочный bootstrap. Без физического USB |
| F08 | PASS | R, T/test_boot.py | Принудительное завершение Runtime, восстановление позиции, уровня и Mute. Генератор и речь не повторяются. Физическое питание не отключалось |
| M01 | PASS | player/mqtt.py, T/test_mqtt.py | Два внешних тестовых процесса с ACL и TLS. Встроенный Compose broker на ARM64, запрет анонимного доступа, проверка ACL MQTT 5 |
| M02 | PASS | player/mqtt.py, T/test_mqtt.py | Retained до и после подписки, LWT, reconnect, рестарт, повтор PLAY |
| M03 | PARTIAL | T/ha_fixture.py, T/test_mqtt.py | 13 сущностей в HA, физический WB недоступен |
| M04 | PASS | S, T/test_mqtt.py | Разные ошибки ID, отсутствует команда активации шоу |
| S01 | PASS | common/auth.py, T/test_api.py | Закрытие WSS после выхода, оба срока проверены в T/test_auth.py, бездействие в открытом WSS проверено с сокращённым таймером |
| S02 | PASS | common/auth.py, S, T/test_api.py | Ограничение чтения и управления, все сцены общего блока, отзыв и Origin |
| S03 | PASS | common/storage.py, API | T/test_api.py. Во время импорта закрыты WSS и сессия. Повторный вход показывает завершение, frame растёт, drops не увеличивается. Рестарт Control во время задания вне проверки |
| S04 | PASS | UI, T/test_browser.py, T/scenarios.cpp | Матрица на 390 и 1440, длинное имя. Мобильный индикатор, ручной стоп и таймер. Превью WAV в браузере с muted без старта Runtime-блока |
| S05 | PASS | common/diagnostics.py, T/test_diagnostics.py | Повтор, снятие, квитирование, ZIP только телеметрии |
| S06 | PASS | common/host_agent.py, T/test_host.py | T/network_vm.py. Изолированная ARM64 ВМ, настоящий NetworkManager, перезапуск Control, автоматическое удаление неподтверждённого VLAN. Маршрут SSH не изменяется |
| S07 | PASS | audioctl, player/packages.py, T/test_package.py | Pi, чистая установка приложения из подготовленных образов и повтор, четыре экспорта, импорт, сброс и удаление с сохранением медиа |
| S08 | NOT TESTED | audioctl | Подписанное обновление отложено по ENGINE |
| N01 | BLOCKED | player/live.yaml, common/host_agent.py | Нужен изолированный trunk, Access и контроль VLAN с зеркала |
| N02 | PARTIAL | R, ALSA null в QEMU | Без признака Lock команда отклонена, с ним принята, при потере музыка продолжилась. На Pi подтверждён Lock. T/ptp_null.py отдельно проверяет потерю признака на 1/5/30/300 с без отложенного старта. Смена GM и физические обрывы не проверены |
| N03 | BLOCKED | player/transport.sh | Требуется согласованное окно и свободные входы Radius |
| N04 | PARTIAL | T/bench.cpp, player/rtp.py | Null 2 ч, длительность PASS, строгий бюджет Windows FAIL, 26 из 1 440 000 блоков дольше 5 мс. На Pi 15 с тишины, затем отдельные окна 50 и 20 с музыки без потерь. Нужен долгий прогон с DSP |
