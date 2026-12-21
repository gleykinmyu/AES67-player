# Зависимости и условия поставки

Техническая инвентаризация ARM64, не заключение о праве распространения устройства. Проверки gst-inspect-1.0, dpkg-query, /usr/share/doc/*/copyright и ffmpeg -L внутри тестового образа. Полный транзитивный аудит, патенты кодеков, лицензии RAVENNA и образа поставки остаются отдельной задачей.

| Компонент | Что подтверждено |
|---|---|
| [miniaudio 0.11.23](https://github.com/mackron/miniaudio/blob/0.11.23/miniaudio.h) | выбор public domain или MIT-0. Для повторного использования фиксировать MIT-0 и сверять уведомления встроенных декодеров |
| [GStreamer](https://gstreamer.freedesktop.org/documentation/frequently-asked-questions/licensing.html) 1.26.2 | LGPL в метаданных filesrc, decodebin, audioconvert, audioresample, audiomixer, audiointerleave, tee, queue, volume, level, audiotestsrc, audiomixmatrix, alsasink, wavparse, flacdec, avdec_aac, vorbisdec, opusdec, mpg123audiodec, aiffparse |
| Debian libasound2t64 1.2.14 | LGPL-2.1+ |
| Декодеры | libvorbis0a и libopus0 BSD-3-Clause, src/libFLAC BSD-3-Clause с отдельными файлами, libmpg123 LGPL-2.1. Автовыбор decodebin не трассировался по каждому файлу |
| [FFmpeg](https://ffmpeg.org/legal.html) 7.1.6 | конкретный ffmpeg -L сообщает GPL-2+. Применён для генерации, ebur128 и alimiter. Проверять конфигурацию libavcodec и кодеков при поставке, LGPL метка avdec_aac их не покрывает |
| [Liquidsoap](https://github.com/savonet/liquidsoap) | GPL-2+ в Debian, дополнительные библиотеки и плагины требуют отдельного учёта |
| LADSPA Fast Lookahead Limiter 1913 | обёртка GStreamer LGPL, swh-plugins GPL-2+. Найден стереовход и стереовыход, Limit, Input Gain и Attenuation. В продукт не включён |

До коммерческого тиражирования составить перечень файлов поставки и соответствующих исходников, уведомлений, версий и настроек сборки. Импорт вне критического потока облегчает сопровождение. Само разделение процессов не снимает обязанностей при распространении бинарников. В архив ветки не входят сторонние бинарники и медиаданные.
