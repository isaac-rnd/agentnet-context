"""Compare AgentNet's interpreters to real runtimes on fixed, bundled predicates only."""
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.features import canonical
from agentnet.typed import typed

CASES=[dict(days=d,north=n,member=m,finalSale=f,pilot=p) for d,n,m,f,p in
       product([-1,0,14,15,29,30,31],[False,True],[False,True],[False,True],[False,True])]


def predicate(java, condition="north && member && pilot", window="(eligible ? 30 : 14)"):
    result="return !finalSale && days >= 0 && days <= "+window+";"
    if java:
        return ("public final class Returns { public static boolean allowed(int days, boolean north, "
                "boolean member, boolean finalSale, boolean pilot) { final boolean eligible = "
                +condition+"; "+result+" } }")
    return ("export function allowed(days: number, north: boolean, member: boolean, finalSale: boolean, "
            "pilot: boolean): boolean { const eligible = "+condition+"; "+result+" }")


def verify(directory,java):
    variants=[predicate(java,window="14"),predicate(java,condition="member && pilot"),predicate(java)]
    expected=[]
    runtime=[]
    for i,source in enumerate(variants):
        path="Returns.java" if java else "returns.ts"
        _,decide=typed(source.encode(),"allowed",path)
        results=[decide(args) for args in CASES]
        assert results==[not a["finalSale"] and 0<=a["days"]<=(30 if i and a["member"] and a["pilot"]
                         and (i==1 or a["north"]) else 14) for a in CASES]
        expected.extend("true" if x else "false" for x in results)
        name=f"Fixture{i}"
        runtime.append(source.replace("public final class Returns","final class "+name)
                       if java else source.replace("allowed",name))
    if java:
        runtime.insert(0,"class Runner { public static void main(String[] args) {")
        runtime.insert(1,"\n".join("System.out.println(Fixture%d.allowed(%s));"%(i,
                       ",".join(map(canonical,a.values()))) for i in range(3) for a in CASES)+"\n} }")
        cmd=["java","Runner.java"]
    else:
        runtime.extend("console.log(Fixture%d(%s));"%(i,",".join(map(canonical,a.values())))
                       for i in range(3) for a in CASES)
        cmd=["node","--experimental-strip-types","runner.mts"]
    (directory/cmd[-1]).write_text("\n".join(runtime))
    actual=subprocess.check_output(cmd,cwd=directory,text=True,timeout=45).splitlines()
    assert actual==expected
    print(cmd[0],len(expected),"matches")


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        for java in (True,False):
            verify(Path(tmp),java)
