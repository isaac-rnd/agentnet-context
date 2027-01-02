"""Build only the public guides, failing on dangling local links and fragments."""
from pathlib import Path
from html import escape, unescape
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet import __version__
from agentnet.graph import export
from agentnet.dashboard import export as dashboard
from agentnet.store import sync

REPO = "https://github.com/isaac-rnd/agentnet-context"
GUIDES = {
    "quickstart": "Start here",
    "start": "Set up AgentNet",
    "connectors": "Documents, rules, notes",
    "team": "Share with your team",
    "examples": "Demos",
    "changelog": "What's new",
    "advanced-setup": "Advanced setup",
    "advanced-sources": "Advanced sources",
    "adaptive": "Adaptive context",
    "repository": "Repository intelligence",
    "verification": "Focus & verification",
    "preflight": "Patch preflight",
    "intelligence": "Autonomous context",
    "measurement": "Client benchmarks",
    "routing": "Routing and deltas",
    "regression": "Regression checks",
    "behavior": "Behavior Diff",
    "workspace": "Dashboard & memory",
    "mapping": "Business to code",
    "decisions": "Decision history",
    "requirements": "Rules across services",
    "clients": "Agent tools",
    "embeddings": "Local models",
    "architecture": "Design & validation",
    "comparison": "Evaluation results",
    "ledger": "Usage ledger",
    "evaluation": "Measure a task",
    "benchmark": "Cost benchmark",
    "replay": "Open-source trials",
    "contributing": "Contributing",
}
# Guides from here on are for people who need more than the basics.
ADVANCED = "advanced-setup"
SOURCES = {name: ROOT / ("CHANGELOG.md" if name == "changelog" else "docs/index.md" if name=="quickstart" else f"docs/{name}.md")
           for name in GUIDES}
OUTPUT = ROOT / "site"


def render(path):
    binary = shutil.which("pandoc")
    if not binary:
        from pypandoc import get_pandoc_path
        binary = get_pandoc_path()
    return subprocess.check_output([binary, "-f", "gfm-raw_html", "-t", "html5",
                                    "--wrap=none", "--no-highlight", str(path)], encoding="utf8")


