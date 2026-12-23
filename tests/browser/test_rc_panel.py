"""Chrome integration tests with a real local HTTPS Control and File Runtime."""

import json
import secrets
import time

import pytest

from player.ipc import call
from player.tests.conftest import player
from player.tests.test_browser import run_ui
from player.tests.test_control_v2 import seed
from player.tests.test_runtime_v2 import tone


@pytest.fixture
def panel(tmp_path, monkeypatch, player):
    seed(tmp_path, tone(tmp_path, 1, 8192)["file"])
    monkeypatch.setenv("PLAYER_V2", "1")
    password = secrets.token_urlsafe(24)

    def run(exercise):
        run_ui(tmp_path, monkeypatch, player, True, exercise, password)

    return run, password


def change_routes(other, name, channels):
    return other.evaluate(
        """async ([name, channels]) => {
          const prefix = '/api/v2/'
          const {csrf} = await (await fetch(prefix + 'auth/session')).json()
          async function request(path, method, body) {
            const response = await fetch(prefix + path, {method,
              headers:{'Content-Type':'application/json','X-CSRF':csrf},
              body:JSON.stringify(body)})
            if (!response.ok) throw Error(await response.text())
            return response.json()
          }
          const d = await request('draft','GET')
          d.document.players[0].name = name
          d.document.routes = [
            ...channels.map(output => ({output,player:1})),
            {player:2,output:2}]
          const query = '?revision=' + d.activeRevision + '&version='
          const saved = await request('draft'+query+d.version,'PUT',d.document)
          return (await request('apply'+query+saved.version,'POST')).activeRevision
        }""",
        [name, channels],
    )


def test_two_tabs(panel, tmp_path):
    def exercise(page, click, expect, artifacts, errors):
        other = page.context.new_page()
        other.goto(page.url)
        expect(other.locator("#engine")).to_have_class("good")
        voice = page.locator('[data-voice="1"]')
        voice.locator(".mainPlay").click()
        expect(voice.locator(".status")).to_have_text("Играет")
        assert change_routes(other, "Фон", [1, 2]) == 2
        page.wait_for_timeout(400)
        page.screenshot(path=artifacts / "rc-panel-clean.png")
        expect(voice).to_contain_text("CH1 · CH2")
        expect(voice.locator(".status")).to_have_text("Играет")
        click("Плееры")
        page.locator("details.options summary").click()
        name = page.locator(".editor .fields input").first
        name.fill("Мой проект")
        name.blur()
        expect(page.locator("#save")).to_be_enabled()
        click("Обзор")
        held = []
        page.route("**/api/v2/draft", lambda route: held.append(route))
        assert change_routes(other, "Новый фон", [8, 7]) == 3
        expect(page.locator("#syncNotice")).to_contain_text("не подтверждены")
        expect(voice.locator(".status")).not_to_have_text("Играет")
        expect(page.locator("#panic")).to_be_enabled()
        limit = time.monotonic() + 5
        while not held and time.monotonic() < limit:
            page.wait_for_timeout(20)
        held[0].continue_()
        expect(voice).to_contain_text("Новый фон")
        expect(voice).to_contain_text("CH8 · CH7")
        expect(voice.locator(".status")).to_have_text("Играет")
        page.screenshot(path=artifacts / "rc-panel-conflict.png")
        click("Плееры")
        expect(page.locator(".editor")).to_contain_text("Мой проект")
        expect(page.locator("#appliedRoutes")).to_contain_text("CH8 · CH7")
        click("Матрица")
        expect(page.locator("#appliedRoutes")).to_contain_text("Новый фон")
        click("Обзор")
        assert call("status")["revision"] == 3
        page.wait_for_timeout(200)
        raw = tmp_path / "test.raw"
        with raw.open("rb") as audio:
            audio.seek((call("status")["frame"] - 2400) * 24)
            block = audio.read(240 * 24)
        assert not any(block[i] for i in range(len(block)) if i % 24 < 18)
        assert all(any(block[i : i + 3]) for i in (18, 21))
        page.locator("#panic").click()
        expect(voice.locator(".status")).to_have_text("Стоп")
        page.wait_for_timeout(200)
        with raw.open("rb") as audio:
            audio.seek((call("status")["frame"] - 2400) * 24)
            assert audio.read(240 * 24) == bytes(240 * 24)
        assert not errors

    panel[0](exercise)


