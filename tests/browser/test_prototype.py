from pathlib import Path
import os

from playwright.sync_api import sync_playwright


def test_offline_panel():
    """Exercise the standalone reference without the Control API."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=os.environ.get("BROWSER", "chrome"), args=["--mute-audio"]
        )
        page = browser.new_page(offline=True)
        errors, network = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda r: network.append(r.url) if r.url.startswith("http") else None)
        page.goto((Path(__file__).resolve().parents[2] / "docs/prototype/player-panel.html").as_uri())
        panel = page.locator("#ap-console")
        tabs = panel.locator(".apnav button")
        assert tabs.count() == 9
        for width in (320, 736, 1024):
            page.set_viewport_size({"width": width, "height": 960})
            for i in range(9):
                tabs.nth(i).click()
                assert panel.locator(f'[data-view="{i}"]').is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        tabs.nth(2).click()
        panel.locator('[data-act="rename-3"]').click()
        field = panel.locator("#ar-inspector .rename input")
        field.fill("Звонок перед началом")
        field.press("Enter")
        tabs.nth(0).click()
        assert panel.locator('[data-p="2"]').get_by_text("Звонок перед началом").is_visible()
        panel.locator('[data-p="2"] [data-act="cue-2"]').click()
        assert "−20" in panel.locator(".summary.ducked").inner_text()
        panel.locator('[data-ui="stop"]').click()
        assert "Играют 0" in panel.locator(".scopeinfo").inner_text()
        panel.locator('[data-ui="open"]').click()
        panel.locator('[data-a="file-0"]').click()
        assert panel.locator('[data-fileid="1"]').is_disabled()
        panel.locator(".apfoot select").select_option(label="Потеря PTP")
        panel.locator('[data-ui="lamp2"]').click()
        assert "Потеря" in panel.locator("#aes-diag .headline").inner_text()
        browser.close()
        assert not network
        assert not errors
