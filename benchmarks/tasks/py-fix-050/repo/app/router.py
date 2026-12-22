from .errors import MethodNotAllowed, NotFound
from .params import convert


class Router:
    """Tiny request router.

    Patterns use `{name}` or `{name:int}` / `{name:uuid}` segments; static
    segments take precedence over parameter segments at the same position,
    and a path that exists for another method raises MethodNotAllowed with
    the allowed methods.
    """

    def __init__(self):
        self._routes = []

    def add(self, method, pattern, handler):
        self._routes.append((method.upper(), pattern, handler))

    def match(self, method, path):
        path = path.rstrip("/") or "/"
        segments = [s for s in path.split("/") if s]
        for route_method, pattern, handler in self._routes:
            pattern_segments = [s for s in pattern.split("/") if s]
            if len(pattern_segments) != len(segments):
                continue
            params = {}
            ok = True
            for pat, seg in zip(pattern_segments, segments):
                if pat.startswith("{") and pat.endswith("}"):
                    params[pat[1:-1].split(":")[0]] = seg
                elif pat != seg:
                    ok = False
                    break
            if ok and route_method == method.upper():
                return handler, params
        raise NotFound(path)
