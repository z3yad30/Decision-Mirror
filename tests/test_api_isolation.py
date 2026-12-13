from __future__ import annotations

from datetime import timezone

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

from decision_mirror.app import api, schemas
from decision_mirror.app.api import app
from decision_mirror.app.auth import clear_store_cache, get_store, register_user
from decision_mirror.app.deps import get_current_user
from decision_mirror.app.runtime import Runtime


@pytest.fixture
def auth_store(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "api-isolation.db"))
    clear_store_cache()
    api.set_runtime(Runtime())
    yield get_store()
    api.set_runtime(None)
    get_store().close()
    clear_store_cache()


def _depends_on_current_user(dependant) -> bool:
    return any(
        dependency.call is get_current_user
        or _depends_on_current_user(dependency)
        for dependency in dependant.dependencies
    )


def test_only_registration_and_login_are_public_routes():
    public = {("/auth/register", "POST"), ("/auth/login", "POST")}
    observed_public = set()

    for route in (route for route in app.routes if isinstance(route, APIRoute)):
        for method in route.methods - {"HEAD", "OPTIONS"}:
            key = (route.path, method)
            if key in public:
                observed_public.add(key)
                assert not _depends_on_current_user(route.dependant), key
            else:
                assert _depends_on_current_user(route.dependant), key

    assert observed_public == public


def test_identical_decision_text_remains_scoped_to_authenticated_user(auth_store):
    store = auth_store
    user_a = register_user("a@example.com", "password-for-user-a", True)
    user_b = register_user("b@example.com", "password-for-user-b", True)
    identical_text = "I compared the options and selected the same plan."

    for user_id, decision_id, session_id in (
        (user_a.user_id, "D-A", "S-A"),
        (user_b.user_id, "D-B", "S-B"),
    ):
        store.create_session(
            user_id=user_id,
            decision_id=decision_id,
            session_id=session_id,
            decision_text=identical_text,
            decision_date="2026-12-01T10:00:00Z",
            approval_date=None,
            status="pending",
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=False,
        )

    scoped_a = get_current_user(
        HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=user_a.access_token
        )
    )
    scoped_b = get_current_user(
        HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=user_b.access_token
        )
    )

    assert scoped_a == user_a.user_id
    assert scoped_b == user_b.user_id
    assert [row.decision_id for row in store.list_sessions(scoped_a)] == ["D-A"]
    assert [row.decision_id for row in store.list_sessions(scoped_b)] == ["D-B"]


def test_session_handlers_enforce_owner_scope(auth_store):
    first = register_user("http-a@example.com", "password-for-user-a", True)
    second = register_user("http-b@example.com", "password-for-user-b", True)
    created = api.open_session(
        schemas.OpenSessionRequest(
            context_paragraph="I compared the same decision options.",
            options=["Option A", "Option B"],
        ),
        user_id=first.user_id,
    )
    own = api.get_session(created.session_id, user_id=first.user_id)
    with pytest.raises(HTTPException) as cross_user:
        api.get_session(created.session_id, user_id=second.user_id)
    listed = api.list_sessions(user_id=second.user_id)

    assert own.decision_text == "I compared the same decision options."
    assert cross_user.value.status_code == 404
    assert listed.sessions == []


@pytest.mark.parametrize(
    ("handler", "arguments"),
    [
        (api.get_session, ()),
        (
            api.send_message,
            (schemas.SendMessageRequest(message="Cross-user message"),),
        ),
        (api.get_advice, ()),
        (api.approve, (schemas.ApproveRequest(),)),
        (api.reject, (schemas.RejectRequest(),)),
    ],
    ids=["read-session", "send-message", "get-advice", "approve", "reject"],
)
def test_session_resource_handlers_reject_other_users(
    auth_store, handler, arguments
):
    owner = register_user("owner@example.com", "password-for-owner", True)
    other = register_user("other@example.com", "password-for-other", True)
    created = api.open_session(
        schemas.OpenSessionRequest(
            context_paragraph="Private decision text",
            options=["Option A", "Option B"],
        ),
        user_id=owner.user_id,
    )

    with pytest.raises(HTTPException) as cross_user:
        handler(created.session_id, *arguments, user_id=other.user_id)

    assert cross_user.value.status_code == 404
    assert [row.session_id for row in auth_store.list_sessions(owner.user_id)] == [
        created.session_id
    ]
    assert auth_store.list_chat_messages(owner.user_id, created.session_id) == []


