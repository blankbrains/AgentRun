from .lexer import tokenize


def _literal(token):
    if token == "true":
        return True
    if token == "false":
        return False
    if token == "null":
        return None
    try:
        return int(token)
    except ValueError:
        return token


def evaluate(expr, context):
    """Evaluate a predicate such as `age >= 18 and (city == 'Paris' or vip == true)`."""
    tokens = tokenize(expr)
    from .parser import parse

    ast = parse(tokens)

    def run(node):
        kind = node[0]
        if kind == "and":
            return run(node[1]) and run(node[2])
        if kind == "or":
            return run(node[1]) or run(node[2])
        if kind == "not":
            return not run(node[1])
        _, ident, op, raw = node
        left = context.get(ident)
        right = _literal(raw)
        if left is None or right is None:
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            return False
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        if type(left) is not type(right):
            return False
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        raise ValueError(f"unknown operator: {op!r}")

    return bool(run(ast))
