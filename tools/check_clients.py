"""Optional real-host smoke test against an isolated synthetic checkout. Uses client quota."""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentnet.behavior import read_json, review
from agentnet.setup_client import setup
from tools.demo_preflight import FAULTS, SHOP, TARGET, prepare, stage


def command(client,config):
    question=("Call AgentNet patch_preflight once with default arguments. Return just the overall "
              "status, first failing case ID and the single contrast field. No other tools or guesses.")
    if client=="claude":
        return ["claude","-p",question,"--strict-mcp-config","--mcp-config",str(config),
                "--tools","","--allowedTools","mcp__agentnet__patch_preflight","--max-turns","3",
                "--no-session-persistence"]
    return ["copilot","-p",question,"--silent","--no-ask-user","--disable-builtin-mcps",
            "--additional-mcp-config=@"+str(config),"--allow-tool=agentnet(patch_preflight)",
            "--deny-tool=shell,write,read"]


def check(client):
    if not shutil.which(client):
        return dict(client=client,status="not_installed")
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)/"demo"
        prepare(folder)
        draft=read_json(folder/"grid.json")
        challenge="C"+secrets.token_hex(8)
        draft["cases"][0]["id"]=challenge
        source=folder/"challenge.json"
        source.write_text(json.dumps(draft))
        path=folder/"trial.json"
        review(folder/"agentnet.json",source,path,TARGET)
        _,expected=stage(path,SHOP.replace(*FAULTS["region"]))
        if expected["reports"][0]["first"]["id"]!=challenge:
            raise ValueError("Unexpected fixture")
        settings=setup(path,client)
        if not settings["mcp_extra_detected"]:
            return dict(client=client,status="install_mcp_extra")
        configuration=settings["configuration"]
        if client=="copilot":
            configuration["mcpServers"]["agentnet"]["tools"]=["patch_preflight"]
        exported=folder/"mcp.json"
        exported.write_text(json.dumps(configuration))
        with TemporaryDirectory() as cwd:
            try:
                run=subprocess.run(command(client,exported),cwd=cwd,stdin=subprocess.DEVNULL,
                                   capture_output=True,timeout=150)
            except (OSError,subprocess.TimeoutExpired):
                return dict(client=client,status="launch_error")
        answer=run.stdout.decode("utf8",errors="replace").lower()
        success=run.returncode==0 and all(x in answer for x in (challenge.lower(),"region","fail"))
        return dict(client=client,status="verified" if success else "unverified",exit=run.returncode)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clients",nargs="+",choices=["claude","copilot"])
    args=parser.parse_args()
    results=[check(c) for c in dict.fromkeys(args.clients)]
    print(json.dumps(results))
    sys.exit(0 if all(r["status"]=="verified" for r in results) else 3)
