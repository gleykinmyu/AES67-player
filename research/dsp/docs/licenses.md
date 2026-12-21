# Состав сборки и лицензии

Экспериментальные исходники и результаты поставляются без деревьев upstream, статических архивов и исполняемых файлов. [deps.lock](../deps.lock) содержит полные Git SHA всех девяти деревьев. Проверены HEAD и отсутствие изменений каждого checkout. Пакетные компоненты Debian идентифицируются версиями поставщика из [WSL](../results/amd64/versions.txt) и [Pi](../results/aarch64/versions.txt). Подменять их SHA произвольного upstream-тега нельзя.

| Компонент | Версия или ревизия | Лицензия и роль |
|---|---|---|
| [LSP DSP Units](https://github.com/lsp-plugins/lsp-dsp-units/tree/bb4648b8ceb58268dd9a3cf049aec7d4830b0831) | 1.0.40, bb4648b8 | LGPL-3.0-or-later, динамика, задержка, измерения |
| [LSP DSP Lib](https://github.com/lsp-plugins/lsp-dsp-lib/tree/8a26f7c3fb6826793fb766eb5a4ccd25af7f85d3) | 1.1.3, 8a26f7c3 | LGPL-3.0-or-later, векторные операции |
| LSP common, lltl, runtime | 1.0.51 ceb936a4, 1.0.35 131306b0, 1.0.38 e7e05ca9 | LGPL-3.0-or-later, код common и пути заголовков |
| [Signalsmith Basics](https://github.com/Signalsmith-Audio/basics/tree/369e906e03760ec219d07b06fa06dc4fd099f377) | 369e906e, 30.09.2026 | MIT для лимитера, встроенный [STFX](https://github.com/Signalsmith-Audio/basics/blob/369e906e03760ec219d07b06fa06dc4fd099f377/include/stfx/stfx-library.h) помечен Boost Software License |
| [Signalsmith DSP](https://github.com/Signalsmith-Audio/dsp/tree/2d20161915e733f117545c6be8cd3275a739a1e3) | 1.7.1, 2d201619 | MIT, задержки и огибающие |
| [libebur128](https://github.com/jiixyj/libebur128/tree/1f3fc73c9526c462405613e4fedca5d0f9fad9fc) | заголовок 1.2.6, 1f3fc73c от 19.11.2026 | MIT, C и pthread_once |
| [miniaudio](https://github.com/mackron/miniaudio/tree/f40cf03f80cdb7e741d43e53b7e706e8c1394bcf) | 0.11.23, f40cf03f | на выбор Public Domain или MIT No Attribution, один C translation unit |
| [FFmpeg](https://ffmpeg.org/legal.html) | Debian 7.1.6-0+deb13u1, avformat 61.7.103, avcodec 61.19.101, avutil 59.39.100, swresample 5.3.100 | пакет стенда собран с --enable-gpl. Условия зависят от конфигурации |
| ALSA lib, SQLite | 1.2.14, 3.46.1 | LGPL для libasound, SQLite public domain. База создаётся из Python |

Сборка на обеих архитектурах без GUI и хоста плагинов. LSP требует больше единиц трансляции и ручного подбора зависимостей, даже для Sidechain подтягиваются Equalizer и Convolver. Серия LSP зафиксирована на выпусках 19.12.2026. Описание API в заголовках полезно, семантику release и гейта пришлось сверять с реализацией. Signalsmith подключается заголовками с DSP и STFX. Есть предупреждения GCC о типах без внешнего связывания. libebur128 имеет компактный C API. Даты коммитов отражают проверенный снимок, срок поддержки не установлен.

Исследовательская сборка статически объединяет части поставщиков. Перед распространением бинарного продукта потребуется отдельный аудит, включая выбранные модули FFmpeg, способ связывания LSP, лицензии вложенных заголовков, тексты уведомлений и возможность замены библиотек. Для P сам алгоритм не требует LSP, но текущий сравнительный адаптер использует LSP Delay для сухой ветви.

Инструменты на AMD64 — Debian WSL2, GCC 14.2.0, CMake 3.31.6, Python 3.13.5, NumPy 2.2.4, SciPy 1.15.3, Matplotlib 3.10.1+dfsg1, eSpeak NG 1.52.0, Valgrind 3.24.0. Они служат сборке, измерению и генерации тестов. Распространение этих инструментов в образе продукта не предполагается.
