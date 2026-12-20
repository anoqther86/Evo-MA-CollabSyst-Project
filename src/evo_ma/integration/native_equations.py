"""Lower a bounded assignment language to the same audited operations. No Python execution."""
import ast
import re

from .native_numeric import _NAME

_FUNCTIONS = {"add","sub","mul","div","min","max","absdiff","pct","points","gross","grow","reduce","pow","round"}
_BIN = {ast.Add:"add",ast.Sub:"sub",ast.Mult:"mul",ast.Div:"div",ast.Pow:"pow"}


def lower(lines, namespace=()):
    code = []
    names = set(namespace) | set(re.findall(r"[a-zA-Z]\w*", " ".join(lines)))

    def emit(node,target=None):
        if isinstance(node, ast.Name) and _NAME.fullmatch(node.id):
            term = node.id
        elif isinstance(node,ast.Constant) and type(node.value) is int and node.value in (0,1,100):
            term = str(node.value)
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):
            term = None
            op, lhs, rhs = "sub","0",emit(node.operand)
        elif isinstance(node,ast.BinOp) and type(node.op) in _BIN:
            term = None
            op, lhs, rhs = _BIN[type(node.op)],emit(node.left),emit(node.right)
        elif (isinstance(node,ast.Call) and isinstance(node.func,ast.Name)
              and node.func.id in _FUNCTIONS and len(node.args)==2 and not node.keywords):
            term = None
            op, lhs, rhs = node.func.id,emit(node.args[0]),emit(node.args[1])
        else:
            raise ValueError("Use only named inputs, 0, 1, 100, arithmetic and approved two-argument functions.")
        if term is not None:
            if target is None:
                return term
            op, lhs, rhs = "add",term,"0"
        if target is None:
            index = len(code)
            while f"internalExpr{index}" in names:
                index += 1
            target = f"internalExpr{index}"
            names.add(target)
        code.append([target,op,lhs,rhs])
        return target

    for line in lines:
        if len(line)>300:
            raise ValueError("Use short assignments, one formula per line.")
        if "=" not in line:
            code.append(line.split())
            continue
        name, _, expr = line.partition("=")
        if not _NAME.fullmatch(name.strip()) or "#" in expr:
            raise ValueError("Use one plain assignment to a named variable.")
        try:
            tree = ast.parse(expr.strip(),mode="eval")
        except (SyntaxError,ValueError,RecursionError):
            raise ValueError(f"Invalid formula {line}. Use name = function(left, right).") from None
        if sum(1 for _ in ast.walk(tree))>64:
            raise ValueError("Split complex expressions.")
        try:
            emit(tree.body,name.strip())
        except ValueError as exc:
            raise ValueError(f"{line}: {exc}") from exc
    if len(code)>64:
        raise ValueError("Split this phase into fewer than 65 operations.")
    return code
