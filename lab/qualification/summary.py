"""One-pass correlation of sidecar logs. Never issue a qualification verdict."""

import argparse
from contextlib import ExitStack
import json
import sys

SECOND = 1_000_000_000
REASONS = {
    "first_block": "первый блок не равен 1",
    "observer_changed": "сменился наблюдатель",
    "start_changed": "сменилось время начала приёма",
    "end_not_increasing": "конец блока не продвинулся",
    "block_gap": "пропущен номер блока",
    "block_repeated": "повтор номера блока",
    "block_reversed": "номер блока уменьшился",
    "gaps_reset": "сброшен счётчик разрывов",
    "errors_reset": "уменьшился счётчик ошибок канала",
    "future_at_check": "время конца блока впереди часов TX при проверке",
    "late_at_check": "возраст при проверке ≥ 1 с",
    "future_at_publish": "время конца блока впереди часов TX при публикации",
    "late_at_publish": "возраст при публикации ≥ 1 с",
}


def integers(row, fields):
    return all(type(row.get(k)) is int for k in fields.split())


def validate(row, channel):
    if not isinstance(row, dict):
        return False
    event = row.get("event")
    if channel == "clock":
        return event == "clock_error" or (
            event == "clock"
            and integers(row, "wallNs lowNs highNs")
            and row["lowNs"] <= row["highNs"]
        )
    if not integers(row, "wallNs monoNs"):
        return False
    if event in ("start", "stop"):
        return isinstance(row.get("reason"), str)
    if event != channel or not integers(row, "block endNs") or row["block"] < 1:
        return False
    if channel == "send":
        return integers(row, "flushedNs flushNs") and row["flushNs"] >= 0
    if "offsetLowNs" in row or "offsetHighNs" in row:
        if (
            not integers(row, "offsetLowNs offsetHighNs")
            or row["offsetLowNs"] > row["offsetHighNs"]
        ):
            return False
    return (
        integers(row, "checkedNs publishedNs writeNs deliveryErrors gaps")
        and min(row["writeNs"], row["deliveryErrors"], row["gaps"]) >= 0
        and isinstance(row.get("errors"), list)
        and len(row["errors"]) == 8
        and all(type(n) is int and n >= 0 for n in row["errors"])
        and isinstance(row.get("reasons"), list)
        and all(isinstance(reason, str) for reason in row["reasons"])
    )


def unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate key")
    return fields


def rows(stream, channel):
    for number, line in enumerate(stream, 1):
        try:
            row = json.loads(line, object_pairs_hook=unique)
            if validate(row, channel):
                yield row
                continue
        except (ValueError, RecursionError):
            pass
        raise ValueError(
            f"В журнале {channel} в строке {number} повреждён JSON или формат записи"
        )


def ms(ns):
    return f"{ns / 1_000_000:.6f}"


def age_ns(tx, field):
    # Match the relay's upper age bound. Keep raw RX endNs for pairing.
    return tx[field] - tx["endNs"] + tx.get("offsetHighNs", 0)


def measurements(tx, rx, old_tx, old_rx):
    values = []
    if rx:
        values.extend(
            [
                ("RX от конца блока до отправки", rx["wallNs"] - rx["endNs"]),
                ("RX запись в канал", rx["flushNs"]),
            ]
        )
    if tx:
        values.extend(
            [
                ("TX возраст на входе", age_ns(tx, "wallNs")),
                ("TX от входа до проверки", tx["checkedNs"] - tx["wallNs"]),
                ("TX возраст при проверке", age_ns(tx, "checkedNs")),
                ("TX возраст при публикации", age_ns(tx, "publishedNs")),
                (
                    "TX от проверки до публикации по системным часам",
                    tx["publishedNs"] - tx["checkedNs"],
                ),
                ("TX длительность записи по монотонным часам", tx["writeNs"]),
            ]
        )
    for name, row, old in (("RX", rx, old_rx), ("TX", tx, old_tx)):
        if row and old:
            mono = row["monoNs"] - old["monoNs"]
            wall = row["wallNs"] - old["wallNs"]
            values.append((f"{name} интервал по монотонным часам", mono))
            values.append(
                (
                    f"{name} разность интервалов системных и монотонных часов",
                    wall - mono,
                )
            )
    if tx:
        yield f"TX deliveryErrors={tx['deliveryErrors']}, gaps={tx['gaps']}, ошибки каналов {tx['errors']}."
        if "offsetHighNs" in tx:
            yield (
                "При проверке использованы границы RX−TX "
                f"[{ms(tx['offsetLowNs'])}, {ms(tx['offsetHighNs'])}] мс. "
                "Показана верхняя оценка возраста отчёта."
            )
    for label, ns in values:
        yield f"{label} {ms(ns)} мс."


def clock_detail(stream, tx, rx):
    if stream is None:
        if tx and "offsetHighNs" in tx:
            return "Отдельный журнал часов не передан."
        return "Границ часов нет. Задержку между узлами оценить нельзя."
    best = None
    latest = None
    count = 0
    for row in rows(stream, "clock"):
        if row["event"] == "clock_error":
            count += 1
            continue
        latest = row["wallNs"]
        if tx and 0 <= tx["wallNs"] - row["wallNs"] <= 30 * SECOND:
            if not best or row["wallNs"] >= best["wallNs"]:
                best = row
    suffix = f" Ошибок измерения часов {count}."
    if count:
        suffix += " Время ошибки часов неизвестно. После последнего замера границы смещения не подтверждены."
    if not best or not rx:
        return "Нет пары с предшествующей оценкой часов не старше 30 с." + suffix
    if count and tx["wallNs"] > latest:
        return "Блок получен после последнего замера. Задержка не рассчитана." + suffix
    delta = tx["wallNs"] - rx["wallNs"]
    low, high = best["lowNs"], best["highNs"]
    bounds = f"Границы RX−TX [{ms(low)}, {ms(high)}] мс. "
    if delta + high < 0:
        return (
            bounds
            + "Оценки часов несовместимы с порядком событий. Задержку оценить нельзя."
            + suffix
        )
    return (
        bounds
        + f"Оценка от отправки RX до входа TX [{ms(max(0,delta + low))}, {ms(delta + high)}] мс."
        + suffix
    )


