OPS = ("==", "!=", ">=", "<=", ">", "<", "(", ")")


def tokenize(text):
    """Tokenize a predicate expression into identifiers, literals and operators."""
    return text.split()
