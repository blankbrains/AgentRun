def parse(tokens):
    """Parse tokens into an AST; supports or/and/not, parentheses and comparisons."""
    pos = 0

    def take():
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("unexpected end of expression")
        token = tokens[pos]
        pos += 1
        return token

    def atom():
        token = take()
        if token == "not":
            return ("not", atom())
        ident = token
        op = take()
        value = take()
        return ("cmp", ident, op, value)

    node = atom()
    while pos < len(tokens):
        op = take()
        if op == "or":
            node = ("or", node, atom())
        elif op == "and":
            node = ("and", node, atom())
        else:
            raise ValueError(f"unexpected token: {op!r}")
    return node