def build():
    pages = {k: render(p) for k, p in SOURCES.items()}
    targets = {p: k for k, p in SOURCES.items()}
    if OUTPUT.is_symlink():
        raise ValueError("Refusing symlinked output")
    OUTPUT.mkdir(exist_ok=True)
    if any(OUTPUT.iterdir()) and not (OUTPUT / ".agentnet-docs").is_file():
        raise ValueError("Choose an empty site directory")
    shutil.rmtree(OUTPUT)
    OUTPUT.mkdir()
    (OUTPUT / ".agentnet-docs").touch()
    for asset in ("guide.css", "guide.js", "review-screen.png", "app-context.png", "app-sources.png", "app-link.png", "rulebook.png"):
        shutil.copy(ROOT / "docs" / asset, OUTPUT)
    from agentnet.savings import export as savings
    savings([ROOT/"examples/paired-usage.json"],OUTPUT/"savings.html")
    from tools.build_extension import package
    package(OUTPUT / "agentnet-context-1.7.0.vsix")
    from agentnet.features import canonical
    sample=dict(checked=None,valid_until=None,status="Example",grant="required",
                records=[dict(id=key,provider=provider,reader=reader,kind=kind) for key,provider,reader,kind in [
                ("OPS-12","jira","delegated","ticket"),("SLA-3","confluence","delegated","policy"),
                ("PR-17","github_pr","delegated","change"),("RET-42","file","local","ticket")]])
    template=(ROOT/"agentnet/access.html").read_text(encoding="utf8")
    (OUTPUT/"access.html").write_text(template.replace("@ACCESS@",canonical(sample))
        .replace("Private snapshot","Synthetic demo · No accounts connected"),encoding="utf8")
    # Copy only the designated public example, never a database or a user export.
    with tempfile.TemporaryDirectory() as folder:
        for rel in ("agentnet.json", "shop/returns.py", "shop/test_returns.py", "shop/README.md",
                    "records/request.md", "records/change.md", "records/policy.md", "records/thread.md",
                    "fulfillment.json", "fulfillment/java/Dispatch.java", "fulfillment/java/DispatchTest.java",
                    "fulfillment/web/retry.ts", "fulfillment/web/retry.test.ts", "records/fulfillment.md",
                    "network.json", "orders/dispatch.py", "alerts/worker.py",
                    "records/event.md", "records/event-rule.md", "records/event-legacy.md"):
            target = Path(folder) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "examples" / rel, target)
        from tools.demo_verification import experiment
        metrics=experiment(Path(folder)/"verification")
        viewer=(ROOT/"docs/verify.html").read_text(encoding="utf8")
        (OUTPUT/"verify.html").write_text(viewer.replace("@DATA@",canonical(metrics).replace("<",r"\u003c")),encoding="utf8")
        from tools.demo_preflight import build as preflight_demo
        preflight_demo(Path(folder)/"staged", OUTPUT/"patch.html")
        from tools.demo_behavior import example
        demo_root = Path(folder) / "returns"
        example(demo_root)
        diff = OUTPUT / "changes.html"
        dashboard(demo_root / "business.json", "RET-42", diff, scope={"product":"shop"},
                  base=demo_root/"base.json", candidate=demo_root/"candidate.json")
        diff.write_text(diff.read_text(encoding="utf8").replace(">Developer workspace<",
                        ">Example workspace · Synthetic data<"),encoding="utf8")
        policy = Path(folder) / "records/policy.md"
        policy.write_text(policy.read_text().replace("North","South"))
        manifest = Path(folder) / "agentnet.json"
        sync(manifest)
        dashboard(manifest, "RET-42", OUTPUT / "dashboard.html")
        demo = OUTPUT / "dashboard.html"
        demo.write_text(demo.read_text(encoding="utf8").replace(">Developer workspace<",
                        ">Example workspace · Synthetic data<"),encoding="utf8")
        manifest = Path(folder) / "network.json"
        sync(manifest)
        result = export(manifest, "src/OPS-12", OUTPUT / "graph.html")
        if result["nodes"] != 4:
            raise ValueError("Unexpected demo graph")
        manifest = Path(folder) / "fulfillment.json"
        sync(manifest)
        result = export(manifest, "src/OPS-24", OUTPUT / "links.html", semantic=True)
        if result["nodes"] != 5 or result["edges"] != 4:
            raise ValueError("Missing implementation or caller in the semantic graph")
    for key, body in pages.items():
        source = SOURCES[key]

        def link(match):
            dest = unescape(match[1])
            for asset in ("graph.html", "links.html", "dashboard.html", "changes.html", "patch.html", "verify.html", "savings.html"):
                if dest == "https://isaac-rnd.github.io/agentnet-context/" + asset and (OUTPUT / asset).exists():
                    return f'href="{asset}"'
            if dest.startswith("https://"):
                return match[0]
            rel, _, fragment = dest.partition("#")
            path = (source.parent / rel).resolve() if rel else source
            if not path.is_relative_to(ROOT) or not path.is_file():
                raise ValueError(f"Broken link in {key} to {dest}")
            if path in targets:
                name = targets[path]
                if fragment and f'id="{fragment}"' not in pages[name]:
                    raise ValueError(f"Missing anchor in {key} to {dest}")
                href = name + ".html"
            else:
                href = REPO + "/blob/main/" + path.relative_to(ROOT).as_posix()
            return 'href="' + escape(href + ("#" + fragment if fragment else "")) + '"'

        body = re.sub(r'href="([^"]*)"', link, body)
        nav = "".join(("</div><b>Advanced</b><div>" if n == ADVANCED else "")+f'<a href="{n}.html" aria-current="{str(key == n).lower()}">{escape(t)}</a>'
                      for n, t in GUIDES.items())
        toc = "".join(f'<a href="#{anchor}">{title}</a>'
                      for anchor, title in re.findall(r'<h2 id="([^"]+)">(.+?)</h2>', body))
        page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(GUIDES[key])} · AgentNet Context</title>
<link rel="stylesheet" href="guide.css"><script defer src="guide.js"></script></head>
<body><header><a class="logo" href="index.html"><svg width="33" height="33" viewBox="0 0 32 32" aria-hidden="true">
<path stroke="#54dfbb" stroke-width="2" fill="none" d="M5 24L15 6L27 24L5 24L20 16"/>
<g fill="#54dfbb"><circle cx="5" cy="24" r="4"/><circle cx="15" cy="6" r="4"/><circle cx="27" cy="24" r="4"/></g></svg>
AgentNet <span>Context</span></a><small>v{__version__}</small><a href="{REPO}">GitHub ↗</a></header>
<div class="layout"><nav aria-label="Guides"><b>Documentation</b><div>{nav}</div></nav>
<main><article>{body}</article><footer><a href="{REPO}/edit/main/{source.relative_to(ROOT)}">Edit this guide ↗</a>
<a href="{REPO}/issues">Report an issue ↗</a></footer></main>
<aside><b>On this page</b>{toc}</aside></div></body></html>"""
        (OUTPUT / (key + ".html")).write_text(page, encoding="utf8")
    for name in ("graph","changes"):
        for suffix in (".mp4",".svg"):
            shutil.copy(ROOT/"docs/films"/(name+suffix),OUTPUT/(name+suffix))
    shutil.copy(ROOT/"docs/launch.html",OUTPUT/"index.html")
    print(f"Built and checked {len(pages)} guides for v{__version__}")


if __name__ == "__main__":
    build()
