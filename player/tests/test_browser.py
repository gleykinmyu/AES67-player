import os, socket, secrets, subprocess, sys, time, shutil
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
            click("Файлы")
            page.locator("[type=file]").set_input_files(
                {
                    "name": "Музыка.wav",
                    "mimeType": "audio/wav",
                    "buffer": (tmp_path / "media" / player[2]).read_bytes(),
                }
            )
            expect(page.locator("article h2")).to_have_text("Музыка.wav")
            preview = page.locator("audio").first
            preview.evaluate("async a => { a.muted=true; await a.play() }")
            page.wait_for_function("document.querySelector('audio').currentTime > .1")
            preview.evaluate("a => a.pause()")
            assert not call("status")["blocks"]
            click("Сцены")
            click("+ Создать")
            click("Готово")
            click("Матрица")
            cell = page.locator("td button").first
            cell.click()
            click("Отмена")
            expect(cell).to_have_text("·")
            cell.click()
            click("Готово")
            expect(cell).to_have_text("✓")
            click("Отменить")
            expect(page.locator("td")).to_have_count(0)
            click("Сцены")
            click("+ Создать")
            click("Готово")
            click("Матрица")
            cell.click()
            click("Готово")
            click("Сохранить")
            expect(page.locator("#save")).to_be_disabled()
            page.on("dialog", lambda d: d.accept())
            click("Применить")
            expect(page.locator("#revision")).to_contain_text("№ 1")
            for width in (1440, 390):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
                page.screenshot(path=artifacts / f"matrix-{width}.png", full_page=True)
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
            assert not errors, errors
            browser.close()
    finally:
        if server.poll() is None:
            server.terminate()
        server.wait()
