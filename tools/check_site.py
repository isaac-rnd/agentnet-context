"""Run against the isolated local Pages artifact in CI before deployment."""
from pathlib import Path
import shutil

from playwright.sync_api import sync_playwright


def check():
    site = Path(__file__).resolve().parents[1] / "site"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        for width in (390, 1170):
            page.set_viewport_size(dict(width=width, height=820))
            for path in sorted(site.glob("*.html")):
                page.goto(path.as_uri())
                assert page.evaluate("document.body.scrollWidth") <= width, (width, path)
            page.goto((site / "graph.html").as_uri())
            page.locator("button.node", has_text="signal_delay").click()
            assert "possible_event:orders.delay.v1" in page.locator("#neighbors").inner_text()
            page.locator("button.node", has_text="register_alerts").click()
            assert "bus.subscribe" in page.locator("#body").inner_text()
            page.locator("#reset").click()
            page.locator("#filter").fill("SLA-3")
            assert "45 minutes" in page.locator("#body").inner_text()
            page.goto((site / "links.html").as_uri())
            page.locator("button.node", has_text="deliveryOverdue").click()
            assert "testBoundary" in page.locator("#neighbors").inner_text()
            page.locator("#reset").click()
            page.locator("button.node", has_text="exponentialBackoff").click()
            assert "testDelay" in page.locator("#neighbors").inner_text()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check()
