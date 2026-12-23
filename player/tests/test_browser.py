import json, os, socket, secrets, subprocess, sys, time, shutil
from pathlib import Path
import pytest


def test_ui(tmp_path, monkeypatch, player):
    monkeypatch.setenv("PLAYER_V2", "0")
    run_ui(tmp_path, monkeypatch, player)


def test_ui_v2(tmp_path, monkeypatch, player):
    from player.tests.test_control_v2 import seed

    seed(tmp_path, player[2])
    monkeypatch.setenv("PLAYER_V2", "1")
    run_ui(tmp_path, monkeypatch, player, True)


def test_console_v2(tmp_path, monkeypatch, player):
    from player.tests.test_control_v2 import seed
    from player.tests.test_runtime_v2 import tone

    seed(tmp_path, tone(tmp_path, 1, 16384)["file"])
    monkeypatch.setenv("PLAYER_V2", "1")
    run_ui(tmp_path, monkeypatch, player, True, exercise_console)


def run_ui(tmp_path, monkeypatch, player, v2=False, exercise=None, password=None):
    from playwright.sync_api import sync_playwright, expect
    from player.ipc import call

    password = password or secrets.token_urlsafe(24)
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
        "player.web:create" if v2 else "player.tests.legacy_api:create",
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
            page = browser.new_context(
                ignore_https_errors=True, viewport={"width": 1440, "height": 900}
            ).new_page()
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
            if v2:
                (exercise or exercise_v2)(page, click, expect, artifacts, errors)
                browser.close()
                return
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
            click("Настройки блока")
            for key in ("inMs", "outMs"):
                page.locator(f"dialog input[name={key}]").fill("20")
            page.locator("dialog input[name=loop]").check()
            submit.click()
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
            click("Удалить из справочника")
            expect(page.locator("#toast")).to_contain_text("Сначала снимите")
            click("Матрица назначений")
            cells = page.locator(".assignments td button")
            expect(cells).to_have_count(3)
            cells.last.click()
            expect(page.locator("dialog audio")).to_be_visible()
            click("Снять назначение")
            expect(cells.last).to_contain_text("Назначить")
            cells.last.click()
            page.locator("dialog [name=gainDb]").fill("-5")
            submit.click()
            expect(cells.last).to_contain_text("-5 дБ")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
            click("Матрица")
            page.locator("td button").first.click()
            page.locator("dialog select[name=effect]").select_option("DUCK")
            page.locator("dialog select[name=trigger]").select_option("MANUAL")
            page.locator("dialog input[name^=src_]").check()
            submit.click()
            click("Сцены")
            click("Применить")
            expect(page.locator("#revision")).to_contain_text("№ 2")
            assert len(call("status")["blocks"]) == 2
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=artifacts / "scenes-390.png", full_page=True)
            click("Обзор")
            cues = page.locator(".cue-pad .cue")
            expect(cues).to_have_count(3)
            cues.last.click()
            expect(page.locator(".cue.on")).to_contain_text("Третий звонок")
            click("Остановить сообщение")
            expect(page.locator(".cue.on")).to_have_count(0)
            click("Сообщения")
            click("Матрица назначений")
            click("Создать блок сообщений")
            page.locator("dialog input[name=name]").fill("Свободный блок")
            submit.click()
            expect(cells).to_have_count(6)
            cells.last.click()
            submit.click()
            expect(cells.last).to_contain_text("Музыка.wav")
            cells.last.click()
            click("Снять назначение")
            expect(cells.last).to_contain_text("Назначить")
            click("Отменить изменения")
            click("Проекты")
            click("Дублировать")
            page.locator("dialog input[name=name]").fill("Второе шоу")
            submit.click()
            click("Сцены")
            on_second("Удалить сцену")
            expect(page.locator("dialog input[type=checkbox]")).to_have_count(2)
            submit.click()
            click("Инспектор блоков")
            expect(page.locator(".inspector")).to_have_count(1)
            click("Сообщения")
            expect(page.locator(".message-row")).to_have_count(3)
            click("Удалить из справочника")
            expect(page.locator(".message-row")).to_have_count(2)
            click("Отменить изменения")
            click("Сцены")
            on_second("Удалить сцену")
            expect(page.locator("dialog")).to_contain_text("Общие блоки сохранятся")
            drop = page.locator("dialog input[type=checkbox]")
            expect(drop).to_be_checked()
            drop.uncheck()
            submit.click()
            expect(second).to_have_count(0)
            assert len(call("status")["blocks"]) == 2
            click("Инспектор блоков")
            expect(page.locator(".inspector")).to_have_count(2)
            page.get_by_label("Только без сцены").check()
            expect(page.locator(".inspector:visible")).to_have_count(1)
            page.get_by_label("Только без сцены").uncheck()
            page.locator(".inspector summary").first.click()
            click("Дублировать")
            expect(page.locator(".inspector")).to_have_count(3)
            copy = page.locator(".inspector").last
            copy.get_by_role("button", name="Назначить сцене").click()
            submit.click()
            expect(copy.locator("summary")).not_to_contain_text("Без сцены")
            copy.get_by_role("button", name="Удалить блок").click()
            expect(page.locator(".inspector")).to_have_count(2)
            page.get_by_label("Только без сцены").check()
            expect(page.locator(".inspector:visible")).to_have_count(2)
            click("Отменить изменения")
            click("Карточки сцен")
            expect(second).to_be_visible()
            on_second("Удалить сцену")
            submit.click()
            click("Инспектор блоков")
            expect(page.locator(".inspector")).to_have_count(1)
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
            page.locator("summary", has_text="Расширенные настройки").click()
            expect(page.get_by_text("Текущая сессия", exact=True)).to_be_visible()
            click("Создать токен")
            expect(page.locator("dialog input[name=control]")).not_to_be_checked()
            click("Отмена")
            page.locator("textarea").fill("{}")
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверено")
            page.locator("summary", has_text="Расширенные настройки").click()
            page.locator("textarea").fill('{"scenes":{"0":"bad"}}')
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверьте")
            click("Обзор")
            for width in (390, 1280):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
                page.screenshot(
                    path=artifacts / f"overview-{width}.png", full_page=True
                )
            click("Отключить звук")
            click("Включить звук")
            click("Играть")
            click("Пауза")
            click("Продолжить")
            expect(page.get_by_role("button", name="Пауза", exact=True)).to_be_visible()
            page.locator(".timeline input").first.press("ArrowRight")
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
            page.locator("summary", has_text="Расширенные настройки").click()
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
            page.locator("summary", has_text="Расширенные настройки").click()
            show["blocks"]["0"]["name"] = "Вступление " * 11
            editor.fill(json.dumps(d))
            click("Проверить и сохранить JSON")
            expect(page.locator("#toast")).to_contain_text("Проверено")
            click("Матрица")
            assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
            for tab in (
                "Обзор",
                "Сцены",
                "Сообщения",
                "Матрица",
                "Файлы",
                "Проекты",
                "MQTT",
                "Диагностика",
                "Система",
                "Аудио",
            ):
                click(tab)
                assert page.evaluate(
                    "document.body.scrollWidth<=window.innerWidth"
                ), tab
            click("Настроить выход")
            click("Отмена")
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


