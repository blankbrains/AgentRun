import uuid

import pytest

from app.errors import MethodNotAllowed, NotFound
from app.router import Router


def make_router():
    r = Router()
    r.add("GET", "/users/me", lambda: "me")
    r.add("GET", "/users/{id:int}", lambda: "user")
    r.add("POST", "/users/{id:int}", lambda: "create")
    r.add("GET", "/items/{item_id:uuid}", lambda: "item")
    r.add("GET", "/files/{name}", lambda: "file")
    return r


def test_static_beats_param_and_int_convert():
    r = make_router()
    handler, params = r.match("GET", "/users/me")
    assert handler() == "me"
    handler, params = r.match("GET", "/users/42/")
    assert handler() == "user" and params == {"id": 42}
    with pytest.raises(NotFound):
        r.match("GET", "/users/abc")


def test_method_not_allowed_reports_allowed_methods():
    r = make_router()
    with pytest.raises(MethodNotAllowed) as exc:
        r.match("DELETE", "/users/42")
    assert exc.value.allowed == ["GET", "POST"]
    with pytest.raises(NotFound):
        r.match("GET", "/nope")


def test_uuid_and_string_params():
    r = make_router()
    value = str(uuid.uuid4())
    handler, params = r.match("GET", f"/items/{value}")
    assert handler() == "item" and params["item_id"] == uuid.UUID(value)
    with pytest.raises(NotFound):
        r.match("GET", "/items/not-a-uuid")
    handler, params = r.match("GET", "/files/report.txt")
    assert handler() == "file" and params == {"name": "report.txt"}
