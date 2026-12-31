"""Use a disposable home, real CLI and Node host shim to verify the release."""
from pathlib import Path
import tempfile
import os
import subprocess
import sys
import shutil

ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    repo=base/"sample project"
    shutil.copytree(ROOT/"examples/shop",repo)
    env=dict(os.environ,HOME=str(base),USERPROFILE=str(base),PYTHONPATH="")
    def run(*args):
        subprocess.run(args,env=env,cwd=repo,check=True,timeout=120)
    run("git","init","-q")
    run("git","add",".")
    run("git","-c","user.name=Test","-c","user.email=demo@example.org","commit","-qm","init")
    run(sys.executable,ROOT/"install.py",repo)
    run("node",ROOT/"vscode/smoke.js",repo)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which("google-chrome"))
        page=browser.new_page()
        page.goto((base/"view0.html").as_uri())
        page.locator("button.node",has_text="return_allowed").first.click(timeout=4000)
        assert "return_allowed" in page.locator("#body").inner_text()
        page.goto((base/"view1.html").as_uri())
        page.select_option("#action"," --suspend",timeout=4000)
        assert "--suspend" in page.locator("#cmd").inner_text()
        page.goto((base/"view2.html").as_uri())
        assert "No staged changes" in page.locator("#reason").inner_text()
        browser.close()
        print("Three webview templates executed in Chromium.")
