"""Install a versioned private CLI, then index the selected project."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import venv


def install():
    if sys.version_info<(3,11):
        raise SystemExit("Use Python 3.11 or newer.")
    parser=argparse.ArgumentParser()
    parser.add_argument("repo",type=Path,nargs="?",default=Path.cwd())
    parser.add_argument("--agents",action="store_true",help="Also connect every installed agent: Claude Code, Codex and GitHub Copilot CLI")
    parser.add_argument("--clients",action="store_true",help="Also install MCP and filesystem event dependencies online")
    parser.add_argument("--syntax",action="store_true",help="Install Tree-sitter support including Java and TypeScript decisions")
    a=parser.parse_args()
    source=Path(__file__).resolve().parent
    root=a.repo.resolve()
    home=Path.home()/".agentnet"/"runtime"/"1.4.0"
    if home.resolve().is_relative_to(root):
        raise SystemExit("Use a project outside the private runtime.")
    sub="Scripts" if sys.platform=="win32" else "bin"
    python=home/sub/("python.exe" if sys.platform=="win32" else "python")
    cli=python.with_name("agentnet.exe" if sys.platform=="win32" else "agentnet")
    if not python.exists():
        venv.create(home,with_pip=True)
    wheel=source/"dist"/"agentnet_context-1.4.0-py3-none-any.whl"
    package=str(wheel if wheel.is_file() else source)
    extras=(["mcp","events"] if a.clients or a.agents else [])+(["syntax"] if a.syntax else [])
    flags=["--no-index","--no-deps"] if wheel.is_file() and not extras else []
    subprocess.run([python,"-I","-m","pip","install","--disable-pip-version-check",*flags,
                    package+("["+ ",".join(extras)+"]" if extras else "")],check=True,cwd=home)
    result=json.loads(subprocess.check_output([python,"-I","-m","agentnet","onboard",root],cwd=home))
    print(json.dumps(dict(result,cli=str(cli)),indent=2))
    if a.agents:
        sys.exit(subprocess.run([python,"-I","-m","agentnet","-p",root,"agents","add"],cwd=home).returncode)


if __name__=="__main__":
    install()