def exercise_v2(page, click, expect, artifacts, errors):
    import re

    expect(page.locator("#engine")).to_have_class("good")
    tabs = page.locator("nav button")
    assert tabs.count() == 9
    for width in (1440, 1366, 768, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        for index in range(9):
            tabs.nth(index).click()
            expect(page.locator("h1:visible")).to_have_text(
                tabs.nth(index).inner_text()
            )
            page.wait_for_timeout(110)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                index,
                width,
            )
            if width == 1440 or width == 390:
                page.screenshot(path=artifacts / f"control-v2-{index}-{width}.png")
            assert not errors, errors
    page.set_viewport_size({"width": 1440, "height": 900})
    click("Обзор")
    expect(page.locator("#changes")).to_be_hidden()
    expect(page.locator(".desk .out")).to_have_count(8)
    voice = page.locator(".deck:not(.speech)")
    voice.locator(".mainPlay").click()
    expect(voice.locator(".mainPlay")).to_have_attribute("title", re.compile("Пауза"))
    voice.locator(".mainPlay").click()
    expect(voice.locator(".mainPlay")).to_have_attribute(
        "title", re.compile("Продолжить")
    )
    voice.locator(".mainPlay").click()
    expect(voice.locator(".mainPlay")).to_have_attribute("title", re.compile("Пауза"))
    voice.locator(".stop").click()
    expect(page.locator("article.live")).to_have_count(0)
    page.locator(".speech .mini").first.click()
    expect(page.locator(".speech.live")).to_have_count(1)
    page.locator(".speech .stop").click()
    expect(page.locator("article.live")).to_have_count(0)
    click("Сообщения")
    page.locator(".registry td button").first.click()
    click("Прослушать в браузере")
    expect(page.locator(".wave")).to_be_visible()
    click("Остановить")
    click("Снять назначение")
    expect(page.locator(".registry td button")).to_have_text("+")
    page.locator(".messageEditor .fields select").first.select_option("0")
    expect(page.locator(".registry td button")).to_contain_text("Demo.wav")
    if page.locator("#discard").is_visible():
        page.locator("#discard").click()
    click("Файлы")
    click("Прослушать в браузере")
    expect(page.locator(".wave")).to_be_visible()
    click("Остановить")
    click("Аудио")
    page.locator(".channel").nth(2).click()
    expect(page.locator("article.chosen")).to_have_attribute("data-output", "2")
    click("MQTT")
    expect(page.locator("code").first).to_contain_text("/cmd/play")
    click("Подключения")
    click("+ Подключение")
    page.locator("#close").click()
    click("Диагностика")
    click("Готовность")
    click("Проверить готовность")
    expect(page.locator("#body")).to_contain_text("Приёмник")
    click("Журнал")
    click("Настройки")
    click("Доступ и API")
    expect(page.locator("#body")).to_contain_text("Администратор")
    click("Обзор")
    page.locator(".batchMenu summary").click()
    click("Пуск")
    expect(page.locator("article.live")).to_have_count(2)
    page.locator("#panic").click()
    expect(page.locator("article.live")).to_have_count(0)
    click("Плееры")
    click("+ Группа")
    page.locator("dialog input[type=text]").fill("Общие")
    page.locator("dialog input[type=checkbox]").first.check()
    click("Готово")
    page.locator("#apply").click()
    expect(page.locator("#revision")).to_contain_text("№ 2")
    click("Матрица")
    page.locator("td button").first.click()
    page.locator(".inlineRoute select").first.select_option("DUCK")
    click("Готово")
    page.locator("#apply").click()
    expect(page.locator("#revision")).to_contain_text("№ 3")
    click("Сообщения")
    expect(page.locator("#transport")).to_have_count(1)
    click("Плеер")
    expect(page.locator("#transport")).to_have_count(1)
    with page.expect_download() as download:
        click("Сохранить как…")
        click("Сохранить файл")
    show = json.loads(download.value.path().read_bytes())
    assert len(show["players"]) == 2
    page.locator("#pick").set_input_files(
        {
            "name": "show.json",
            "mimeType": "application/json",
            "buffer": json.dumps(show).encode(),
        }
    )
    expect(page.locator("dialog")).to_contain_text("Без изменений")
    page.locator("#close").click()
    click("Настройки")
    click("Копия конфигурации")
    with page.expect_download() as snapshot:
        page.get_by_text("Скачать конфигурацию", exact=True).click()
    raw = snapshot.value.path().read_bytes()
    config = json.loads(raw)
    assert config["schemaVersion"] == 2 and "groups" in config
    page.get_by_text("Дополнительно", exact=True).click()
    click("Редактор JSON")
    page.locator("dialog textarea").fill("")
    page.locator("dialog input[type=file]").set_input_files(
        {"name": "installation.json", "mimeType": "application/json", "buffer": raw}
    )
    page.wait_for_function("document.querySelector('dialog textarea').value.length > 0")
    assert json.loads(page.locator("dialog textarea").input_value()) == config
    page.once("dialog", lambda d: d.accept())
    with page.expect_response("**/api/v2/backup/restore?*") as restored:
        click("Проверить и сохранить черновик")
    assert restored.value.ok
    expect(page.locator("dialog")).not_to_be_visible()
    expect(page.locator("#revision")).to_contain_text("№ 3")
    assert not errors, errors


