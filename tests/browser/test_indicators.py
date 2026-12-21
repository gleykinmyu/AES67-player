import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def test_signals():
    ui = Path(__file__).resolve().parents[2] / "common/ui"
    doc = {"active": {}, "shows": {"demo": {}}, "outputs": []}
    data = {
        "session": {"csrf": "test"},
        "draft": {"version": 1, "activeRevision": 1, "document": doc},
        "installation": doc,
        "files": [],
        "diagnostics": {"issues": []},
    }

    def serve(route):
        name = route.request.url.split("?")[0].split("/")[-1]
        if name in data:
            route.fulfill(json=data[name])
        elif name in {"index.html", "panel.js", "panel.css", "deck.js"}:
            route.fulfill(path=ui / name)
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("BROWSER", "chrome"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", serve)
        page.add_init_script("""window.WebSocket=class {
            constructor(){window.socket=this}
            push(data){this.onmessage({data:JSON.stringify(data)})}
            close(){this.onclose({code:1006})}
        }""")
        page.goto("https://panel.test/index.html")
        page.wait_for_function("!!window.socket")
        engine = page.locator('[data-signal="engine"]')
        rtp = page.locator('[data-signal="rtp"]')
        ptp = page.locator('[data-signal="ptp"]')
        health = page.locator("#health")

        def send(**fields):
            snapshot = dict(engine="1", ready=True, ptp="locked", xruns=0, drops=0, revision=1)
            page.evaluate("s=>socket.push(s)", snapshot | fields)

        send()
        expect(engine).to_have_attribute("data-tone", "ok")
        expect(ptp).to_have_attribute("data-tone", "ok")
        expect(rtp).to_contain_text("Нет данных")
        for width in (320, 768, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.locator("header").evaluate("e=>e.scrollWidth <= e.clientWidth")
        rtp.click()
        expect(page.locator('[data-detail="rtp"]')).to_be_focused()
        send(ptp="disabled")
        expect(rtp).to_contain_text("Выкл.")
        expect(ptp).to_contain_text("Выкл.")
        send(ptp="unknown", ready=False, xruns=2, configSource="internal-backup")
        expect(engine).to_have_attribute("data-tone", "warn")
        expect(ptp).to_have_attribute("data-tone", "warn")
        expect(health).to_contain_text("только чтение")
        expect(page.locator('[data-detail="engine"]')).to_contain_text("XRUN 2")
        page.evaluate("socket.push({error:'ENGINE'})")
        expect(engine).to_have_attribute("data-tone", "bad")
        send()
        expect(health).to_have_text("Данные устарели", timeout=5000)
        expect(page.locator('[data-tone="ok"]')).to_have_count(0)
        send()
        expect(ptp).to_have_attribute("data-tone", "ok")
        page.evaluate("socket.close()")
        expect(health).to_have_text("Нет связи с панелью")
        expect(page.locator('[data-tone="ok"]')).to_have_count(0)
        assert not errors
        browser.close()
