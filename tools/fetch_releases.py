"""Opt-in download of fixed, digest-checked evaluation inputs. No code is executed."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit

from probe_releases import PROJECTS, SLUG_TEST


def fetch(url):
    with urlopen(url, timeout=45) as response:
        body = response.read(4_000_001)
    if len(body) > 4_000_000:
        raise ValueError("Unexpected evaluation input size")
    return body


def save(path, data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Unexpected digest for " + path.name)
    if path.exists() and path.read_bytes() == data:
        return
    with path.open("xb") as f:
        f.write(data)


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (expected, _, _) in PROJECTS.items():
        package, version = name.rsplit("-", 1)
        metadata = json.loads(fetch(f"https://pypi.org/pypi/{package}/{version}/json"))
        url = next(r["url"] for r in metadata["urls"] if r["packagetype"] == "sdist")
        if urlsplit(url).scheme != "https" or urlsplit(url).netloc != "files.pythonhosted.org":
            raise ValueError("Unexpected package host")
        save(directory / (name + ".tar.gz"), fetch(url), expected)
    url = "https://raw.githubusercontent.com/un33k/python-slugify/v8.0.4/test.py"
    save(directory / "test.py", fetch(url), SLUG_TEST)


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("directory", type=Path)
    prepare(args.parse_args().directory)
