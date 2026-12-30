"""Blind patch review and reconciliation of separately supplied client charges."""
import argparse
from collections import defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess

ARMS = ("native", "agentnet")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def patch_bytes(checkout, revision):
    def run(*args):
        return subprocess.check_output(["git", "-c", "core.fsmonitor=false", "-C",
                                       str(checkout), *args], timeout=40)
    if (checkout.is_symlink() or not (checkout / ".git").is_dir()
            or run("rev-parse", "HEAD").decode().strip() != revision):
        raise ValueError("Use the original trial checkout and leave the patch uncommitted")
    if run("ls-files", "--others", "--exclude-standard", "-z"):
        raise ValueError("Review untracked files and stage intentional additions before blinding")
    raw = run("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
              "--src-prefix=a/", "--dst-prefix=b/", "HEAD", "--")
    if len(raw) > 2_000_000 or b"Binary files " in raw:
        raise ValueError("Use a small text-only patch")
    raw.decode("utf8")
    return raw


def blind(directory):
    directory = directory.resolve()
    trial = read(directory / "trial.json")
    revision = trial["revision"]
    if not re.fullmatch(r"[a-f0-9]{40,64}", revision):
        raise ValueError("Invalid revision")
    runs = trial["runs"]
    if not runs or len(runs) % 2:
        raise ValueError("A paired trial is required")
    expected = {(i, a) for i in range(1, len(runs)//2+1) for a in ARMS}
    review, assignments, patches = [], [], {}
    for row in runs:
        pair, arm = row["pair"], row["arm"]
        if type(pair) is not int or (pair, arm) not in expected or row["checkout"] != f"{pair:02d}-{arm}":
            raise ValueError("Invalid pair or checkout")
        expected.remove((pair, arm))
        raw = patch_bytes(directory / row["checkout"], revision)
        label = secrets.token_hex(10)
        patches[label] = raw
        review.append(dict(label=label, patch_sha256=fingerprint(raw), accepted=None))
        assignments.append(dict(label=label, checkout=row["checkout"], pair=pair, arm=arm,
                                patch_sha256=fingerprint(raw), empty=not raw))
    out = directory / "audit"
    out.mkdir(mode=0o700)
    bundle = out / "review"
    bundle.mkdir(mode=0o700)
    # Write patches in randomized label order so directory order cannot reveal the arms.
    for label in sorted(patches):
        (bundle / (label+".patch")).write_bytes(patches[label])
    common = dict(task=trial["task"], revision=revision)
    write(bundle / "grades.json", dict(**common, reviewer="", grades=sorted(review, key=lambda r:r["label"])))
    write(out / "assignment.json", dict(**common, model=trial["model"], client=trial["client"],
                                        runs=assignments))
    write(out / "charges.json", dict(currency="USD", operator="", entries=[
        dict(checkout=r["checkout"], charges=[dict(receipt="", usd="")]) for r in runs]))
    return out


def reconcile(assignment, grades, ledger):
    for k in ("task", "revision"):
        if assignment[k] != grades[k]:
            raise ValueError("Task or revision mismatch")
    operator = ledger["operator"].strip().casefold()
    reviewer = grades["reviewer"].strip().casefold()
    if not operator or not reviewer or operator == reviewer or ledger["currency"] != "USD":
        raise ValueError("Require separate operator and reviewer labels and USD amounts")
    indexed = {row["label"]:row for row in grades["grades"]}
    costs = {row["checkout"]:row["charges"] for row in ledger["entries"]}
    runs = assignment["runs"]
    if (not runs or len(runs) % 2 or len(indexed) != len(grades["grades"])
            or len(costs) != len(ledger["entries"]) or len(runs) != len(indexed)
            or len(runs) != len(costs)):
        raise ValueError("Missing or duplicate rows")
    receipts = set()
    pairs = defaultdict(dict)
    for r in runs:
        i, arm = r["pair"], r["arm"]
        if (type(i) is not int or not 1 <= i <= len(runs)//2 or arm not in ARMS
                or arm in pairs[i] or r["checkout"] != f"{i:02d}-{arm}"):
            raise ValueError("Mismatched trial assignment")
        grade = indexed.pop(r["label"], None)
        if (not grade or grade["patch_sha256"] != r["patch_sha256"]
                or type(grade["accepted"]) is not bool or grade["accepted"] and r["empty"]):
            raise ValueError("Missing grade, mismatched patch or accepted empty patch")
        charges = costs.pop(r["checkout"], None)
        if not charges:
            raise ValueError("Every trial needs billing evidence, including rejected attempts")
        total = Decimal(0)
        for item in charges:
            receipt = item["receipt"].strip()
            if (not receipt or receipt in receipts or not isinstance(item["usd"], str)
                    or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,10})?", item["usd"])):
                raise ValueError("Supply unique receipt IDs and nonnegative decimal USD strings")
            receipts.add(receipt)
            total += Decimal(item["usd"])
        pairs[i][arm] = (total, grade["accepted"])
    report = {k:assignment[k] for k in ("client", "model", "revision")}
    report.update(pairs=len(pairs), receipts=len(receipts), savings_percent=None,
                  evidence="Separate operator ledger and reviewer grades. Identity and billing origin unverified.")
    rates = {}
    for arm in ARMS:
        total = sum(row[arm][0] for row in pairs.values())
        accepted = sum(row[arm][1] for row in pairs.values())
        rates[arm] = total / accepted if accepted else None
        report[arm] = dict(total_usd=str(total), accepted=accepted,
                           usd_per_accepted=str(round(rates[arm], 8)) if accepted else None)
    report["both_accepted"] = sum(all(v[1] for v in row.values()) for row in pairs.values())
    if rates["native"] and rates["agentnet"] is not None:
        report["savings_percent"] = float(round(100*(1-rates["agentnet"]/rates["native"]), 2))
    return report


def report(directory):
    files = [directory / name for name in ("assignment.json", "review/grades.json", "charges.json")]
    assignment, grades, ledger = (read(p) for p in files)
    for row in assignment["runs"]:
        if not re.fullmatch("[0-9a-f]{20}", row["label"]):
            raise ValueError("Invalid review label")
        raw = (directory / "review" / (row["label"]+".patch")).read_bytes()
        if fingerprint(raw) != row["patch_sha256"] or row["empty"] != (not raw):
            raise ValueError("Patch changed after assignment")
    result = reconcile(assignment, grades, ledger)
    result["input_sha256"] = {p.name:fingerprint(p.read_bytes()) for p in files}
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("command", choices=["blind", "report"])
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    try:
        if args.command == "blind":
            print(blind(args.directory))
        else:
            print(json.dumps(report(args.directory), indent=2))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError) as exc:
        cli.error(str(exc))
