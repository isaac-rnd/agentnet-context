"""Install a versioned private CLI, then index the selected project."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv


def link(cli):
    """Make the agentnet command easy to run without editing any shell file. Return a folder still missing from PATH."""
    if sys.platform=="win32":
        return None if shutil.which("agentnet") else cli.parent
    common=Path.home()/".local"/"bin"
    listed=[Path(p) for p in os.environ.get("PATH","").split(os.pathsep) if p]
    folder=common if common in listed else Path.home()/".agentnet"/"bin"
    target=folder/"agentnet"
    runtime=Path.home()/".agentnet"/"runtime"
    if target.is_symlink() and Path(os.readlink(target)).is_relative_to(runtime):
        target.unlink()
    if not target.exists() and not target.is_symlink():
        folder.mkdir(parents=True,exist_ok=True)
        target.symlink_to(cli)
    elif folder==common:
        # Another program owns that name. Leave it alone.
        return cli.parent
    return None if folder in listed else folder


def install():
    if sys.version_info<(3,11):
        raise SystemExit("Use Python 3.11 or newer.")
    parser=argparse.ArgumentParser()
    parser.add_argument("repo",type=Path,nargs="?",default=Path.cwd(),help="Your project. A Git repository with at least one commit")
    parser.add_argument("--agents",action="store_true",help="Also connect every installed agent: Claude Code, Codex and GitHub Copilot CLI")
    parser.add_argument("--clients",action="store_true",help="Install what agents need, but do not connect any")
    parser.add_argument("--syntax",action="store_true",help="Also read Java and TypeScript in more detail")
    a=parser.parse_args()
    source=Path(__file__).resolve().parent
    root=a.repo.resolve()
    home=Path.home()/".agentnet"/"runtime"/"1.6.0"
    if home.resolve().is_relative_to(root):
        raise SystemExit("Use a project outside the private runtime.")
    sub="Scripts" if sys.platform=="win32" else "bin"
    python=home/sub/("python.exe" if sys.platform=="win32" else "python")
    cli=python.with_name("agentnet.exe" if sys.platform=="win32" else "agentnet")
    usable=python.exists() and subprocess.run([python,"-I","-m","pip","--version"],capture_output=True).returncode==0
    if not usable:
        try:
            # An earlier attempt may have stopped halfway, so start this private folder again.
            venv.create(home,with_pip=True,clear=True)
        except (subprocess.CalledProcessError,OSError):
            raise SystemExit("Python could not create a private environment. On Debian or Ubuntu, run this first, then try again:\n\n"
                             "  sudo apt install python3-venv") from None
    wheel=source/"dist"/"agentnet_context-1.6.0-py3-none-any.whl"
    package=str(wheel if wheel.is_file() else source)
    extras=(["mcp","events"] if a.clients or a.agents else [])+(["syntax"] if a.syntax else [])
    offline=wheel.is_file() and not extras
    if not offline:
        extras.append("files")
    flags=["--no-index","--no-deps"] if offline else []
    print("Installing AgentNet. This takes a few seconds.",flush=True)
    try:
        subprocess.run([python,"-I","-m","pip","install","--disable-pip-version-check","--quiet",*flags,
                        package+("["+ ",".join(extras)+"]" if extras else "")],check=True,cwd=home)
    except subprocess.CalledProcessError:
        raise SystemExit("AgentNet could not be installed. Check your internet connection and the message above, then try again.") from None
    done=subprocess.run([python,"-I","-m","agentnet","onboard",root],cwd=home,capture_output=True,text=True)
    if done.returncode:
        raise SystemExit("AgentNet is installed, but your project could not be read. "+done.stderr.strip().removeprefix("AgentNet: ")
                         +"\nYour project must be a Git repository with at least one commit.")
    result=json.loads(done.stdout)
    missing=link(cli)
    print(f"\nAgentNet is ready.\n\n  Project        {result['root']}\n  Project file   {result['manifest']}\n  Command        {cli}")
    status=0
    if a.agents:
        done=subprocess.run([python,"-I","-m","agentnet","-p",root,"agents","add"],cwd=home,capture_output=True,text=True)
        status=done.returncode
        try:
            for item in json.loads(done.stdout)["agents"]:
                print(f"  {item['agent']:<14} {item['status']}"+(f". {item['reason']}" if "reason" in item else ""))
        except ValueError:
            print("\nNo agent was connected. "+done.stderr.strip().removeprefix("AgentNet: "))
    if missing and sys.platform=="win32":
        print(f"\nTo use the agentnet command, add this folder to your PATH:\n\n  {missing}")
    elif missing:
        print(f'\nTo use the agentnet command, run this line. Add it to your shell profile to keep it:\n\n  export PATH="{missing}:$PATH"')
    print(f'\nNext:\n\n  cd "{result["root"]}"\n  agentnet start path/to/your-policy.docx\n\nIt adds the document and tells you the next step.')
    if a.agents and not status:
        print("Then restart your agent in this project and ask for a change in your own words.")
    sys.exit(status)


if __name__=="__main__":
    install()
