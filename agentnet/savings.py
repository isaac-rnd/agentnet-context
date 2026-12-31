"""Paired developer dashboard. Missing billing stays missing."""
from importlib.resources import files
from pathlib import Path

from .behavior import read_json
from .dashboard import private_write
from .features import canonical
from .ledger import ARMS, amount, counter, fields, identifier, usd

METRICS=("input_tokens","cached_input","output_tokens","calls","seconds")


def summarize(study):
    fields(study,["client","model","runs"],["synthetic","version","setup_usd"])
    if (study["client"] not in ("codex","copilot","claude-code")
            or type(study.get("synthetic",False)) is not bool or not isinstance(study["runs"],list)
            or not 2<=len(study["runs"])<=200):
        raise ValueError("Supply one client and 1..100 matched pairs")
    setup=study.get("setup_usd",dict.fromkeys(ARMS))
    fields(setup,ARMS)
    pairs={}
    for row in study["runs"]:
        fields(row,["project","arm","accepted","billed_usd",*METRICS])
        pair=pairs.setdefault(identifier(row["project"]),{})
        arm=row["arm"]
        if arm not in ARMS or arm in pair or type(row["accepted"]) is not bool:
            raise ValueError("Duplicate or invalid trial arm")
        for key in METRICS:
            v=row[key]
            if key=="seconds":
                if type(v) not in (int,float) or not 0<=v<10**8:
                    raise ValueError("Invalid elapsed time")
            elif v is not None or key!="cached_input":
                counter(v)
        if row["billed_usd"] is not None:
            usd(row["billed_usd"])
        pair[arm]=row
    if any(set(pair)!=set(ARMS) for pair in pairs.values()):
        raise ValueError("An arm is missing")
    def rollup(rows,arm,aggregate):
        items=[p[arm] for p in rows]
        n=sum(r["accepted"] for r in items)
        stats={k:round(sum(r[k] for r in items),3) if all(r[k] is not None for r in items) else None
               for k in METRICS}
        paid=None
        if setup[arm] is not None and all(r["billed_usd"] is not None for r in items):
            overhead=usd(setup[arm])
            if aggregate or not overhead:
                paid=overhead+sum(usd(r["billed_usd"]) for r in items)
        return dict(stats,accepted=n,attempts=len(items),billed_usd=amount(paid),
                    usd_per_accepted=amount(round(paid/n,8)) if paid is not None and n else None)
    def both(rows,aggregate=False):
        return {a:rollup(rows,a,aggregate) for a in ARMS}
    return dict(client=study["client"],model=identifier(study["model"]),
                version=identifier(study.get("version","unspecified")),synthetic=study.get("synthetic",False),
                totals=both(pairs.values(),True),projects={k:both([p]) for k,p in pairs.items()})


def render(reports):
    data=canonical(reports).replace("<",r"\u003c").replace("&",r"\u0026")
    return files("agentnet").joinpath("savings.html").read_text(encoding="utf8").replace("@DATA@",data)


def export(sources,html):
    if not 1<=len(sources)<=12 or Path(html).suffix!=".html":
        raise ValueError("Choose 1..12 studies and a new private HTML file")
    reports=[summarize(read_json(p)) for p in sources]
    private_write(html,render(reports))
    return [dict(client=r["client"],version=r["version"],totals=r["totals"]) for r in reports]
