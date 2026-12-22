"""Isolated Chromium tabs against one real Control and File Runtime."""

import json
import time
from player.tests.test_browser import run_ui
from player.tests.test_control_v2 import seed


def test_tabs(tmp_path, monkeypatch, player):
    seed(tmp_path, player[2])
    monkeypatch.setenv("PLAYER_V2", "1")
    run_ui(tmp_path, monkeypatch, player, True, measure)


def measure(page, click, expect, artifacts, errors):
    frames = []
    tabs = []

    def watch(tab):
        seen = []
        frames.append(seen)
        tabs.append(tab)
        tab.on(
            "websocket",
            lambda ws: ws.on("framereceived", lambda raw: seen.append(json.loads(raw))),
        )
        tab.goto(page.url)
        expect(tab.locator("main")).to_be_visible()

    watch(page)
    for count in (1, 5, 20):
        while len(tabs) < count:
            watch(page.context.new_page())
        page.wait_for_timeout(500)
        for seen in frames:
            seen.clear()
        latencies = []
        for _ in range(5):
            with page.expect_response("**/api/v2/stopAll") as result:
                start = time.perf_counter()
                page.locator("#panic").evaluate("button => button.click()")
            assert result.value.ok
            latencies.append(round(1000 * (time.perf_counter() - start), 1))
            page.wait_for_timeout(200)
        print("tabs", count, "http_ms", latencies, "min_frames", min(map(len, frames)))
        assert all(len(rows) >= 2 for rows in frames)
        assert all("engine" in row for rows in frames for row in rows)
    assert not errors
