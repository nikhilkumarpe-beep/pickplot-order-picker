import os
from functools import partial
from pathlib import Path

import pytest
from playwright.sync_api import Route, expect, sync_playwright


def serve_vendor(route: Route, *, filename: Path) -> None:
    route.fulfill(
        path=filename,
        content_type="application/javascript",
        headers={"Access-Control-Allow-Origin": "*"},
    )


def test_picker_and_supervisor_end_to_end() -> None:
    url = os.getenv("PICKPLOT_E2E_URL")
    password = os.getenv("PICKPLOT_SEED_PASSWORD")
    if not url or not password:
        pytest.skip("Requires a running, disposable seeded server.")
    screenshots = os.getenv("PICKPLOT_SCREENSHOTS")
    chromium = os.getenv("PICKPLOT_CHROMIUM")
    vendor = os.getenv("PICKPLOT_E2E_VENDOR")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        picker = browser.new_page(viewport={"width": 420, "height": 760})
        supervisor = browser.new_page(viewport={"width": 1150, "height": 770})
        if vendor:
            modules = {
                "htmx.org@2.0.8/dist/htmx.min.js": "htmx.org/dist/htmx.min.js",
                "chart.js@4.5.1/dist/chart.umd.min.js": "chart.js/dist/chart.umd.min.js",
                "@zxing/browser@0.1.5/umd/zxing-browser.min.js": "@zxing/browser/umd/zxing-browser.min.js",
            }
            for page in (picker, supervisor):
                for remote, file in modules.items():
                    page.route(
                        "https://cdn.jsdelivr.net/npm/" + remote,
                        partial(serve_vendor, filename=Path(vendor) / file),
                    )
        try:
            picker.goto(url + "/picker")
            picker.get_by_label("Warehouse account").fill("ecom")
            picker.get_by_label("Picker email").fill("picker@example.com")
            picker.get_by_label("Password").fill(password)
            picker.get_by_role("button", name="Sign in").click()
            expect(picker.get_by_role("heading", name="Pick 3 × USB-C")).to_be_visible()
            expect(
                picker.get_by_role("heading", name="Route to your pick")
            ).to_be_visible()
            expect(picker.locator(".route-line")).to_be_visible()
            expect(
                picker.get_by_text("Ground floor · Packing area", exact=True)
            ).to_be_visible()
            if screenshots:
                picker.screenshot(
                    path=Path(screenshots) / "picker.png", animations="disabled"
                )

            supervisor.goto(url + "/supervisor")
            supervisor.get_by_label("Warehouse account").fill("ecom")
            supervisor.get_by_label("Email").fill("supervisor@example.com")
            supervisor.get_by_label("Password").fill(password)
            supervisor.get_by_role("button", name="Sign in").click()
            expect(supervisor.get_by_text("Live", exact=True)).to_be_visible()
            picker.get_by_label("Location code").fill("C-A-01")
            picker.get_by_label("Item code").fill("USB-C")
            picker.get_by_role("button", name="Pick one more").click(click_count=3)
            expect(picker.get_by_label("Quantity picked")).to_have_value("3")
            picker.get_by_role("button", name="Pick one more").click()
            expect(picker.get_by_label("Quantity picked")).to_have_value("3")
            picker.get_by_role("button", name="Pick one fewer").click()
            expect(picker.get_by_label("Quantity picked")).to_have_value("2")
            picker.get_by_role("button", name="Pick one more").click()
            missing = picker.get_by_text("Missing items or using a replacement?")
            missing.click()
            expect(picker.get_by_label("How did the pick go?")).to_be_visible()
            missing.click()
            supervisor.get_by_label("Find an order").fill("no-such-order")
            expect(
                supervisor.get_by_text("No orders match those filters.")
            ).to_be_visible()
            supervisor.get_by_role("button", name="Clear filters").click()
            expect(supervisor.get_by_text("Showing 1 of 1 orders.")).to_be_visible()
            picker.get_by_role("button", name="Record pick").click()
            expect(
                picker.get_by_role("heading", name="No assigned picks")
            ).to_be_visible()
            expect(supervisor.get_by_text("100.0%", exact=True)).to_be_visible(
                timeout=12_000
            )
            supervisor.get_by_label("Order status").select_option("completed")
            expect(supervisor.get_by_text("Showing 1 of 1 orders.")).to_be_visible()
            supervisor.get_by_role("button", name="Refresh").click()
            expect(supervisor.get_by_label("Order status")).to_have_value("completed")
            if screenshots:
                supervisor.wait_for_function("window.Chart?.getChart('orders-chart')")
                supervisor.screenshot(
                    path=Path(screenshots) / "supervisor.png", animations="disabled"
                )
        finally:
            browser.close()