def exercise_console(page, click, expect, artifacts, errors):
    click("Настройки")
    click("Копия конфигурации")
    page.get_by_text("Дополнительно", exact=True).click()
    click("Редактор JSON")
    edit = page.locator("dialog textarea")
    doc = json.loads(edit.input_value())
    names = ["Фойе", "Буфет", "Улица", "Малый зал", "Балкон", "Кассы", "Холл", "Резерв"]
    for i, ch in enumerate(doc["outputs"]):
        ch.update(
            name=names[i],
            gainDb=[-6, -3, -12, 0, -18, -8, -24, 0][i],
            mute=i == 5,
            bypass=i == 6,
            ceiling=[-1, -6, -2, -1, -1, -3, -1, -1][i],
        )
    music, speech = doc["players"]
    doc["messages"] = [
        dict(id=i, name=name)
        for i, name in enumerate(
            [
                "Первый звонок",
                "Второй звонок",
                "Третий звонок",
                "Антракт",
                "Начало спектакля",
            ],
            1,
        )
    ]
    speech["tracks"] = [dict(speech["tracks"][0], id=i) for i in range(1, 6)]
    doc["players"].extend(
        [
            dict(music, id=3, name="Музыка зала"),
            dict(speech, id=4, name="Объявления", tracks=speech["tracks"][2:]),
        ]
    )
    doc["routes"] = [
        dict(player=music["id"], output=i, gainDb=g)
        for i, g in enumerate([6, 9, 3, 12, 0, 6, 12], 1)
    ] + [
        dict(player=speech["id"], output=2),
        dict(player=3, output=4),
        dict(player=4, output=7),
    ]
    doc["groups"] = [
        dict(id=1, name="Большая", players=[1, 2, 4]),
        dict(id=2, name="Малая", players=[1, 3, 4]),
        dict(id=3, name="Вся музыка", players=[1, 3]),
        dict(id=4, name="Все сообщения", players=[2, 4]),
    ]
    doc["routes"][1].update(
        effect="DUCK", depthDb=-20, attackMs=20, holdMs=50, releaseMs=200
    )
    doc["routes"][6].update(effect="DUCK", depthDb=-12)
    doc["routes"][0], doc["routes"][1] = doc["routes"][1], doc["routes"][0]
    edit.fill(json.dumps(doc))
    page.once("dialog", lambda d: d.accept())
    click("Проверить и сохранить черновик")
    expect(page.locator("dialog")).not_to_be_visible()
    page.locator("#apply").click()
    expect(page.locator("#revision")).to_contain_text("№ 2")
    click("Обзор")
    voice = page.locator(".deck:not(.speech)").first
    voice.locator(".mainPlay").click()
    expect(page.locator(".deck.live")).to_have_count(1)
    click("Аудио")
    strips = page.locator("#aes67-outputs .strip")
    ch = strips.nth(1)
    ch.locator(".channel").click()
    expect(page.locator("#toast")).to_be_hidden(timeout=8000)
    page.screenshot(path=artifacts / "mixer-live-test.png")
    expect(ch.locator(".reduction")).to_have_text("6,0")
    expect(ch.locator(".peak")).to_have_text("−6,0")
    expect(ch.locator(".hold")).to_be_visible()
    expect(page.locator(".flow .pre")).to_have_text("+3,0")
    expect(page.locator(".flow .post")).to_have_text("0,0")
    expect(page.locator(".flow .out")).to_have_text("−6,0")
    expect(strips.nth(5).locator(".peak")).to_have_text("−∞")
    expect(strips.nth(6).locator(".reduction")).to_have_text("—")
    expect(strips.nth(7).locator(".peak")).to_have_text("−∞")

    def off(meter):
        return float(
            ch.locator(meter + " .fill")
            .evaluate("el=>el.style.getPropertyValue('--off')")
            .rstrip("%")
        )

    assert off(".gr") == pytest.approx(50, abs=0.5)
    assert off(".meter:not(.gr)") == pytest.approx(200 / 9, abs=0.1)
    page.set_viewport_size({"width": 1366, "height": 900})
    tabs = page.locator("nav button")
    for index in range(9):
        tabs.nth(index).click()
        expect(page.locator("h1:visible")).to_have_text(tabs.nth(index).inner_text())
        if index in (2, 5):
            expect(page.locator(".wave")).to_be_visible()
        page.wait_for_timeout(250)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=artifacts / f"review-{index}.png", full_page=True)
    click("Диагностика")
    click("Готовность →")
    expect(page.get_by_role("button", name="Проверить готовность")).to_be_visible()
    click("MQTT")
    fields = page.locator("#body .fields select")
    page.locator('[data-kind="group"]').click()
    fields.first.select_option("4")
    fields.nth(1).select_option("track")
    expect(page.locator("#body")).to_contain_text("отклонена для всей группы")
    fields.nth(2).select_option("3")
    expect(page.locator("#body")).not_to_contain_text("отклонена для всей группы")
    expect(page.locator("code").first).to_contain_text("/group/4/cmd/play")
    expect(page.locator("code").nth(1)).to_have_text('{"track":3}')
    page.locator('[data-kind="output"]').click()
    fields.first.select_option("8")
    fields.nth(1).select_option("mute")
    fields.nth(2).select_option("0")
    expect(page.locator("code").first).to_contain_text("/output/8/cmd/mute")
    expect(page.locator("code").nth(2)).to_contain_text("/output/8/state/mute")
    expect(page.locator("code").nth(1)).to_have_text("0")
    click("Плееры")
    page.locator(".roster button").nth(2).click()
    expect(page.locator("[data-edit-track]")).to_have_count(1)
    page.locator("[data-edit-track]").first.click()
    click("Убрать")
    expect(page.locator("[data-edit-track]")).to_have_count(0)
    page.locator("#discard").click()
    expect(page.locator("[data-edit-track]")).to_have_count(1)
    click("Обзор")
    click("Вся музыка · 2")
    expect(page.locator(".deck")).to_have_count(2)
    expect(page.locator(".speech.deck")).to_have_count(0)
    click("Все · 4")
    page.locator(".speech .mini").first.click()
    click("Матрица")
    expect(page.locator('[data-duck="1:2"]')).to_contain_text("-20.0")
    expect(page.locator('[data-duck="1:7"]')).to_have_text("")
    page.locator(".rule .depth").last.click()
    expect(page.locator(".inlineRoute")).to_contain_text("CH7")
    click("Готово")
    click("Аудио")
    expect(ch.locator(".reduction")).to_have_text("6,0")
    click("Тест выхода")
    expect(page.locator("dialog")).to_contain_text("Проверка CH2")
    # Intercept the request before it reaches the generator.
    page.route("**/api/v2/generator?*", lambda route: route.fulfill(json={}))
    with page.expect_request("**/api/v2/generator?*") as tone_request:
        click("Подать тон")
    assert "&channel=2&" in tone_request.value.url
    click("Имя выхода")
    page.locator("dialog input").first.fill("Бар")
    click("Готово")
    expect(ch.locator(".channel")).to_contain_text("Бар")
    fader = ch.locator(".fader")
    fader.press("ArrowDown")
    expect(ch.locator(".gain button")).to_have_text("−3,1")
    fader.press("Shift+ArrowUp")
    expect(ch.locator(".gain button")).to_have_text("−2,1")
    page.once("dialog", lambda d: d.accept("-12,5"))
    ch.locator(".gain button").click()
    expect(ch.locator(".gain button")).to_have_text("−12,5")
    page.locator("#aes67-ceiling").press("ArrowDown")
    expect(page.locator(".ceilingValue")).to_contain_text("−6,1")
    ch.locator(".lim").click()
    ch.locator(".mute").click()
    expect(ch.locator(".lim")).to_have_text("Bypass")
    expect(page.locator(".pending")).to_be_visible()
    expect(ch.locator(".reduction")).to_have_text("6,0")
    page.locator("#discard").click()
    expect(ch.locator(".gain button")).to_have_text("−3,0")
    expect(ch.locator(".channel")).to_contain_text("Буфет")
    click("Эфир")
    page.set_viewport_size({"width": 390, "height": 900})
    expect(page.locator(".strip:visible")).to_have_count(4)
    page.screenshot(path=artifacts / "mixer-phone.png", full_page=True)
    # Drag from the -3 mark to -24 and wait for actual DSP telemetry before release.
    bounds = fader.bounding_box()
    x = bounds["x"] + bounds["width"] / 2
    y = bounds["y"] + 13
    travel = bounds["height"] - 26
    page.mouse.move(x, y + travel / 9)
    page.mouse.down()
    page.mouse.move(x, y + travel * 5 / 9, steps=8)
    expect(ch.locator(".reduction")).to_have_text("0,0")
    page.wait_for_function("""() => {
        const value = document.querySelector('[data-output="1"] .peak').textContent
        return Math.abs(Number(value.replace('−','-').replace(',','.')) + 21) <= 1
    }""")
    page.mouse.up()
    page.locator(".bank button").last.click()
    seven = strips.nth(6)
    expect(seven).to_be_visible()
    seven.locator(".fader").press("End")
    expect(seven.locator(".peak")).to_have_text("CLIP")
    expect(page.locator(".status")).to_contain_text("CLIP")
    seven.locator(".mute").click()
    expect(seven.locator(".peak")).to_have_text("−∞")
    expect(seven.locator(".mute")).to_have_attribute("aria-pressed", "true")
    seven.locator(".fader").press("Home")
    expect(seven.locator(".gain button")).to_have_text("−80,0")
    seven.locator(".mute").click()
    expect(seven.locator(".peak")).to_have_text("−74,0")
    click("Обзор")
    click("Аудио")
    expect(page.locator(".heading .on")).to_have_text("Настройки")
    expect(page.locator("#changes")).to_be_hidden()
    # Hold the actual PUT response while a second edit is made.
    page.set_viewport_size({"width": 1366, "height": 900})
    pending = []
    page.route("**/api/v2/draft?*", lambda route: pending.append(route))
    fader = ch.locator(".fader")
    fader.press("ArrowDown")
    with page.expect_request("**/api/v2/draft?*"):
        page.locator("#save").click()
    page.wait_for_timeout(50)
    assert len(pending) == 1
    fader.press("ArrowDown")
    expected = ch.locator(".gain button").inner_text()
    pending[0].fulfill(response=pending[0].fetch())
    expect(page.locator("#toast")).to_contain_text("Черновик сохранён")
    expect(ch.locator(".gain button")).to_have_text(expected)
    expect(page.locator("#save")).to_be_enabled()
    page.unroute("**/api/v2/draft?*")
    second = page.context.new_page()
    second.set_default_timeout(6000)
    second.goto(page.url)
    second.get_by_role("button", name="Аудио", exact=True).first.click()
    other = second.locator("#aes67-outputs .strip").nth(1)
    other.locator(".fader").press("ArrowUp")
    local = other.locator(".gain button").inner_text()
    held = []
    page.route("**/api/v2/apply?*", lambda route: held.append(route))
    with page.expect_request("**/api/v2/apply?*"):
        page.evaluate(
            "document.querySelector('#apply').click(); document.querySelector('#apply').click()"
        )
    expect(page.locator("#discard")).to_be_disabled()
    expect(page.locator("#panic")).to_be_enabled()
    expect(page.locator(".heading .refresh")).to_be_disabled()
    assert len(held) == 1
    held.pop().abort()
    expect(page.locator("#apply")).to_be_enabled()
    expect(page.locator("#save")).to_be_disabled()
    expect(ch.locator(".gain button")).to_have_text(expected)
    second.locator("#save").click()
    expect(second.locator("#toast")).to_contain_text("Редакция изменилась")
    expect(other.locator(".gain button")).to_have_text(local)
    second.locator("#discard").click()
    expect(second.locator("#save")).to_be_disabled()
    second.close()
    fader.press("ArrowDown")
    with page.expect_request("**/api/v2/apply?*"):
        page.locator("#apply").click()
    fader.press("ArrowDown")
    later = ch.locator(".gain button").inner_text()
    held.pop().continue_()
    expect(page.locator("#toast")).to_contain_text("Редакция применена")
    expect(ch.locator(".gain button")).to_have_text(later)
    expect(page.locator("#save")).to_be_enabled()
    assert not errors, errors
    click("Сообщения")
    sent = []
    page.on(
        "request",
        lambda req: sent.append(req.url) if "/api/v2/command" in req.url else None,
    )
    page.evaluate("""() => {
        window.previewStarts = []
        const play = HTMLMediaElement.prototype.play
        HTMLMediaElement.prototype.play = function() {
            previewStarts.push(this.currentTime)
            return play.call(this)
        }
    }""")
    click("Первый звонок")
    click("Прослушать в браузере")
    page.wait_for_timeout(350)
    click("Пауза")
    click("Второй звонок")
    click("Прослушать в браузере")
    assert page.evaluate("previewStarts") == [0, 0]
    assert sent == []
    click("Плеер")
    expect(
        page.get_by_role("button", name="Остановить плеер", exact=True)
    ).to_be_enabled()