def test_delete_account_route_revokes_token_and_removes_user(auth_store):
    account = register_user("delete@example.com", "password-for-delete", True)
    api.open_session(
        schemas.OpenSessionRequest(
            context_paragraph="Private decision", options=["A", "B"]
        ),
        user_id=account.user_id,
    )
    deleted = api.delete_account(
        schemas.DeleteAccountRequest(confirm=True), user_id=account.user_id
    )

    assert deleted.deleted is True
    with pytest.raises(HTTPException) as after_delete:
        get_current_user(
            HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=account.access_token
            )
        )
    assert after_delete.value.status_code == 401
    assert auth_store.get_account_by_email("delete@example.com") is None


def test_authenticated_http_routes_isolate_two_real_accounts(auth_store):
    with TestClient(app) as client:
        assert client.get("/sessions").status_code == 401

        def register(email: str) -> tuple[str, str]:
            response = client.post(
                "/auth/register",
                json={
                    "email": email,
                    "password": "correct-horse-battery",
                    "accepted_privacy_notice": True,
                },
            )
            assert response.status_code == 200
            body = response.json()
            return body["user_id"], body["access_token"]

        owner_id, owner_token = register("http-owner@example.com")
        other_id, other_token = register("http-other@example.com")
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        questions = client.get("/quiz", headers=owner_headers)
        assert questions.status_code == 200
        first_question = questions.json()["questions"][0]
        submitted = client.post(
            "/quiz/answers",
            headers=owner_headers,
            json={"answers": {first_question["question_id"]: first_question["options"][0]["option_id"]}},
        )
        assert submitted.status_code == 200
        owner_profile = client.get("/profile", headers=owner_headers).json()
        other_profile = client.get("/profile", headers=other_headers).json()
        assert any(
            trait.get("n_observations_used", trait.get("usable_count", 0))
            for trait in owner_profile["traits"]
        )
        assert all(
            trait.get("n_observations_used", trait.get("usable_count", 0)) == 0
            for trait in other_profile["traits"]
        )
        assert owner_profile["evidence_sources"]
        assert all(
            source["source"] == "quiz"
            for source in owner_profile["evidence_sources"]
        )
        assert other_profile["evidence_sources"] == []
        assert client.get("/profile/history", headers=other_headers).json()["entries"] == []

        identical_text = "'; DROP TABLE users; --"
        owner_session = client.post(
            "/sessions",
            headers=owner_headers,
            json={"context_paragraph": identical_text, "options": ["A", "B"]},
        )
        other_session = client.post(
            "/sessions",
            headers=other_headers,
            json={"context_paragraph": identical_text, "options": ["A", "B"]},
        )
        assert owner_session.status_code == other_session.status_code == 200
        owner_session_id = owner_session.json()["session_id"]
        other_session_id = other_session.json()["session_id"]
        assert owner_session_id != other_session_id
        assert [
            row["session_id"]
            for row in client.get("/sessions", headers=owner_headers).json()["sessions"]
        ] == [owner_session_id]
        assert [
            row["session_id"]
            for row in client.get("/sessions", headers=other_headers).json()["sessions"]
        ] == [other_session_id]

        owner_path = f"/sessions/{owner_session_id}"
        assert client.get(owner_path, headers=other_headers).status_code == 404
        assert client.post(
            f"{owner_path}/messages",
            headers=other_headers,
            json={"message": "Cross-account access attempt"},
        ).status_code == 404
        assert client.post(f"{owner_path}/advice", headers=other_headers).status_code == 404
        assert client.post(
            f"{owner_path}/approve", headers=other_headers, json={}
        ).status_code == 404
        assert client.post(
            f"{owner_path}/reject", headers=other_headers, json={}
        ).status_code == 404
        owner_detail = client.get(owner_path, headers=owner_headers).json()
        assert owner_detail["saved_chat"] == []
        assert owner_detail["decision_text"] == identical_text
        assert auth_store.connection.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0] == 2

        deleted = client.request(
            "DELETE", "/me", headers=other_headers, json={"confirm": True}
        )
        assert deleted.status_code == 200
        assert client.get("/sessions", headers=other_headers).status_code == 401
        assert client.get(owner_path, headers=owner_headers).status_code == 200
        assert not auth_store.user_exists(other_id)
        assert auth_store.user_exists(owner_id)
