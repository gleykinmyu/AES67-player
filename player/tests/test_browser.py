import json, os, socket, secrets, subprocess, sys, time, shutil
from pathlib import Path
import pytest


def test_ui(tmp_path, monkeypatch, player):
    from playwright.sync_api import sync_playwright, expect
    from player.ipc import call

    password = secrets.token_urlsafe(24)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"https://127.0.0.1:{port}"
    monkeypatch.setenv("PLAYER_ORIGIN", url)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    openssl = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
    key = tmp_path / "tls.key"
    cert = tmp_path / "tls.crt"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            key,
            "-out",
            cert,
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "player.web:create",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--ssl-keyfile",
        key,
        "--ssl-certfile",
        cert,
        "--no-access-log",
    ]
    server = subprocess.Popen(cmd)
    artifacts = Path("state")
    artifacts.mkdir(exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("BROWSER", "chrome"), headless=True
            )
            page = browser.new_page(
                ignore_https_errors=True, viewport={"width": 1440, "height": 900}
            )
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            for i in range(60):
                try:
                    page.goto(url)
                    break
                except Exception:
                    time.sleep(0.1)

            def click(text):
                page.get_by_role("button", name=text, exact=True).first.click()

            def login():
                page.locator("#login input").fill(password)
                click("Войти")
                expect(page.locator("main")).to_be_visible()

            login()
            page.reload()
            expect(page.locator("main")).to_be_visible()
            click("Сцены")
            click("Создать блок сообщений")
            submit = page.locator("#editor .play")
            expect(submit).to_be_disabled()
            page.locator("dialog [type=file]").set_input_files(
                {
                    "name": "Музыка.wav",
                    "mimeType": "audio/wav",
                    "buffer": (tmp_path / "media" / player[2]).read_bytes(),
                }
            )
            expect(submit).to_be_enabled()
            click("Отмена")
            click("Файлы")
            page.locator("[type=file]").set_input_files(
                {
                    "name": "Музыка.wav",
                    "mimeType": "audio/wav",
                    "buffer": (tmp_path / "media" / player[2]).read_bytes(),
                }
            )
            expect(page.locator("article h2")).to_have_text("Музыка.wav")
            expect(page.locator("#toast")).to_have_text("Файлы загружены")
            prompts = []

            def cancel_delete(dialog):
                prompts.append(dialog.message)
                dialog.dismiss()

            page.once("dialog", cancel_delete)
            click("Удалить")
            assert prompts == ["Удалить файл Музыка.wav?"]
            expect(page.locator("article h2")).to_have_text("Музыка.wav")
            preview = page.locator("audio").first
            preview.evaluate("async a => { a.muted=true; await a.play() }")
            page.wait_for_function("document.querySelector('audio').currentTime > .1")
            preview.evaluate("a => a.pause()")
            assert not call("status")["blocks"]
            click("Сцены")
            click("Создать блок музыки")
            page.locator("#editor .play").click()
            click("Матрица")
            cell = page.locator("td button").first
            cell.click()
            click("Отмена")
            expect(cell).to_have_text("·")
            cell.click()
            click("Готово")
            expect(cell).to_have_text("✓")
            click("Отменить изменения")
            expect(page.locator("td")).to_have_count(0)
            click("Сцены")
            click("Создать блок музыки")
            page.locator("#editor .play").click()
            click("Матрица")
            cell.click()
            click("Готово")
            click("Сохранить черновик")
            expect(page.locator("#save")).to_be_disabled()
            page.on("dialog", lambda d: d.accept())
            click("Применить")
            expect(page.locator("#revision")).to_contain_text("№ 1")
            page.set_viewport_size({"width": 1280, "height": 800})
            page.set_viewport_size({"width": 390, "height": 844})
            click("Сцены")
            click("+ Добавить сцену")
            page.locator("dialog input[name=name]").fill("Балкон")
            submit.click()
            second = page.locator('[data-scene-id="2"]')

            def on_second(label):
                second.get_by_role("button", name=label, exact=True).click()

            on_second("Выбрать существующий блок")
            submit.click()
            on_second("Создать блок сообщений")
            page.locator("dialog select[name=output]").select_option("2")
            submit.click()
            on_second("Добавить сообщение")
            page.locator("dialog input[name=messageName]").fill("Объявление")
            submit.click()
            expect(second).to_contain_text("Объявление")
            click("Сообщения")
            page.locator(
                "select[aria-label='Сцена для назначения сообщений']"
            ).select_option("2")
            expect(page.locator(".message-row")).to_have_count(2)
            expect(page.locator(".message-row").last).to_contain_text("Музыка.wav")
            click("Добавить только название")
            page.locator("dialog input[name=name]").fill("Третий звонок")
            submit.click()
            item = page.locator('[data-message-id="3"]')
            expect(item).to_contain_text("Не назначено")
            item.get_by_role("button", name="Назначить файл").click()
            expect(page.locator("dialog select[name=message]")).to_have_value("3")
            submit.click()
            expect(item).to_contain_text("Музыка.wav")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
            page.screenshot(path=artifacts / "messages-390.png", full_page=True)
            click("Сцены")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
            click("Применить")
            expect(page.locator("#revision")).to_contain_text("№ 2")
            assert len(call("status")["blocks"]) == 2
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=artifacts / "scenes-390.png", full_page=True)
            on_second("Удалить сцену")
            expect(second).to_have_count(0)
            assert len(call("status")["blocks"]) == 2
            click("Отменить изменения")
            expect(second).to_be_visible()
            on_second("Удалить сцену")
            click("Применить")
            expect(page.locator("#revision")).to_contain_text("№ 3")
            assert len(call("status")["blocks"]) == 1
            page.reload()
            expect(page.locator("main")).to_be_visible()
            click("Сцены")
            expect(second).to_have_count(0)
            click("+ Добавить сцену")
            expect(page.locator("dialog input[name=id]")).to_have_value("3")
            click("Отмена")
            page.set_viewport_size({"width": 1280, "height": 800})
            click("MQTT")
            click("Добавить брокер")
            expect(page.locator("dialog input[name=tls]")).to_be_checked()
            click("Отмена")
            click("Система")
            expect(page.get_by_text("Текущая сессия", exact=True)).to_be_visible()
            click("Создать токен")
            expect(page.locator("dialog input[name=control]")).not_to_be_checked()
            click("Отмена")
            page.locator("textarea").fill("{}")
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверено")
            page.locator("textarea").fill('{"scenes":{"0":"bad"}}')
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверьте")
            click("Обзор")
            click("Играть")
            time.sleep(0.4)
            a = call("status")
            server.kill()
            server.wait()
            time.sleep(0.35)
            b = call("status")
            assert (
                a["engine"] == b["engine"]
                and next(iter(b["blocks"].values()))["position"]
                > next(iter(a["blocks"].values()))["position"]
            )
            server = subprocess.Popen(cmd)
            time.sleep(2)
            page.reload()
            login()
            assert call("status")["engine"] == a["engine"]
            click("Система")
            editor = page.locator("textarea")
            d = json.loads(editor.input_value())
            show = d["shows"]["main"]
            names = [
                "Музыка фойе",
                "Звонки",
                "Трансляция сцены",
                "Объявления",
                "Антракт",
                "Финал",
            ]
            show["blocks"] = {
                str(i): dict(
                    kind="messages" if i in (1, 3) else "music",
                    name=n,
                    tracks=[dict(file=player[2], id=1)],
                )
                for i, n in enumerate(names)
            }
            show["assignments"] = {"1": dict(music="0", messages="1")}
            d["routes"] = {
                "main": [
                    dict(
                        block=str(i),
                        output=c,
                        effect="DUCK" if i == 0 else "OFF",
                        gainDb=-6 if i == 2 else 0,
                        mute=i == 5,
                    )
                    for c, pair in enumerate(
                        [(0, 1), (0, 3), (2, 3), (1, 4), (2,), (4,), (1, 5), (3, 5)], 1
                    )
                    for i in pair
                ]
            }
            editor.fill(json.dumps(d))
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверено")
            click("Матрица")
            expect(page.locator("td")).to_have_count(16)
            expect(page.locator(".source-note")).to_contain_text("Без сцены")
            click("Показать неназначенные")
            expect(page.locator("td")).to_have_count(48)
            expect(page.locator("thead")).to_contain_text("Без сцены")
            expect(page.locator("#toast")).to_be_hidden(timeout=8500)
            for width in (1440, 390):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
                assert page.locator(".scroll").evaluate(
                    "el=>el.scrollHeight<=el.clientHeight"
                )
                page.screenshot(path=artifacts / f"matrix-{width}.png", full_page=True)
            click("Система")
            show["blocks"]["0"]["name"] = "Вступление " * 11
            editor.fill(json.dumps(d))
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверено")
            click("Матрица")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
            click("Аудио")
            for duration in (1, 10):
                click("Проверка выхода")
                page.locator("dialog input[name=seconds]").fill(str(duration))
                click("Готово")
                stop = page.locator("#endtest")
                expect(stop).to_be_visible()
                if duration == 10:
                    stop.click()
                expect(stop).to_be_hidden(timeout=3500)
                assert not call("status")["generator"]
            assert not errors, errors
            browser.close()
    finally:
        if server.poll() is None:
            server.terminate()
        server.wait()