def test_double_play(panel):
    def exercise(page, click, expect, artifacts, errors):
        requests = []
        page.on(
            "request",
            lambda req: (
                requests.append(req.post_data_json)
                if req.url.endswith("/command")
                else None
            ),
        )
        button = page.locator('[data-voice="1"] .mainPlay')
        expect(page.locator("#engine")).to_have_class("good")
        button.dblclick()
        expect(page.locator('[data-voice="1"] .status')).to_have_text("Играет")
        page.wait_for_timeout(200)
        page.screenshot(path=artifacts / "rc-panel-double.png")
        assert [r["action"] for r in requests] == ["play"]
        assert not errors

    panel[0](exercise)


def test_recall_diff_and_origin(panel):
    def exercise(page, click, expect, artifacts, errors):
        expect(page.locator("#engine")).to_have_class("good")
        with page.expect_download() as download:
            click("Сохранить как…")
            click("Сохранить файл")
        show = json.loads(download.value.path().read_bytes())
        show["players"][0]["mute"] = True
        page.locator("#pick").set_input_files(
            {
                "name": "Звонки.json",
                "mimeType": "application/json",
                "buffer": json.dumps(show).encode(),
            }
        )
        dialog = page.locator("dialog")
        expect(dialog).to_contain_text("Mute выкл. → вкл.")
        expect(dialog).to_contain_text("G1 Зал")
        expect(dialog).to_contain_text("G2 Улица")
        page.screenshot(path=artifacts / "rc-panel-mute.png")
        dialog.locator("[type=checkbox]").first.check()
        page.once("dialog", lambda d: d.accept())
        click("Загрузить выбранные")
        expect(page.locator("#toast")).to_have_text("Шоу загружено")
        page.reload()
        click("Плееры")
        origin = page.locator("#slotOrigin")
        expect(origin).to_contain_text("Звонки.json")
        page.locator(".roster button").nth(1).click()
        expect(origin).to_have_text("Нет данных об импорте")
        page.locator(".roster button").first.click()
        page.locator(".editor .volume input[type=checkbox]").uncheck()
        page.locator("#apply").click()
        expect(origin).to_contain_text("изменено локально")
        page.reload()
        click("Плееры")
        expect(origin).to_contain_text("изменено локально")
        page.screenshot(path=artifacts / "rc-panel-origin.png")
        assert not errors

    panel[0](exercise)


def test_restart_control(panel, monkeypatch):
    import subprocess

    launch = subprocess.Popen
    servers = []

    def observe(cmd, *args, **kwargs):
        process = launch(cmd, *args, **kwargs)
        if isinstance(cmd, list) and "uvicorn" in cmd:
            servers.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", observe)

    def exercise(page, click, expect, artifacts, errors):
        expect(page.locator("#engine")).to_have_class("good")
        click("Плееры")
        page.locator("details.options summary").click()
        name = page.locator(".editor .fields input").first
        name.fill("Локальная правка")
        name.blur()
        expect(page.locator("#save")).to_be_enabled()
        engine = call("status")["engine"]
        servers[0].terminate()
        servers[0].wait(timeout=5)
        expect(page.locator("#engine")).to_have_text("Нет связи")
        expect(page.locator("#login")).to_be_hidden()
        replacement = launch(servers[0].args)
        try:
            expect(page.locator("#login")).to_be_visible(timeout=10000)
            page.locator("#login input").fill(panel[1])
            click("Войти")
            expect(page.locator("#engine")).to_have_class("good")
            expect(page.locator(".editor")).to_contain_text("Локальная правка")
            assert call("status")["engine"] == engine
            assert not errors
        finally:
            replacement.terminate()
            replacement.wait(timeout=5)

    panel[0](exercise)


