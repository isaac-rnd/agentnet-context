"""Prepare matched local trials and summarize measured client usage without API keys."""
import argparse
import json
import math
from pathlib import Path
import subprocess
from statistics import median

ARMS = ("native", "agentnet")
METRICS = ("tool_calls", "seconds", "input_tokens", "output_tokens", "cost_usd")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def prepare(repo, out, task, client, model, repeats):
    repo, out = repo.resolve(), out.resolve()
    if (out.is_relative_to(repo) or not 1 <= repeats <= 20 or not task.strip()
            or not model.strip() or not (repo / ".git").exists()):
        raise ValueError("Use a Git root, external destination, model, task and 1..20 pairs")
    revision = git(repo, "rev-parse", "HEAD^{commit}")
    out.mkdir(mode=0o700, parents=True)
    rows = []
    for pair in range(1, repeats + 1):
        for arm in (ARMS if pair % 2 else reversed(ARMS)):
            name = f"{pair:02d}-{arm}"
            target = out / name
            git(repo, "clone", "--quiet", "--no-local", "--no-checkout", "--", str(repo), str(target))
            git(target, "checkout", "--quiet", "--detach", revision)
            git(target, "remote", "remove", "origin")
            if git(target, "rev-parse", "HEAD") != revision or git(target, "status", "--porcelain"):
                raise ValueError("A checkout did not match the requested revision")
            rows.append(dict(pair=pair, arm=arm, checkout=name, accepted=None,
                             **dict.fromkeys(METRICS)))
    study = dict(client=client, model=model, revision=revision, task=task, runs=rows)
    with (out / "trial.json").open("x", encoding="utf8") as stream:
        json.dump(study, stream, indent=2)
    # Keep ticket content, paths and raw telemetry out of the usage importer.
    projection = dict(client=client, model=model, setup_usd=dict.fromkeys(ARMS),
                      runs=[dict(pair=str(r["pair"]), arm=r["arm"], accepted=None,
                                 used=False if r["arm"]=="native" else None, tool_calls=None,
                                 retries=None, review_seconds=None, charges=None, events=[])
                            for r in rows])
    with (out / "ledger.json").open("x", encoding="utf8") as stream:
        json.dump(projection,stream,indent=2)
    return study


def summarize(study):
    runs = study["runs"]
    if not runs or len(runs) % 2:
        raise ValueError("Complete each pair")
    expected = {(i, arm) for i in range(1, len(runs)//2 + 1) for arm in ARMS}
    for row in runs:
        key = (row["pair"], row["arm"])
        if key not in expected or type(row["accepted"]) is not bool:
            raise ValueError("Invalid or unfinished trial")
        expected.remove(key)
        for field in METRICS:
            value = row[field]
            if value is None and field in ("input_tokens", "output_tokens", "cost_usd"):
                continue
            if (type(value) not in (float, int) or not math.isfinite(value) or value < 0
                    or field not in ("cost_usd", "seconds") and type(value) is not int):
                raise ValueError("Invalid measurement for " + field)
    report = {k: study[k] for k in ("client", "model", "revision")}
    for arm in ARMS:
        subset = [r for r in runs if r["arm"] == arm]
        accepted = sum(r["accepted"] for r in subset)
        stats = dict(attempts=len(subset), accepted=accepted)
        for field in METRICS:
            values = [r[field] for r in subset]
            stats["median_" + field] = None if None in values else median(values)
        costs = [r["cost_usd"] for r in subset]
        stats["usd_per_accepted"] = sum(costs)/accepted if accepted and None not in costs else None
        report[arm] = stats
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("prepare")
    plan.add_argument("repo", type=Path)
    plan.add_argument("output", type=Path)
    plan.add_argument("--task", required=True)
    plan.add_argument("--client", choices=["claude-code", "codex", "copilot"], required=True)
    plan.add_argument("--model", required=True)
    plan.add_argument("--pairs", type=int, default=1)
    commands.add_parser("report").add_argument("measurements", type=Path)
    a = parser.parse_args()
    try:
        if a.command == "prepare":
            prepare(a.repo, a.output, a.task, a.client, a.model, a.pairs)
            print(a.output / "trial.json")
        else:
            print(json.dumps(summarize(json.loads(a.measurements.read_text("utf8"))), indent=2))
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
