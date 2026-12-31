"""Finite scalar decisions. Interpret only validated syntax over JSON primitives."""
import ast
from itertools import product
import json
import keyword
from math import prod
import operator
import re

from .behavior import read_json, scalar, validate
from .dashboard import private_write
from .features import canonical
from .scan import SENSITIVE_PATTERN

CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
       ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
UNSUPPORTED = "Outside the supported scalar decision subset"


def identifier(name):
    return name != "__debug__" and name.isascii() and name.isidentifier() and not keyword.iskeyword(name)


def parse(source, mode):
    if len(source) > 8192 or SENSITIVE_PATTERN.search(source):
        raise ValueError(UNSUPPORTED)
    try:
        tree = ast.parse(source, mode=mode)
    except (SyntaxError, RecursionError, OverflowError):
        raise ValueError(UNSUPPORTED) from None
    if sum(1 for _ in ast.walk(tree)) > 256:
        raise ValueError(UNSUPPORTED)
    return tree


def expression(tree, names):
    # Construct closures for ALL branches before evaluating any input.
    if isinstance(tree, ast.Name) and tree.id in names:
        return operator.itemgetter(tree.id)
    if isinstance(tree, ast.Constant) and scalar(tree.value):
        canonical(tree.value)
        return lambda env: tree.value
    if isinstance(tree, ast.UnaryOp):
        arg = expression(tree.operand, names)
        if isinstance(tree.op, ast.Not):
            return lambda env: not arg(env)
        if isinstance(tree.op, ast.USub) and isinstance(tree.operand, ast.Constant) and type(
                tree.operand.value) in (int, float):
            return lambda env: -arg(env)
    if isinstance(tree, ast.IfExp):
        cond, yes, no = [expression(x, names) for x in (tree.test, tree.body, tree.orelse)]
        return lambda env: yes(env) if cond(env) else no(env)
    if isinstance(tree, ast.BoolOp):
        parts = [expression(x, names) for x in tree.values]
        stop = isinstance(tree.op, ast.Or)
        def logic(env):
            for term in parts:
                result = term(env)
                if bool(result) == stop:
                    return result
            return result
        return logic
    if isinstance(tree, ast.Compare) and all(type(op) in CMP for op in tree.ops):
        first = expression(tree.left, names)
        parts = [(CMP[type(op)], expression(x, names)) for op, x in zip(tree.ops, tree.comparators)]
        def compare(env):
            left = first(env)
            for op, arg in parts:
                right = arg(env)
                if not op(left, right):
                    return False
                left = right
            return True
        return compare
    raise ValueError(UNSUPPORTED)


def decision(raw, name):
    if len(raw) > 8192:
        raise ValueError(UNSUPPORTED)
    source = raw.decode("utf8")
    if any(re.search(r"coding[:=]", line) for line in source.splitlines()[:2]):
        raise ValueError(UNSUPPORTED)
    module = parse(source, "exec")
    if len(module.body) != 1 or not isinstance(module.body[0], ast.FunctionDef):
        raise ValueError(UNSUPPORTED)
    fn = module.body[0]
    a = fn.args
    params = [x.arg for x in a.args]
    if (fn.name != name or fn.decorator_list or fn.returns or getattr(fn, "type_params", [])
            or a.defaults or a.posonlyargs or a.vararg or a.kwonlyargs or a.kwarg
            or any(x.annotation for x in a.args) or len(set(params)) != len(params)
            or not all(map(identifier, params)) or not isinstance(fn.body[-1], ast.Return)):
        raise ValueError(UNSUPPORTED)
    names = set(params)
    steps = []
    for stmt in fn.body[:-1]:
        if (not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1
                or not isinstance(stmt.targets[0], ast.Name)):
            raise ValueError(UNSUPPORTED)
        key = stmt.targets[0].id
        if not identifier(key):
            raise ValueError(UNSUPPORTED)
        steps.append((key, expression(stmt.value, names)))
        names.add(key)
    output = expression(fn.body[-1].value, names)
    def run(args):
        if set(args) != set(params):
            raise ValueError("Case arguments differ from target")
        env = dict(args)
        for key, value in steps:
            env[key] = value(env)
        return output(env)
    return params, run


def grid(source):
    data = dict(source)
    if set(data) != {"ticket","scope","runner","domains","before","expected"}:
        raise ValueError("Supply ticket, scope, runner, domains, before and expected")
    domains = data.pop("domains")
    if (not isinstance(domains, dict) or not 1 <= len(domains) <= 20
            or any(not identifier(k) or not isinstance(v, list) or not v
                   or not all(map(scalar, v)) for k,v in domains.items())
            or prod(map(len, domains.values())) > 500):
        raise ValueError("Use named scalar domains giving 1..500 combinations")
    rules = {}
    for field in ("before", "expected"):
        expr = data.pop(field)
        if not isinstance(expr, str):
            raise ValueError("Supply literal decision expressions")
        rules[field] = expression(parse(expr, "eval").body, domains)
    rows = []
    try:
        for i, values in enumerate(product(*domains.values()), 1):
            args = dict(zip(domains, values))
            rows.append(dict(id=f"C{i:03}", input=args, **{k:f(args) for k,f in rules.items()}))
    except TypeError:
        raise ValueError("Incompatible values in case grid") from None
    validate(rows)
    return dict(data,cases=rows)


def expand(spec, output):
    """Generate a draft only. Reviewing it is an independent operator action."""
    data=grid(read_json(spec,32000))
    private_write(output, json.dumps(data, indent=2, allow_nan=False)+"\n")
    return dict(status="draft", cases=len(data["cases"]), output=str(output))