def test_matrix_edits(panel):
    def exercise(page, click, expect, artifacts, errors):
        expect(page.locator("#engine")).to_have_class("good")
        page.evaluate("""async () => {
          const prefix = '/api/v2/'
          const {csrf} = await (await fetch(prefix + 'auth/session')).json()
          const d = await (await fetch(prefix + 'draft')).json()
          for(let id=3; id<=64; id++)
            d.document.players.push({...d.document.players[0], id,
              name:'Оркестр струнных инструментов · сцена ' + id, tracks:[]})
          const res = await fetch(prefix + 'draft?revision='+ d.activeRevision + '&version=' + d.version, {
            method:'PUT',headers:{'Content-Type':'application/json','X-CSRF':csrf},
            body:JSON.stringify(d.document)})
          if(!res.ok) throw Error(await res.text())
        }""")
        page.reload()
        page.set_viewport_size({"width": 390, "height": 635})
        expect(page.locator("#engine")).to_have_class("good")
        page.on("dialog", lambda d: d.dismiss())
        for tab, done in [("Матрица", "Отмена"), ("Плееры", "Готово")]:
            click(tab)
            search = page.locator(".matrixSearch input")
            search.fill("P64" if tab == "Матрица" else "сцена 64")
            search.press("Enter")
            expect(page.locator(".matrixSearch small")).to_contain_text("сцена 64")
            grid = page.locator(".routingGrid")
            grid.evaluate("el => el.scrollTo(el.scrollWidth,el.scrollHeight)")
            grid.scroll_into_view_if_needed()
            position = "el => [el.scrollLeft,el.scrollTop]"
            before = grid.evaluate(position)
            assert min(before) > 0
            cell = grid.locator('[data-cell="64:8"]')
            cell.click()
            expect(page.locator(".inlineRoute h2")).to_contain_text("сцена 64")
            assert page.locator(".inlineRoute h2").inner_text().count("CH8") == 1
            level = page.locator(".inlineRoute input.db").first
            level.fill("-17")
            level.blur()
            expect(page.locator(".inlineRoute")).to_contain_text("ещё не внесены")
            grid.locator('[data-cell="64:7"]').click()
            expect(level).to_have_value("-17")
            click("Обзор")
            expect(level).to_have_value("-17")
            click(done)
            expect(cell).to_be_focused()
            assert grid.evaluate(position) == before
            expect(cell).to_have_text("+" if done == "Отмена" else "-17 дБ")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=artifacts / f"rc-panel-grid-{tab}.png")
        assert call("status")["revision"] == 1
        assert not errors

    panel[0](exercise)


def test_play_failure_timeout_and_panic(panel):
    def exercise(page, click, expect, artifacts, errors):
        button = page.locator('[data-voice="1"] .mainPlay')
        held = []
        page.route("**/api/v2/command", lambda route: held.append(route))
        button.dblclick()
        expect(button).to_be_disabled()
        expect(page.locator('[data-voice="1"] .status')).to_have_text("Ожидание…")
        with page.expect_response("**/api/v2/stopAll") as stop:
            page.locator("#panic").click()
        assert stop.value.ok
        assert len(held) == 1
        held[0].abort()
        expect(button).to_be_enabled()
        button.dblclick()
        expect(button).to_be_disabled()
        expect(page.locator("#toast")).to_contain_text(
            "Нет подтверждения", timeout=8500
        )
        assert len(held) == 2
        expect(button).to_be_enabled()
        page.unroute("**/api/v2/command")
        button.click()
        expect(page.locator('[data-voice="1"] .status')).to_have_text("Играет")
        assert not errors

    panel[0](exercise)


def test_delete_before_first_save(panel):
    def exercise(page, click, expect, artifacts, errors):
        click("Плееры")
        for title in ["Промежуточный", "Сохранённый"]:
            click("+ Плеер")
            page.locator("dialog input[type=text]").fill(title)
            click("Создать")
        page.locator(".roster button", has_text="Промежуточный").click()
        page.locator("details.options summary").click()
        page.once("dialog", lambda d: d.accept())
        click("Удалить")
        page.locator('[data-cell="4:6"]').click()
        click("Готово")
        page.screenshot(path=artifacts / "rc-panel-id-gap.png")
        with page.expect_response("**/api/v2/apply?*") as applied:
            page.locator("#apply").click()
        assert applied.value.ok
        active = page.request.get(page.url + "api/v2/installation").json()
        assert [p["id"] for p in active["players"]] == [1, 2, 4]
        assert any(r["player"] == 4 and r["output"] == 6 for r in active["routes"])
        assert not errors

    panel[0](exercise)