def test_matrix_and_recovery_v2(tmp_path, monkeypatch, player):
    from player.tests.test_control_v2 import seed

    seed(tmp_path, player[2])
    monkeypatch.setenv("PLAYER_V2", "1")
    run_ui(tmp_path, monkeypatch, player, True, exercise_matrix)


def exercise_matrix(page, click, expect, artifacts, errors):
    page.add_init_script("""window.sockets = [];
        window.WebSocket = class extends WebSocket {
            constructor(...args) {
                super(...args)
                sockets.push(this)
            }
        }
    """)
    page.reload()
    expect(page.locator("#engine")).to_have_class("good")
    click("Настройки")
    click("Копия конфигурации")
    page.get_by_text("Дополнительно", exact=True).click()
    click("Редактор JSON")
    edit = page.locator("dialog textarea")
    doc = json.loads(edit.input_value())
    music = doc["players"][0]
    doc["players"].extend(
        dict(music, id=i, name=f"Общий источник с длинным названием {i}")
        for i in (3, 4, 5, 7, 8, 9, 6)
    )
    doc["outputs"][6]["name"] = "Фойе второго этажа"
    edit.fill(json.dumps(doc))
    page.once("dialog", lambda d: d.accept())
    click("Проверить и сохранить черновик")
    expect(page.locator("dialog")).not_to_be_visible()
    page.set_viewport_size({"width": 390, "height": 635})
    for tab in ("Матрица", "Плееры"):
        click(tab)
        grid = page.locator(".routingGrid")
        expect(grid.locator("thead th[scope=col]")).to_have_count(10)
        expect(grid.locator("tbody th[scope=row]")).to_have_count(8)
        expect(grid.locator("thead th").last).to_contain_text("P6")
        row = grid.locator("tbody tr").nth(6)
        expect(row.locator("th")).to_contain_text("CH7")
        cell = row.locator("td button").last
        expect(cell).to_have_attribute("data-cell", "6:7")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        grid.scroll_into_view_if_needed()
        grid.evaluate("el => el.scrollTo(el.scrollWidth,el.scrollHeight)")
        page.wait_for_function("""() => {
          const grid = document.querySelector('.routingGrid')
          const box = grid.getBoundingClientRect()
          const header = grid.querySelector('thead th:last-child').getBoundingClientRect()
          const row = grid.querySelector('tbody tr:last-child th').getBoundingClientRect()
          const corner = grid.querySelector('thead th:first-child')
          return corner.contains(document.elementFromPoint(box.left + 15, box.top + 20)) &&
            grid.scrollTop > 0 && grid.scrollLeft > 0 &&
            Math.abs(box.top - header.top) <= 1 && Math.abs(box.left - row.left) <= 1 &&
            row.bottom <= box.bottom + 1 && header.right <= box.right + 1
        }""")
        page.screenshot(path=artifacts / f"routes-{tab}-390.png")
        cell.click()
        expect(page.locator(".inlineRoute h2")).to_contain_text("P6")
        expect(page.locator(".inlineRoute h2")).to_contain_text("CH7")
        if tab == "Матрица":
            page.locator(".inlineRoute input.db").fill("-8")
            page.locator(".inlineRoute input.db").press("Tab")
            with page.expect_response(
                lambda r: "/api/v2/draft?" in r.url and r.request.method == "PUT"
            ) as saved:
                click("Готово")
            assert saved.value.ok
            submitted = saved.value.request.post_data_json
            assert [
                (r["player"], r["output"], r["gainDb"]) for r in submitted["routes"]
            ] == [(1, 1, 0), (2, 2, 0), (6, 7, -8)]
            expect(page.locator("#save")).to_be_disabled()
            assert (page.request.get(page.url + "api/v2/state").json()["revision"]) == 1
            page.reload()
            expect(page.locator("#engine")).to_have_class("good")
        else:
            expect(page.locator(".inlineRoute input.db")).to_have_value("-8")
            click("Отмена")
            expect(cell).to_have_text("-8 дБ")
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/command" in r.url else None)
    page.evaluate("sockets.at(-1).close()")
    expect(page.locator("#engine")).to_have_text("Нет связи")
    expect(page.locator("#engine")).to_have_class("good")
    assert page.evaluate("sockets.length") == 2
    assert not sent
    page.once("dialog", lambda d: d.accept())
    click("Вернуть активную")
    expect(page.locator("#changes")).to_be_hidden()
    click("Матрица")
    expect(page.locator(".routingGrid tbody td")).to_have_count(16)
    assert not errors, errors


