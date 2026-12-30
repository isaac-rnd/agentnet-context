"""Build only the public guides, failing on dangling local links and fragments."""
from pathlib import Path
from html import escape, unescape
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet import __version__

REPO = "https://github.com/isaac-rnd/agentnet-context"
GUIDES = {
    "index": "Quickstart",
    "requirements": "Rules across services",
    "clients": "Claude Code & Copilot",
    "connectors": "Sources & rules",
    "embeddings": "Local models",
    "architecture": "Design & validation",
    "contributing": "Contributing",
    "changelog": "Changelog",
}
SOURCES = {name: ROOT / ("CHANGELOG.md" if name == "changelog" else f"docs/{name}.md")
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
    for asset in ("guide.css", "guide.js"):
        shutil.copy(ROOT / "docs" / asset, OUTPUT)
    for key, body in pages.items():
        source = SOURCES[key]

        def link(match):
            dest = unescape(match[1])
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
        nav = "".join(f'<a href="{n}.html" aria-current="{str(key == n).lower()}">{escape(t)}</a>'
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
<div class="layout"><nav aria-label="Guides"><b>Documentation</b>{nav}</nav>
<main><article>{body}</article><footer><a href="{REPO}/edit/main/{source.relative_to(ROOT)}">Edit this guide ↗</a>
<a href="{REPO}/issues">Report an issue ↗</a></footer></main>
<aside><b>On this page</b>{toc}</aside></div></body></html>"""
        (OUTPUT / (key + ".html")).write_text(page, encoding="utf8")
    print(f"Built and checked {len(pages)} guides for v{__version__}")


if __name__ == "__main__":
    build()
