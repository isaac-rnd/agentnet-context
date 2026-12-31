"""Run against the isolated local Pages artifact in CI before deployment."""
import json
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
            page.goto((site / "index.html").as_uri())
            for url in page.locator("a[href],video[src]").evaluate_all("els=>els.map(e=>e.getAttribute('href')||e.getAttribute('src'))"):
                if not url.startswith(("https://","#","./")):
                    assert (site/url.split("#")[0]).is_file(),url
            assert page.evaluate("document.querySelector('.canvas').clientWidth<=document.querySelector('.lab').clientWidth")
            page.locator('[data-time="45"]').click()
            assert page.locator("#guard").inner_text()=="minutes >= 45"
            assert "matches" in page.locator("#badge").inner_text().lower()
            page.locator('[data-time="60"]').click()
            assert "late" in page.locator("#badge").inner_text().lower()
            page.goto((site / "savings.html").as_uri())
            assert "SYNTHETIC" in page.locator("#kind").inner_text()
            assert "1 of 2" in page.locator("#summary").inner_text()
            page.select_option("#project","returns")
            assert "1 of 1" in page.locator("#summary").inner_text()
            assert page.evaluate("document.body.scrollWidth") <= width
            page.goto((site / "verify.html").as_uri())
            assert "20 / 24" in page.locator("#score").inner_text()
            assert page.locator("#remaining details").count()==4
            page.locator("#restore").click()
            assert "22 / 24" in page.locator("#score").inner_text()
            assert page.locator("#remaining details").count()==2
            page.locator("#remaining summary").first.click()
            assert page.evaluate("document.body.scrollWidth") <= width
            page.locator("#remove").click()
            assert "30" in page.locator("#message").inner_text()
            page.goto((site / "patch.html").as_uri())
            assert "south" in page.locator("#pair").inner_text()
            assert "north" in page.locator("#pair").inner_text()
            assert page.locator("#grid button").count()==112
            page.select_option("#filter","fail")
            assert page.locator("#grid button").count()==3
            page.locator("#grid button").last.click()
            assert "29" in page.locator("#pair").inner_text()
            page.locator("#fixed").click()
            assert "PASS" in page.locator("#flag").inner_text()
            assert not page.locator("#test").is_visible()
            page.locator("#fault").click()
            assert page.locator("#snippet").is_visible()
            page.goto((site / "access.html").as_uri())
            page.locator("#search").fill("jira")
            assert page.locator("#rows tr").count()==1
            page.select_option("#action"," --suspend")
            assert "--suspend" in page.locator("#cmd").inner_text()
            page.goto((site / "changes.html").as_uri())
            assert "south" in page.locator("#caseFocus").inner_text()
            assert page.locator("#results tr").count()==9
            page.locator("#compare summary").click()
            assert page.evaluate("document.body.scrollWidth") <= width
            with page.expect_download() as report:
                page.locator("#prSave").click()
            body=report.value.path().read_text(encoding="utf8")
            assert body==page.locator("#prBody").text_content()
            assert "FAIL" in body and "Unexpected change | 1" in body
            assert "south" not in body and "RET-42" not in body
            page.locator("#compare summary").click()
            page.locator("#caseFilter").select_option("problem")
            assert page.locator("#results tr").count()==1
            page.locator("#caseFilter").select_option("ok")
            page.locator("#results button",has_text="inclusive").click()
            assert "30" in page.locator("#caseFocus").inner_text()
            page.locator("#graphTab").click()
            assert page.locator("#plot").is_visible()
            page.goto((site / "dashboard.html").as_uri())
            page.locator(".node",has_text="return_allowed").click()
            assert "test_standard" in page.locator("#detail").inner_text()
            page.locator("#filter").fill("POL-9")
            page.locator("#matches button",has_text="src/POL-9").click()
            assert "South" in page.locator("#detail pre").inner_text()
            page.locator("#diagTab").click()
            assert page.locator("#ranking tr").count()==7
            page.locator("#ranking button",has_text="test_standard").click()
            assert "test_standard" in page.locator("#detail h2").inner_text()
            page.locator("#policyTab").click()
            assert page.locator("#policy .primary").is_disabled()
            page.locator("input[type=checkbox]").check()
            with page.expect_download() as download:
                page.locator("#policy .primary").click()
            receipt=json.loads(download.value.path().read_text())
            assert receipt["ticket"]=="RET-42" and receipt["before"]!=receipt["after"]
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
