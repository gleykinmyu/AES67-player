import json
import unittest

from lab.qualification.summary import SECOND, summarize


def row(block, event="receive", **changes):
    end = SECOND * (100 + block)
    wall = end + (50_000_000 if event == "receive" else 40_000_000)
    data = dict(event=event, block=block, endNs=end, wallNs=wall, monoNs=wall)
    if event == "receive":
        data.update(
            checkedNs=wall,
            publishedNs=wall + 1000,
            writeNs=1000,
            deliveryErrors=0,
            reasons=[],
            gaps=0,
            errors=[0] * 8,
        )
    else:
        data.update(flushedNs=wall + 100, flushNs=100)
    return dict(data, **changes)


def log(*items, stop="terminated"):
    yield json.dumps(dict(event="start", reason="start", wallNs=1, monoNs=1))
    for item in items:
        yield json.dumps(item)
    if stop:
        yield json.dumps(
            dict(event="stop", reason=stop, wallNs=200 * SECOND, monoNs=200 * SECOND)
        )


def clock(age):
    return [
        json.dumps(
            dict(
                event="clock",
                wallNs=row(1)["wallNs"] - age,
                lowNs=-2_000_000,
                highNs=3_000_000,
            )
        )
    ]


class SummaryTest(unittest.TestCase):
    def test_corrected_age_keeps_original_pair(self):
        end = row(1)["endNs"]
        rx = row(1, "send", wallNs=end + 4_444_837)
        tx = row(
            1,
            wallNs=end - 490_271,
            checkedNs=end - 380_928,
            publishedNs=end - 48_896,
        )
        code, report = summarize(log(tx), log(rx))
        self.assertEqual(code, 1)
        self.assertIn("future_at_check", report)
        tx.update(offsetLowNs=5_105_031, offsetHighNs=5_431_295)
        code, report = summarize(log(tx), log(rx))
        self.assertEqual(code, 0)
        for label in [
            "Сопоставлено блоков 1, без пары 0",
            "[5.105031, 5.431295]",
            "TX возраст на входе 4.941024",
            "TX возраст при проверке 5.050367",
            "TX возраст при публикации 5.382399",
        ]:
            self.assertIn(label, report)

    def test_offset_boundaries(self):
        for high in (-3_000_000, 4_000_000):
            end = row(1)["endNs"] - high
            for checked, published, flag in [
                (-1, 0, "future_at_check"),
                (0, SECOND - 1, None),
                (SECOND - 1, SECOND, "late_at_publish"),
                (SECOND, SECOND, "late_at_check"),
            ]:
                tx = row(
                    1,
                    offsetLowNs=high - 100_000,
                    offsetHighNs=high,
                    checkedNs=end + checked,
                    publishedNs=end + published,
                )
                code, report = summarize(log(tx), log(row(1, "send")))
                self.assertEqual(code, int(flag is not None))
                if flag:
                    self.assertIn(flag, report)

    def test_invalid_offsets(self):
        for changes in [
            dict(offsetLowNs=0),
            dict(offsetHighNs=1),
            dict(offsetLowNs=1, offsetHighNs=0),
            dict(offsetLowNs=False, offsetHighNs=0),
        ]:
            code, report = summarize(log(row(1, **changes)), log(row(1, "send")))
            self.assertEqual(code, 1)
            self.assertIn("формат записи", report)

    def test_boundaries(self):
        for age, expected in [(-1, 1), (0, 0), (SECOND - 1, 0), (SECOND, 1)]:
            end = row(1)["endNs"]
            tx = row(1, checkedNs=end + age, publishedNs=end + age)
            code, report = summarize(log(tx), log(row(1, "send")))
            self.assertEqual(code, expected)
            self.assertNotIn("PASS", report)

    def test_clock(self):
        for age, valid in [
            (0, True),
            (30 * SECOND, True),
            (30 * SECOND + 1, False),
            (-1, False),
        ]:
            code, report = summarize(log(row(1)), log(row(1, "send")), clock(age))
            self.assertEqual(code, 0)
            self.assertEqual("[8.000000, 13.000000]" in report, valid)

    def test_first_and_eof(self):
        tx = row(
            2, deliveryErrors=1, reasons=["late_at_publish"], publishedNs=103 * SECOND
        )
        code, report = summarize(
            log(row(1), tx, row(3, deliveryErrors=1), stop="eof"),
            log(*(row(i, "send") for i in range(1, 4))),
        )
        self.assertEqual(code, 1)
        for text in [
            "блок 2",
            "late_at_publish",
            "deliveryErrors=1",
            "eof после блока 3",
            "отдельно",
            "монотонным",
        ]:
            self.assertIn(text, report)

    def test_absent_and_different(self):
        for send, text in [
            (log(row(2, "send")), "нет соответствующей отправки"),
            (log(row(1, "send", endNs=1)), "разные endNs"),
            (log(row(1, "send"), stop=None), "отсутствует stop"),
            (log(row(1, "send"), stop="invalid"), "invalid"),
            (iter(["{"]), "повреждён JSON"),
            (log(row(1, "send", blockField=1, wallNs=False)), "формат записи"),
        ]:
            result, report = summarize(log(row(1)), send)
            self.assertEqual(result, 1)
            self.assertIn(text, report)

    def test_resync(self):
        code, report = summarize(
            log(row(1), row(3)), log(*(row(i, "send") for i in (1, 2, 3)))
        )
        self.assertEqual(code, 1)
        self.assertIn("Сопоставлено блоков 2, без пары 1", report)
        self.assertIn("блок 2", report)

    def test_malformed_clock(self):
        self.assertEqual(summarize(log(row(1)), log(row(1, "send")), ["{"])[0], 1)

    def test_clock_error_after_last_sample(self):
        data = clock(1) + [json.dumps({"event": "clock_error"})]
        _, report = summarize(log(row(1)), log(row(1, "send")), data)
        self.assertIn("Задержка не рассчитана", report)
        self.assertNotIn("Оценка от отправки", report)
        data.insert(1, clock(-1)[0])
        _, report = summarize(log(row(1)), log(row(1, "send")), data)
        self.assertIn("Оценка от отправки", report)
        self.assertIn("Время ошибки часов неизвестно", report)

    def test_impossible_latency(self):
        rx = row(1, "send", wallNs=row(1)["wallNs"] + 4_000_000)
        _, report = summarize(log(row(1)), log(rx), clock(1))
        self.assertIn("несовместимы", report)
        self.assertNotIn("Оценка от отправки", report)

    def test_wall_step(self):
        tx = row(2, deliveryErrors=1, monoNs=row(2)["monoNs"] - 1_000_000)
        rx = row(2, "send", monoNs=row(2, "send")["monoNs"] + 2_000_000)
        _, report = summarize(log(row(1), tx), log(row(1, "send"), rx))
        for label in [
            "TX разность интервалов системных и монотонных часов 1.000000",
            "RX разность интервалов системных и монотонных часов -2.000000",
            "от проверки до публикации по системным часам 0.001000",
        ]:
            self.assertIn(label, report)


if __name__ == "__main__":
    unittest.main()
