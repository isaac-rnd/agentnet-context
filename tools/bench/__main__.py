"""python -m tools.bench check | run | report. Only `run --client claude --confirm-spend` costs money."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

from . import drivers, stats, world
from .tasks import TASKS

MARGIN, OVERHEAD = .10, 1.10


def lock(options):
    """Everything that decides the result, fixed before the first run."""
    here = Path(__file__).parent
    parts = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(here.glob("*.py"))}
    for p in sorted((world.PACKAGE/"agentnet").glob("*.py")):
        parts["agentnet/"+p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    plan = {k: options[k] for k in ("client", "model", "arms", "repeats", "tasks", "seed", "cap")}
    return hashlib.sha256(json.dumps([plan, parts], sort_keys=True).encode()).hexdigest(), plan


def check(names=None):
    """Every hidden test must fail before the change and on a careless change, and pass on the right one."""
    faults = []
    with tempfile.TemporaryDirectory() as hold:
        for t in TASKS:
            if names and t["name"] not in names:
                continue
            for label, changes, expected in (("unchanged", [], False), ("careless", t["bad"], False), ("right", t["good"], True)):
                work = world.build(tempfile.mkdtemp(dir=hold), "blind")
                world.edit(work, changes)
                found = world.grade(Path(hold)/"grade"/"copy", t, world.patch_of(work))
                if found["accepted"] != expected or not found["existing"] or not found["scope"]:
                    faults.append(f"{t['name']}: {label} gave {found}")
    return faults


def run(out, options):
    out = Path(out)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    sealed, plan = lock(options)
    plan_file = out/"plan.json"
    if plan_file.exists() and json.loads(plan_file.read_text())["lock"] != sealed:
        raise SystemExit("This folder holds another plan. Use a new folder, so that no result can be chosen afterwards.")
    if not plan_file.exists():
        plan_file.write_text(json.dumps(dict(lock=sealed, plan=plan, started=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), indent=1))
    print("Plan", sealed[:16], "Publish this line before you look at any result.")
    record = out/"runs.jsonl"
    done = {(r["task"], r["arm"], r["repeat"]) for r in map(json.loads, record.read_text().splitlines())} if record.exists() else set()
    spent = sum(r["usd"] or 0 for r in map(json.loads, record.read_text().splitlines())) if record.exists() else 0
    order, r = [], random.Random(options["seed"])
    for repeat in range(1, options["repeats"]+1):
        for t in r.sample([t for t in TASKS if t["name"] in options["tasks"]], len(options["tasks"])):
            order += [(t, arm, repeat) for arm in r.sample(options["arms"], len(options["arms"]))]
    for n, (t, arm, repeat) in enumerate(order, 1):
        if (t["name"], arm, repeat) in done:
            continue
        if options["client"] != "fake" and spent+options["cap"] > options["budget"]:
            print(f"Stopped at ${spent:.2f} before the budget of ${options['budget']:.2f}. The study is incomplete and supports no claim.")
            return 3
        folder = Path(tempfile.mkdtemp(prefix="run-", dir=options["scratch"]))
        try:
            work = world.build(folder, arm)
            used = drivers.DRIVERS[options["client"]](folder, work, t, arm, options)
            found = world.grade(Path(options["scratch"])/"grade"/"copy", t, world.patch_of(work))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        spent += used["usd"] or 0
        row = dict(schema=1, lock=sealed, task=t["name"], family=t["family"], arm=arm, repeat=repeat, order=n, client=options["client"], model=options["model"], **used, **found)
        with record.open("a") as f:
            f.write(json.dumps(row)+"\n")
        print(f"{n}/{len(order)} {t['name']} {arm} {'accepted' if found['accepted'] else 'rejected'} {used['stop']}" + (f" ${spent:.2f} so far" if options["client"] != "fake" else ""), flush=True)
    return 0


def report(out, control="docs", draws=10000):
    out = Path(out)
    plan = json.loads((out/"plan.json").read_text())
    rows = [json.loads(x) for x in (out/"runs.jsonl").read_text().splitlines()]
    arms, tasks = plan["plan"]["arms"], plan["plan"]["tasks"]
    expected = len(arms)*len(tasks)*plan["plan"]["repeats"]
    whole = len(rows) == expected and all(r["lock"] == plan["lock"] for r in rows)
    priced = all(r["usd"] is not None for r in rows)
    synthetic = any(r["synthetic"] for r in rows)
    table = {t: {a: [(r["usd"] or 0, int(r["accepted"])) for r in rows if r["task"] == t and r["arm"] == a] for a in arms} for t in tasks}
    family = {r["task"]: r["family"] for r in rows}
    groups = [[table[t] for t in tasks if family.get(t) == f] for f in sorted(set(family.values()))]
    result = dict(lock=plan["lock"], plan=plan["plan"], complete=whole, synthetic=synthetic, arms={
        a: dict(runs=len(x := [r for r in rows if r["arm"] == a]), accepted=sum(r["accepted"] for r in x), usd=round(sum(r["usd"] or 0 for r in x), 4),
                usd_per_accepted=round(v, 4) if (v := stats.rate([(r["usd"] or 0, int(r["accepted"])) for r in x])) < math.inf else None,
                never_asked_agentnet=sum(not r["calls"] for r in x) if a == "agentnet" else None) for a in arms}, compared={})
    if whole:
        for other in (a for a in arms if a != "agentnet"):
            low, high = stats.interval(groups, lambda g: stats.ratio(g, "agentnet", other), draws)
            down, up = stats.interval(groups, lambda g: stats.gain(g, "agentnet", other), draws)
            flat = [table[t] for t in tasks if family.get(t) == "neutral"]
            attempts = lambda k: sum(c for t in flat for c, _ in t[k])
            result["compared"][other] = dict(cost_ratio=round(stats.ratio(list(table.values()), "agentnet", other), 3), cost_interval=[round(low, 3), round(high, 3)],
                                             accepted_gain=round(stats.gain(list(table.values()), "agentnet", other), 3), accepted_interval=[round(down, 3), round(up, 3)],
                                             neutral_overhead=round(attempts("agentnet")/attempts(other), 3) if flat and attempts(other) else None)
    main = result["compared"].get(control)
    reasons = [text for bad, text in ((synthetic, "these are test runs without a model"), (not whole, "the planned runs are not complete"), (not priced, "some runs have no cost"),
               (len(tasks) < 40, f"{len(tasks)} tasks are too few for a public claim"), (main is None, "the comparison with the documents is missing"),
               (main and main["cost_interval"][1] >= 1, "the cost interval reaches 1"), (main and (main["accepted_gain"] < 0 or main["accepted_interval"][0] < -MARGIN), "acceptance may be lower"),
               (main and (main["neutral_overhead"] or 9) > OVERHEAD, "it costs too much on requests that need no document")) if bad]
    result["lower_cost"] = dict(allowed=not reasons, because=reasons or ["every condition is met"])
    (out/"report.json").write_text(json.dumps(result, indent=1))
    lines = ["# Benchmark report", "", "**Test runs without a model. These numbers mean nothing.**" if synthetic else f"Client {plan['plan']['client']}, model {plan['plan']['model']}.", "",
             "| Arm | Runs | Accepted | Cost | Cost per accepted change |", "|---|---|---|---|---|", *(f"| {a} | {v['runs']} | {v['accepted']} | ${v['usd']:.2f} | {'$%.3f' % v['usd_per_accepted'] if v['usd_per_accepted'] else 'none accepted'} |" for a, v in result["arms"].items()), "",
             *(f"Against `{k}`: cost ratio {v['cost_ratio']} (95% interval {v['cost_interval'][0]} to {v['cost_interval'][1]}), acceptance {v['accepted_gain']:+.0%}, overhead on neutral requests {v['neutral_overhead']}." for k, v in result["compared"].items()), "",
             "**May we say “lower cost”?** " + ("Yes, for this client, this model and these tasks." if not reasons else "No: " + "; ".join(reasons) + "."), "", "| Task | " + " | ".join(arms) + " |", "|---|" + "---|"*len(arms),
             *(f"| {t} | " + " | ".join(f"{sum(a for _, a in table[t][k])}/{len(table[t][k])}" for k in arms) + " |" for t in tasks), "", f"Plan {plan['lock']}"]
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tools.bench", description=__doc__)
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("check", help="Prove that every hidden test can fail and pass")
    go = commands.add_parser("run")
    go.add_argument("out", type=Path)
    go.add_argument("--client", choices=sorted(drivers.DRIVERS), default="fake")
    go.add_argument("--model", default="")
    go.add_argument("--arms", nargs="+", choices=list(world.ARMS), default=list(world.ARMS))
    go.add_argument("--tasks", nargs="+", choices=[t["name"] for t in TASKS], default=[t["name"] for t in TASKS])
    go.add_argument("--repeats", type=int, default=1)
    go.add_argument("--seed", type=int, default=20270102)
    go.add_argument("--cap", type=float, default=1., help="Dollars one run may spend")
    go.add_argument("--budget-usd", type=float, default=0., help="Dollars the whole study may spend")
    go.add_argument("--confirm-spend", action="store_true", help="Needed for every client that costs money")
    go.add_argument("--key-env", default="ANTHROPIC_API_KEY", help="Name of the variable that holds the key")
    go.add_argument("--wrap", default="", help="Container command placed before the client. {folder} {work} {home} are filled in")
    go.add_argument("--no-container", action="store_true", help="Run the agent's shell directly on this computer")
    say = commands.add_parser("report")
    say.add_argument("out", type=Path)
    a = parser.parse_args(argv)
    if a.op == "check":
        faults = check()
        print("\n".join(faults) or f"All {len(TASKS)} tasks are sound.")
        return bool(faults)
    if a.op == "report":
        print((report(a.out), (a.out/"report.md").read_text(encoding="utf8"))[1])
        return 0
    key = os.environ.get(a.key_env, "")
    if a.client != "fake":
        if not a.confirm_spend or a.budget_usd <= 0 or not a.model:
            parser.error("This costs money. Give --model, --budget-usd and --confirm-spend")
        if not key:
            parser.error(f"Set {a.key_env}")
        if not a.wrap and not a.no_container:
            parser.error("The agent gets a shell, so it could read the hidden tests and your files. Give --wrap with a container, or --no-container to accept that")
    with tempfile.TemporaryDirectory(prefix="agentnet-bench-") as scratch:
        return run(a.out, dict(client=a.client, model=a.model, arms=a.arms, tasks=a.tasks, repeats=a.repeats, seed=a.seed, cap=a.cap, budget=a.budget_usd, key=key or "no key", wrap=a.wrap, scratch=scratch))


if __name__ == "__main__":
    sys.exit(main())
