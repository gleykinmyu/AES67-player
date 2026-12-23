"""RC1 operator workflows with local HTTPS, Chrome and Runtime File."""
import io
import wave
from player.tests.test_browser import run_ui
from player.tests.test_control_v2 import seed
from player.ipc import call


def test_library_rc(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])

    def exercise(page, click, expect, artifacts, errors):
        click("Файлы")
        page.once("dialog", lambda d: d.accept("Репетиция"))
        click("Создать папку")
        folder = page.get_by_role("combobox", name="Папка", exact=True)
        expect(folder).to_have_value("Репетиция")
        assert page.locator('.library option[value=usb]').is_disabled()
        picker = page.locator(".heading input[type=file]")
        def wav(n):
            buf = io.BytesIO()
            with wave.open(buf, "wb") as out:
                out.setparams((1, 2, 48000, 0, "NONE", ""))
                out.writeframes(bytes(n))
            return buf.getvalue()
        batch = [dict(name=f"{i}.wav", mimeType="audio/wav", buffer=b"bad" if i == 2 else wav(4800*i))
                 for i in (1,2,3)]
        requests = []
        page.on("request", lambda r: requests.append(r.url) if "/files?" in r.url and r.method=="POST" else None)
        picker.set_input_files(batch)
        expect(page.locator("#body")).to_contain_text("Загружено 2 из 3")
        expect(page.locator("#body")).to_contain_text("2.wav · Не удалось")
        expect(page.locator(".fileRow")).to_have_count(3)
        click("Повторить неудачные")
        expect(page.get_by_role("button", name="Повторить неудачные")).to_be_enabled()
        assert len(requests) == 4
        page.screenshot(path=artifacts / "rc-library.png")
        folder.select_option("")
        click("Demo.wav")
        page.get_by_label("Перенести в папку").select_option("Репетиция")
        click("Переместить")
        expect(folder).to_have_value("Репетиция")
        expect(page.locator(".fileRow")).to_have_count(4)
        assert not errors

    run_ui(tmp_path, monkeypatch, player, True, exercise)


def test_diagnostics_rc(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])

    def exercise(page, click, expect, artifacts, errors):
        click("Диагностика")
        click("Готовность")
        held = []
        page.route("**/api/v2/preflight", lambda route: held.append(route))
        click("Проверить готовность")
        expect(page.get_by_role("button", name="Проверить готовность")).to_be_disabled()
        expect(page.locator("#body")).to_contain_text("Идёт проверка")
        page.wait_for_timeout(200)
        assert len(held) == 1
        held[0].continue_()
        expect(page.locator("#body")).to_contain_text("Проверено в")
        click("Проверить готовность")
        expect(page.locator("#body")).to_contain_text("Время ожидания истекло", timeout=13000)
        page.unroute("**/api/v2/preflight")
        page.route("**/api/v2/preflight", lambda route: route.abort())
        click("Проверить готовность")
        expect(page.locator("#body")).to_contain_text("Ошибка проверки")
        click("Журнал")
        player[0].terminate()
        player[0].wait(5)
        expect(page.locator("#body")).to_contain_text("Нет связи с аудиодвижком", timeout=12000)
        click("Квитировать")
        expect(page.locator("#body")).to_contain_text("Подтверждено")
        page.screenshot(path=artifacts / "rc-engine.png")
        player[1]()
        expect(page.locator("#body")).to_contain_text("Устранена", timeout=12000)
        assert not errors
    run_ui(tmp_path, monkeypatch, player, True, exercise)


def test_touch_rc(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])

    def exercise(page, click, expect, artifacts, errors):
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        for width in (1024,1080,900):
            page.set_viewport_size({"width":width,"height":650})
            heights = page.locator("nav button").evaluate_all("els=>els.map(el=>el.scrollHeight)")
            assert max(heights) - min(heights) <= 2
        page.set_viewport_size({"width":390,"height":844})
        click("Аудио")
        click("Эфир")
        expect(page.locator("#outputMode")).to_have_text("Эфир")
        expect(page.get_by_role("button", name="Разблокировать фейдеры")).to_be_visible()
        before = call("status")["outputs"][0]["gainDb"]
        fader = page.locator(".fader").first
        fader.evaluate("el=>el.scrollIntoView({block:'center'})")
        box = fader.bounding_box()
        top = page.evaluate("scrollY")
        for dy in range(0, 120, 10):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchStart" if dy == 0 else "touchMove",
                "touchPoints": [{"x":box["x"]+10, "y":box["y"]+170-dy}]})
        cdp.send("Input.dispatchTouchEvent", {"type":"touchEnd","touchPoints":[]})
        page.wait_for_timeout(250)
        assert page.evaluate("scrollY") > top
        assert call("status")["outputs"][0]["gainDb"] == before
        page.evaluate("scrollTo(0,document.body.scrollHeight)")
        for selector in ("#panic","#engine","#outputMode"):
            expect(page.locator(selector)).to_be_in_viewport()
        page.screenshot(path=artifacts / "rc-touch.png")
        assert not errors
    run_ui(tmp_path, monkeypatch, player, True, exercise)