def anomalies(tx, rx, old_tx, old_rx):
    if not tx:
        yield "нет соответствующей записи TX"
    if not rx:
        yield "нет соответствующей отправки RX"
    for name, row, prev in (("TX", tx, old_tx), ("RX", rx, old_rx)):
        if not row:
            continue
        if row["block"] != (prev["block"] + 1 if prev else 1):
            yield f"{name} нарушена последовательность блоков"
        if prev and (row["endNs"] <= prev["endNs"] or row["monoNs"] < prev["monoNs"]):
            yield f"{name} нарушена последовательность времени"
    if not tx:
        return
    flags = list(tx["reasons"])
    for stage, field in (("check", "checkedNs"), ("publish", "publishedNs")):
        age = age_ns(tx, field)
        if age < 0:
            flags.append("future_at_" + stage)
        elif age >= SECOND:
            flags.append("late_at_" + stage)
    for flag in dict.fromkeys(flags):
        yield f"{flag} ({REASONS.get(flag, 'неизвестная причина')})"
    if tx["deliveryErrors"] != (old_tx["deliveryErrors"] if old_tx else 0):
        yield "изменился счётчик ошибок доставки"
    if tx["gaps"] or any(tx["errors"]):
        yield "приёмник сообщает разрывы или ошибки каналов"


def summarize(tx_stream, rx_stream, clock=None):
    notes = []
    stops = {}

    def records(stream, channel):
        started = False
        for row in rows(stream, channel):
            if channel in stops:
                raise ValueError(f"В журнале {channel} есть данные после stop")
            if row["event"] == "start":
                if started:
                    raise ValueError(f"В журнале {channel} повторный start")
                started = True
            elif row["event"] == "stop":
                stops[channel] = row["reason"]
            else:
                if not started:
                    notes.append(f"В журнале {channel} отсутствует start")
                    started = True
                yield row

    left, right = records(tx_stream, "receive"), records(rx_stream, "send")
    old_tx = old_rx = first = None
    pairs = unmatched = 0
    try:
        tx, rx = next(left, None), next(right, None)
        while tx or rx:
            a, b = tx, rx
            if a and b:
                if a["block"] < b["block"]:
                    b = None
                elif a["block"] > b["block"]:
                    a = None
            issues = list(anomalies(a, b, old_tx, old_rx))
            mismatch = a and b and a["endNs"] != b["endNs"]
            if mismatch:
                issues.append("разные endNs у одного номера блока")
                unmatched += 2
            elif a and b:
                pairs += 1
            else:
                unmatched += 1
            if issues and not first:
                first = (a, None if mismatch else b, old_tx, old_rx)
                notes.append(
                    f"Первый наблюдаемый сбой, блок {(a or b)['block']} — "
                    + ", ".join(issues)
                )
            if a:
                old_tx, tx = tx, next(left, None)
            if b:
                old_rx, rx = rx, next(right, None)
    except ValueError as exc:
        notes.append(str(exc))
    if not pairs:
        notes.append("Нет сопоставленных блоков.")
    for channel in ("receive", "send"):
        if channel not in stops:
            notes.append(f"В журнале {channel} отсутствует stop или журнал неполон")
        elif stops[channel] != "terminated":
            last = old_tx if channel == "receive" else old_rx
            notes.append(
                f"В журнале {channel} stop {stops[channel]} после блока {last['block'] if last else '—'}"
            )
            if channel == "receive" and stops[channel] == "eof" and last:
                notes.append("Закрытие канала учитывается отдельно от ошибок до EOF.")
    if not first and old_tx and old_rx and old_tx["block"] == old_rx["block"]:
        first = (old_tx, old_rx, None, None)
    a, b, prev_a, prev_b = first or (None,) * 4
    try:
        timing = clock_detail(clock, a, b)
    except ValueError as exc:
        notes.append(str(exc))
        timing = "Границы часов недостоверны."
    lines = [
        f"Сопоставлено блоков {pairs}, без пары {unmatched}.",
        *(notes or ["В сопоставленных строках нарушений доставки не обнаружено."]),
        *([f"Измерения для блока {(a or b)['block']}."] if a or b else []),
        *measurements(a, b, prev_a, prev_b),
        timing,
        "Измерения не доказывают причину задержки или сбой SSH. Это не итог квалификации.",
    ]
    return int(bool(notes)), "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Сопоставление журналов доставки BE-008"
    )
    parser.add_argument("tx")
    parser.add_argument("--send", required=True)
    parser.add_argument("--clock")
    args = parser.parse_args(argv)
    try:
        with ExitStack() as files:

            def read(path):
                return files.enter_context(open(path, "rb"))

            code, report = summarize(
                read(args.tx), read(args.send), read(args.clock) if args.clock else None
            )
    except OSError as exc:
        print(f"Ошибка чтения журнала, код {exc.errno}.", file=sys.stderr)
        return 2
    print(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
