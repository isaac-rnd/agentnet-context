"""Local operator controls. Never edit provider ACLs or emit account identifiers."""
from contextlib import closing
from importlib.resources import files
from pathlib import Path
import time

from .dashboard import private_write
from .features import canonical
from .store import config,connect,put,state,sync,require_fresh


def manage(path,suspend=False,resume=False,minutes=None,html=None):
    if minutes is not None and not 1<=minutes<=1440:
        raise ValueError("Select 1..1440 minutes")
    if sum([suspend,resume,minutes is not None])>1:
        raise ValueError("Choose one access operation")
    path=Path(path)
    if not path.is_file():
        raise ValueError("Select an existing manifest")
    if suspend or resume or minutes is not None:
        # Invalidate an in-flight writer together with both cache levels.
        with closing(connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            put(db,"writer",time.time_ns())
            put(db,"ready",False)
            put(db,"local_until",0 if suspend else time.time()+minutes*60 if minutes else None)
            db.execute("DELETE FROM cache")
            db.execute("DELETE FROM receipts")
            db.execute("DELETE FROM handoff")
            db.commit()
        if not suspend:
            sync(path)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        st=state(db)
        deadline=st.get("local_until")
        locked=deadline is not None and time.time()>=deadline
        status="suspended" if locked else "unavailable"
        try:
            cfg=config(path)
        except (ValueError,OSError,KeyError):
            cfg=None
        if cfg and not locked:
            try:
                require_fresh(db,cfg)
                status="ready"
            except (ValueError,OSError):
                pass
        rows=[]
        for record in (cfg or {}).get("sources",[]):
            remote="provider" in record
            reader=("delegated" if remote and "permission_seconds" in cfg else
                    "operator" if remote else "local")
            rows.append(dict(id=record["id"],provider=record.get("provider","file"),
                             kind=record["kind"],reader=reader))
        rows.extend(dict(id=c["id"],provider=c["provider"],kind="collection",reader="operator")
                    for c in (cfg or {}).get("collections",[]))
        expires=st.get("expires")
        report=dict(status=status,local_until=deadline,records=rows,
                    checked=st.get("synced") if status=="ready" else None,
                    valid_until=expires if status=="ready" and expires and expires<1e19 else None,
                    grant=("unavailable" if not cfg else "required" if "access_file" in cfg else "none"))
    if html:
        html=Path(html)
        if not cfg or html.suffix!=".html" or any(html.resolve().is_relative_to(r) for r in
            [Path(cfg["_root"]),*((path.parent/d).resolve() for d in cfg.get("repositories",{}).values())]):
            raise ValueError("Export to a new private HTML file outside all indexed roots")
        page=files("agentnet").joinpath("access.html").read_text("utf8")
        private_write(html,page.replace("@ACCESS@",canonical(report).replace("<",r"\u003c").replace("&",r"\u0026")))
    return report
