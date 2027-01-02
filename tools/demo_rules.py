"""Create a small example project with one shared rule and a change that leaves it. The name and the text are made up.

python tools/demo_rules.py /tmp/example-shop
"""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentnet.rulebook import FOLDER, render


def main(target):
    root = Path(target)
    root.mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@example.org", "-c", "commit.gpgsign=false", *a], cwd=root, check=True, stdout=subprocess.DEVNULL)
    code = "REFUND_DAYS = {}\n\n\ndef can_refund(age_days):\n    return age_days <= REFUND_DAYS\n"
    quote = "Customers must request a refund within 14 days."
    rule = dict(field="refund_window", owner="Finance", approved_by="Maya Okafor", approved_at="2027-01-02", until="2099-01-01", targets=["repo/shop/returns.py#can_refund"],
                checks=[dict(at="repo/shop/returns.py#REFUND_DAYS", operator="<=", value=14, unit="day", code_unit="day", quote=quote)], **{"from": "2027-01-02"})
    (root/"shop").mkdir()
    (root/FOLDER).mkdir(parents=True)
    (root/FOLDER/"refund_window.md").write_text(render(rule, f"## Refund window\n\n{quote}", {"id": "policy"}), encoding="utf8")
    (root/"shop"/"returns.py").write_text(code.format(14))
    git("init", "-q")
    git("add", "-A", "-f")
    git("commit", "-qm", "Share the refund rule")
    (root/"shop"/"returns.py").write_text(code.format(30))
    git("commit", "-qam", "Be more generous")
    print(root)


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("Give the path of a new folder")
    main(sys.argv[1])
