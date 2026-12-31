"""Strict Tree-sitter subset for pure Java and TypeScript integer predicates."""
import operator
from pathlib import Path
import re

from .expressions import UNSUPPORTED
from .scan import SENSITIVE_PATTERN
from .syntax import field, languages, text, walk

COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
EQUALITY = {"==": operator.eq, "!=": operator.ne, "===": operator.eq, "!==": operator.ne}


def require(condition):
    if not condition:
        raise ValueError(UNSUPPORTED)


def ident(name):
    require(re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*",name) and name not in
            "true false null return static public void class int boolean this new function export const".split())
    return name


def number(value):
    return type(value) is int and -(2**31) <= value < 2**31


def compile_expr(n, names, java):
    kind = n.type
    children = n.children
    if kind == "identifier":
        key = text(n)
        require(key in names)
        return names[key], operator.itemgetter(key)
    if kind in ("true","false"):
        return bool, lambda env: kind == "true"
    if kind in ("decimal_integer_literal","number") and re.fullmatch(r"0|[1-9][0-9]{0,9}",text(n)):
        value = int(text(n))
        require(number(value))
        return int, lambda env: value
    if kind == "parenthesized_expression" and len(children)==3:
        return compile_expr(children[1],names,java)
    if kind == "unary_expression" and len(children)==2:
        t, f = compile_expr(children[1],names,java)
        if text(children[0])=="!" and t is bool:
            return bool, lambda env: not f(env)
        if text(children[0])=="-" and children[1].type in ("number","decimal_integer_literal") and t is int:
            return int, lambda env: -f(env)
    if kind == "binary_expression" and len(children)==3:
        t, left = compile_expr(children[0],names,java)
        u, right = compile_expr(children[2],names,java)
        require(t is u)
        op = text(children[1])
        if op in COMPARE and t is int:
            return bool, lambda env: COMPARE[op](left(env),right(env))
        if op in (("==","!=") if java else ("===","!==")):
            return bool, lambda env: EQUALITY[op](left(env),right(env))
        if op=="&&" and t is bool:
            return bool, lambda env: left(env) and right(env)
        if op=="||" and t is bool:
            return bool, lambda env: left(env) or right(env)
    if kind=="ternary_expression" and len(children)==5:
        t, test = compile_expr(children[0],names,java)
        u, yes = compile_expr(children[2],names,java)
        v, no = compile_expr(children[4],names,java)
        require(t is bool and u is v)
        return u, lambda env: yes(env) if test(env) else no(env)
    raise ValueError(UNSUPPORTED)


def typed(raw, name, path):
    try:
        from tree_sitter import Parser
        lang = languages()[Path(path).suffix]
    except ImportError:
        raise ValueError("Install agentnet-context[syntax] for Java or TypeScript preflight") from None
    java = path.endswith(".java")
    require(len(raw)<=8192 and raw.isascii() and b"\\" not in raw and not SENSITIVE_PATTERN.search(raw.decode()))
    root=Parser(lang).parse(raw).root_node
    require(not root.has_error and sum(1 for _ in walk(root))<=256 and len(root.named_children)==1)
    outer=root.named_children[0]
    clean=lambda n: " ".join(text(n).split())
    if java:
        require(outer.type=="class_declaration" and len(outer.children)==4
                and clean(outer.children[0])=="public final" and text(field(outer,"name"))==Path(path).stem)
        block=field(outer,"body")
        require(len(block.named_children)==1)
        fn=block.named_children[0]
        require(fn.type=="method_declaration" and len(fn.children)==5 and clean(fn.children[0])=="public static"
                and text(field(fn,"type"))=="boolean")
    else:
        require(outer.type=="export_statement" and len(outer.children)==2 and text(outer.children[0])=="export")
        fn=outer.children[1]
        require(fn.type=="function_declaration" and len(fn.children)==5
                and clean(field(fn,"return_type")).replace(" ","")==":boolean")
    require(ident(text(field(fn,"name")))==name and field(fn,"parameters") is not None)
    params={}
    for item in field(fn,"parameters").named_children:
        require(item.type==("formal_parameter" if java else "required_parameter") and len(item.children)==2)
        key=ident(text(item.children[1 if java else 0]))
        label=clean(field(item,"type")).replace(" ","")
        require(key not in params and label in (("boolean","int") if java else (":boolean",":number")))
        params[key]=bool if label.endswith("boolean") else int
    names=dict(params)
    steps=[]
    body=field(fn,"body")
    require(body and body.named_children and body.named_children[-1].type=="return_statement")
    for stmt in body.named_children[:-1]:
        if java:
            require(stmt.type=="local_variable_declaration" and len(stmt.children)==4
                    and clean(stmt.children[0])=="final" and clean(stmt.children[1]) in ("boolean","int"))
        else:
            require(stmt.type=="lexical_declaration" and len(stmt.children)==3 and text(stmt.children[0])=="const")
        decl=stmt.children[-2]
        require(decl.type=="variable_declarator" and len(decl.children)==3)
        key=ident(text(field(decl,"name")))
        t, value=compile_expr(decl.children[2],names,java)
        require(key not in names and (not java or text(stmt.children[1])==("int" if t is int else "boolean")))
        steps.append((key,value))
        names[key]=t
    ret=body.named_children[-1]
    require(len(ret.named_children)==1 and len(ret.children)==3)
    kind, output=compile_expr(ret.named_children[0],names,java)
    require(kind is bool)
    def run(args):
        require(args.keys()==params.keys() and all(type(args[k]) is t and (t is bool or number(args[k]))
                                                 for k,t in params.items()))
        env=dict(args)
        for k, value in steps:
            env[k]=value(env)
        return output(env)
    return list(params.items()),run
