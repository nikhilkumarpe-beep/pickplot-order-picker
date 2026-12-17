"""Isolated supervisor panel check using Playwright and synthetic orders."""

import csv
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jinja2 import Template
from playwright.sync_api import expect, sync_playwright


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "app/templates/supervisor/panel.html").read_text()
    start = html.index('<form class="order-filters"')
    fragment = html[start : html.index("</table>", start) + 8]
    now = datetime.now(UTC)
    orders = [
        ({"external_ref": ref, "due_at": due, "priority": 10, "id": i}, state)
        for i, (ref, due, state) in enumerate(
            [
                ('=1,"x"', now, "queued"),
                ("Soon", now + timedelta(minutes=5), "in progress"),
                ("Closed", now, "completed"),
                ("Unknown", None, "queued"),
            ]
        )
    ]
    panel = Template(fragment, autoescape=True).render(
        data={"now": now, "cutoff": now + timedelta(minutes=10), "orders": orders},
        base="",
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        page.set_content(
            '<button id="refresh"></button><div id="updates">' + panel + "</div>"
        )
        page.evaluate("() => { window.WebSocket = class {}; }")
        page.add_script_tag(path=str(root / "app/static/supervisor.js"))
        visible = page.locator("[data-order-ref]:visible")
        page.select_option("[name=deadline]", "risk")
        expect(visible).to_have_count(2)
        page.select_option("[name=deadline]", "late")
        expect(visible).to_have_count(1)
        with page.expect_download() as download:
            page.click("#export-orders")
        with download.value.path().open(newline="") as stream:
            rows = list(csv.reader(stream))
        assert len(rows) == 2 and rows[1][0] == chr(39) + str(
            orders[0][0]["external_ref"]
        )
        page.select_option("[name=deadline]", "missing")
        expect(visible).to_contain_text("Unknown")
        page.click("button[type=reset]")
        expect(visible).to_have_count(4)
        browser.close()


if __name__ == "__main__":
    main()
