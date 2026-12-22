class RouteError(Exception):
    """Base class for routing errors."""


class NotFound(RouteError):
    """No route matched the path."""


class MethodNotAllowed(RouteError):
    """Path exists but the method is not supported."""

    def __init__(self, allowed):
        self.allowed = sorted(allowed)
        super().__init__("method not allowed: " + ", ".join(self.allowed))