def test_host_controls_v2(tmp_path, monkeypatch, player):
    from player.tests.test_control_v2 import seed

    seed(tmp_path, player[2])
    monkeypatch.setenv("PLAYER_V2", "1")
    run_ui(tmp_path, monkeypatch, player, True, exercise_host)


def exercise_host(page, click, expect, artifacts, errors):
    # Browser contract only. No command can reach the host or a real interface.
    page.route(
        "**/api/v2/device",
        lambda r: r.fulfill(
            json=dict(
                interfaces=["eth1"],
                audioInterfaces=["eth1"],
                temperatureC=40.1,
                usb=[dict(name="sdb", mountpoints=[None], uuid=None, size=4096)],
                actions=["poweroff", "other"],
                pending=False,
            )
        ),
    )
    page.route(
        "**/api/v2/device/action?*", lambda r: r.fulfill(json={"accepted": True})
    )
    page.route(
        "**/api/v2/network/*",
        lambda r: r.fulfill(
            json=dict(
                command=["eth1", "DHCP"],
                timeout=60,
                pending="check",
                expiresIn=60,
                ok=True,
            )
        ),
    )
    click("Настройки")
    click("Устройство")
    expect(page.locator("#body")).to_contain_text("40.1 °C")
    click("Хранение")
    expect(page.locator("#body")).to_contain_text("Не смонтирован")
    click("Сеть")
    click("Новый аудиопрофиль")
    page.locator("dialog select").nth(1).select_option("untagged")
    with page.expect_request("**/network/plan") as plan:
        click("Предпросмотр")
    assert "vid" not in plan.value.post_data_json
    page.locator("dialog input[type=password]").fill("test")
    click("Применить на 60 секунд")
    with page.expect_request("**/network/rollback?name=check"):
        click("Отменить профиль")
    expect(page.locator("dialog")).not_to_be_visible()
    click("Обслуживание")
    click("Выключить устройство")
    expect(page.locator("dialog")).to_contain_text("прерывание звука")
    page.locator("dialog input[type=password]").fill("test")
    page.once("dialog", lambda d: d.accept())
    with page.expect_request(
        "**/device/action?action=poweroff&confirm=true"
    ) as request:
        page.locator("dialog button.danger").click()
    assert request.value.post_data_json == {"password": "test"}
    expect(page.locator("dialog")).not_to_be_visible()
    assert not errors, errors


