from __future__ import annotations

import ast
import inspect
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from decision_mirror.app import schemas, services
from decision_mirror.app.api import app


ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "src" / "decision_mirror" / "app" / "services.py"
OPENAPI = ROOT / "docs" / "design" / "openapi.json"


def test_service_signatures_are_user_scoped_except_documented_registration():
    for name, function in inspect.getmembers(services, inspect.isfunction):
        if name.startswith("_") or function.__module__ != services.__name__:
            continue
        parameters = list(inspect.signature(function).parameters)
        if name == "register":
            assert "user identifier is generated" in (function.__doc__ or "")
        elif name == "login":
            assert parameters == ["email", "password"]
        elif name == "configure_store":
            assert parameters == ["store"]
        else:
            assert parameters[0] == "user_id", (name, parameters)


def test_every_service_body_only_raises_not_implemented():
    module = ast.parse(SERVICES.read_text(encoding="utf-8"))
    functions = [
        node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
        and node.name not in {"configure_store", "get_profile"}
    ]
    assert functions
    for function in functions:
        body = function.body[1:] if ast.get_docstring(function) else function.body
        assert len(body) == 1, function.name
        statement = body[0]
        assert isinstance(statement, ast.Raise), function.name
        assert isinstance(statement.exc, ast.Name), function.name
        assert statement.exc.id == "NotImplementedError", function.name


def test_every_request_model_forbids_extra_fields():
    models = [
        model
        for model in schemas.RequestModel.__subclasses__()
        if model is not schemas.RequestModel
    ]
    assert models
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__


def test_register_requires_privacy_acceptance():
    assert "accepted_privacy_notice" in schemas.RegisterRequest.model_fields
    assert schemas.RegisterRequest.model_fields[
        "accepted_privacy_notice"
    ].is_required()


def test_profile_confidence_description_matches_aggregation():
    description = schemas.TraitProfile.model_fields["confidence"].description
    assert "W / (W + k)" in description
    assert "not an average" in description.lower()


def test_advice_response_ranks_every_option_once():
    response = {
        "pattern": "Growth is important.",
        "tension": "Time is limited.",
        "options": ["Accept", "Decline"],
        "ranked_options": [
            {"option": "Accept", "rank": 1, "justification": "Supports growth."},
            {"option": "Decline", "rank": 2, "justification": "Preserves time."},
        ],
    }
    schemas.AdviceResponse.model_validate(response)

    duplicated = {
        **response,
        "ranked_options": [
            {"option": "Accept", "rank": 1, "justification": "First."},
            {"option": "Accept", "rank": 2, "justification": "Second."},
        ],
    }
    with pytest.raises(ValidationError):
        schemas.AdviceResponse.model_validate(duplicated)


def test_every_api_route_returns_501():
    client = TestClient(app)
    requests = (
        (
            "POST",
            "/auth/register",
            {
                "email": "user@example.com",
                "password": "password123",
                "accepted_privacy_notice": True,
            },
        ),
        ("POST", "/auth/login", {"email": "user@example.com", "password": "password123"}),
        ("GET", "/quiz", None),
        ("POST", "/quiz/answers", {"answers": {"Q01": "A"}}),
        ("POST", "/sessions", {"context_paragraph": "Context", "options": ["A", "B"]}),
        ("POST", "/sessions/S001/messages", {"message": "I am unsure"}),
        ("POST", "/sessions/S001/advice", None),
        ("POST", "/sessions/S001/approve", {}),
        ("POST", "/sessions/S001/reject", {}),
        ("GET", "/sessions", None),
        ("GET", "/sessions/S001", None),
        ("GET", "/profile", None),
        ("GET", "/profile/history?period=all", None),
        ("DELETE", "/me", {"confirm": True}),
    )
    for method, path, body in requests:
        response = client.request(method, path, json=body)
        assert response.status_code == 501, (method, path, response.text)

    documented = {
        (method, route.path)
        for route in app.routes
        if getattr(route, "endpoint", None).__module__ == "decision_mirror.app.api"
        if hasattr(route, "methods")
        for method in route.methods
        if method not in {"HEAD", "OPTIONS"}
    }
    expected_routes = {
        ("POST", "/auth/register"),
        ("POST", "/auth/login"),
        ("GET", "/quiz"),
        ("POST", "/quiz/answers"),
        ("POST", "/sessions"),
        ("POST", "/sessions/{session_id}/messages"),
        ("POST", "/sessions/{session_id}/advice"),
        ("POST", "/sessions/{session_id}/approve"),
        ("POST", "/sessions/{session_id}/reject"),
        ("GET", "/sessions"),
        ("GET", "/sessions/{session_id}"),
        ("GET", "/profile"),
        ("GET", "/profile/history"),
        ("DELETE", "/me"),
    }
    assert expected_routes == documented


def test_exported_openapi_matches_a_fresh_export():
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_openapi.py"), "--check"],
        cwd=ROOT,
        check=True,
    )
    from decision_mirror.app.api import app as fresh_app

    expected = json.dumps(
        fresh_app.openapi(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
    assert OPENAPI.read_text(encoding="utf-8") == expected
