"""Score the rule finder on hand-labelled lines from a public company handbook.

Downloads about 60 pinned pages from gitlab.com. Labels are stored as positions and digests, never as text.
Sample 1 was scored blind once and then used for tuning. Sample 2 was scored blind after that.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentnet import facts
from agentnet.discovery import MODAL


def interval(k, n, z=1.96):
    p = k/n
    d, c = 1+z*z/n, p+z*z/2/n
    w = z*math.sqrt(p*(1-p)/n+z*z/4/n/n)
    return f"{100*p:.0f}% ({100*(c-w)/d:.0f}-{100*(c+w)/d:.0f})"


def main():
    data = json.loads(Path(__file__).with_name("rules_labels.json").read_text())

    def page(path):
        with urlopen(f"https://gitlab.com/{data['project']}/-/raw/{data['commit']}/{quote(path)}", timeout=30) as reply:
            text = reply.read().decode()
        return re.sub(r"\A---\n.*?\n---\n", lambda m: "\n"*m[0].count("\n"), text, flags=re.S)
    with ThreadPoolExecutor(6) as pool:
        texts = list(pool.map(page, data["pages"]))
    units = [{offset: (quote_, lead, header) for offset, quote_, lead, header in facts.units(t)} for t in texts]
    for sample in (1, 2):
        rows = [r for r in data["rows"] if r[0] == sample]
        truth, found, before = set(), set(), set()
        for i, (_, n, offset, length, mark, rule) in enumerate(rows):
            line = texts[n][offset:offset+length]
            if sha256(line.encode()).hexdigest()[:12] != mark:
                raise SystemExit("A pinned page does not match its label")
            if rule:
                truth.add(i)
            if offset in units[n] and facts.strength(*units[n][offset]):
                found.add(i)
            if MODAL.search(line):
                before.add(i)
        for name, got in (("rule finder", found), ("keyword baseline", before)):
            print(f"sample {sample} · {len(rows)} lines · {name}: precision {interval(len(got & truth), len(got))}, recall {interval(len(got & truth), len(truth))}")


if __name__ == "__main__":
    main()