def test_empty_installation_v2(tmp_path, monkeypatch, player):
    monkeypatch.delenv("PLAYER_V2", raising=False)
    wav = tmp_path / "Первая.wav"
    (tmp_path / "media" / player[2]).rename(wav)

    def exercise(page, click, expect, artifacts, errors):
        expect(page.locator("main")).to_contain_text("Нет плееров")
        for name in ["Плееры", "Матрица", "Сообщения", "MQTT", "Файлы"]:
            click(name)
            assert not errors, errors
        page.locator("#body [type=file]").set_input_files(wav)
        expect(page.locator("#toast")).to_have_text("Файлы загружены")
        click("Плееры")
        click("+ Плеер")
        page.locator("dialog input[type=text]").fill("Плейлист")
        click("Создать")
        click("+ Треки")
        page.locator("dialog input[type=checkbox]").check()
        click("Добавить")
        expect(page.locator(".editor")).to_contain_text(wav.name)
        click("+ Треки")
        page.locator("dialog input[type=checkbox]").check()
        click("Добавить")
        rows = page.locator(".editor [data-track-id]")
        expect(rows).to_have_count(2)
        rows.first.drag_to(rows.last)
        expect(rows.first).to_have_attribute("data-track-id", "2")
        rows.first.locator("button").click()
        click("Ниже")
        expect(rows.first).to_have_attribute("data-track-id", "1")
        click("+ Плеер")
        page.locator("dialog input[type=text]").fill("Звонки")
        page.locator("dialog select").select_option("messages")
        click("Создать")
        click("+ Треки")
        click("+ Сообщение")
        page.locator(".messageName").fill("Первый")
        page.locator(".messageEditor .fields select").first.select_option("0")
        expect(page.locator(".registry td button")).to_contain_text(wav.name)
        click("Матрица")
        for player_id in [1, 2]:
            page.locator(f'[data-cell="{player_id}:3"]').click()
            click("Готово")
        with page.expect_response("**/api/v2/apply?*") as response:
            page.locator("#apply").click()
        assert response.value.ok
        expect(page.locator("#revision")).to_contain_text("№ 2")
        click("Обзор")
        click("Пуск · Плейлист")
        expect(page.locator(".deck.live")).to_have_count(1)
        page.locator("#panic").click()
        expect(page.locator(".deck.live")).to_have_count(0)
        page.reload()
        click("Плееры")
        expect(page.locator(".roster button")).to_have_count(2)
        # A rejected PUT must leave the current editor and the local value intact.
        page.locator(".roster button").first.click()
        page.locator(".options summary").click()
        title = page.get_by_label("Название", exact=True).first
        title.fill("Новая музыка")
        page.route(
            "**/api/v2/draft?*",
            lambda r: r.fulfill(status=507, json={"detail": "Нет места"}),
        )
        page.locator("#save").click()
        expect(page.locator("#toast")).to_contain_text("Нет места")
        expect(title).to_be_visible()
        expect(title).to_have_value("Новая музыка")
        page.unroute("**/api/v2/draft?*")
        page.locator("#save").click()
        expect(page.locator("#save")).to_be_disabled()
        assert not errors, errors

    run_ui(tmp_path, monkeypatch, player, True, exercise)


