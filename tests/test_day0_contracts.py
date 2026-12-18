from __future__ import annotations

import ast
import inspect
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from fastapi.routing import APIRoute
from pydantic import ValidationError
import pytest

from decision_mirror.app import schemas, services
from decision_mirror.app.api import app
from decision_mirror.app.deps import get_current_user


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
            # The client address is the throttle's second key, not a user scope.
            assert parameters == ["email", "password", "client_ip"]
        elif name == "configure_store":
            assert parameters == ["store"]
        elif name == "configure_services":
            assert parameters == [
                "approval_pipeline",
                "elicitation",
                "advisor",
                "ranker",
                "describer",
                "find_relevant",
                "clock",
                "settings",
                "model_version",
            ]
        else:
            assert parameters[0] == "user_id", (name, parameters)


def test_every_service_is_implemented_and_login_stays_wired_to_auth():
    module = ast.parse(SERVICES.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    }
    expected = {
        "register", "login", "get_quiz", "submit_quiz", "open_session",
        "open_conversation", "get_session", "send_message", "get_advice", "approve", "reject",
        "list_sessions", "get_history", "delete_account", "get_profile",
        "configure_store", "configure_services",
    }
    assert set(functions) == expected
    for function in functions.values():
        for node in ast.walk(function):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
                assert node.exc.id != "NotImplementedError", function.name
    login = functions["login"]
    body = login.body[1:] if ast.get_docstring(login) else login.body
    assert len(body) == 1 and isinstance(body[0], ast.Return)
    assert body[0].value.func.id == "authenticate"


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
        "ranking_status": "ranked",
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


def test_auth_routes_work_and_every_other_route_requires_a_token(tmp_path, monkeypatch):
    public = {("/auth/register", "POST"), ("/auth/login", "POST")}
    protected = [route for route in app.routes if isinstance(route, APIRoute)]
    seen_public = set()
    for route in protected:
        for method in route.methods - {"HEAD", "OPTIONS"}:
            key = (route.path, method)
            if key in public:
                seen_public.add(key)
                assert not any(dep.call is get_current_user for dep in route.dependant.dependencies), key
            else:
                assert any(dep.call is get_current_user for dep in route.dependant.dependencies), key
    assert seen_public == public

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
        ("POST", "/sessions/{session_id}/opening"),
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