def test_broker_setup_v2(tmp_path, monkeypatch, player):
    if not shutil.which("mosquitto"):
        pytest.skip("Mosquitto")
    from player.tests.test_control_v2 import seed
    from player.tests.test_mqtt import local_certificate
    from player.mqtt import mqtt

    seed(tmp_path, player[2])
    local_certificate(tmp_path)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    conf = tmp_path / "broker.conf"
    conf.write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous true\n"
        "certfile mqtt-ca.crt\nkeyfile test.key\n"
    )
    broker = subprocess.Popen(["mosquitto", "-c", conf.name], cwd=tmp_path)
    password = secrets.token_urlsafe(24)

    def exercise(page, click, expect, artifacts, errors):
        click("MQTT")
        click("Подключения")
        expect(page.locator("#body")).to_contain_text("Нет подключений")
        click("+ Подключение")
        for key, value in [
            ("client", "local-test"),
            ("host", "127.0.0.1"),
            ("port", str(port)),
            ("username", "local"),
            ("brokerPassword", "test"),
            ("admin", "wrong"),
        ]:
            page.locator(f"dialog [name={key}]").fill(value)
        page.get_by_label("Управление", exact=True).check()
        click("Сохранить")
        expect(page.locator("dialog [role=alert]")).to_be_visible()
        expect(page.locator("dialog [name=client]")).to_have_value("local-test")
        page.locator("dialog [name=admin]").fill(password)
        click("Сохранить")
        expect(page.locator("dialog")).not_to_be_visible()
        click("Подключения")
        expect(page.locator("#body .grid")).to_contain_text("Подключён", timeout=9000)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        client.tls_set(ca_certs=str(tmp_path / "mqtt-ca.crt"))
        client.connect("127.0.0.1", port)
        client.loop_start()
        try:
            click("Команды")
            codes = page.locator("#body code")
            assert codes.first.inner_text() == "aes67/player/v2/player/1/cmd/play"
            client.publish(
                codes.first.inner_text(), codes.nth(1).inner_text(), qos=1
            ).wait_for_publish(2)
            click("Обзор")
            expect(page.locator(".deck.live")).to_have_count(1)
            page.locator("#panic").click()
            click("MQTT")
            click("Журнал")
            expect(page.locator("article:visible")).to_contain_text("accepted")
            click("Подключения")
            click("Редактировать")
            click("Удалить")
            page.locator("dialog [name=admin]").fill(password)
            click("Подтвердить удаление")
            expect(page.locator("dialog")).not_to_be_visible()
            click("Подключения")
            expect(page.locator("#body")).to_contain_text("Нет подключений")
        finally:
            client.disconnect()
            client.loop_stop()
        assert not errors, errors

    try:
        run_ui(tmp_path, monkeypatch, player, True, exercise, password=password)
    finally:
        broker.terminate()
        broker.wait(timeout=5)
