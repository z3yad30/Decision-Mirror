#!/usr/bin/env python3
"""One live end-to-end run against the real providers, over HTTP.

It starts the API server, registers a user, opens a session, sends four
messages, asks for a reading, approves the session and reads the database
directly to report what was stored. It never prints a key: the gateway reads
them from the environment.

Usage: python scripts/live_smoke.py [--port 8123] [--out FILE]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = [
    "The startup work is the kind I actually want to do.",
    "I have not asked whether the trial could be paid.",
    "My family depends on what I send home each month.",
    "The large company offer is safe but the work is dull.",
]
CONTEXT = (
    "I have an offer from a large company and one from a startup I like. "
    "The startup wants an answer in two weeks and pays less at first. "
    "My family depends on what I send home each month."
)
OPTIONS = [
    "Take the large company offer",
    "Take the startup offer",
    "Ask the startup for a three-month trial",
]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(port: int, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def read_database(path: str, session_id: str, user_id: str) -> dict:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        decision = connection.execute(
            "SELECT decision_id, status, retry_flag FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        extraction = connection.execute(
            "SELECT extraction_status, error_type, error_message, provider, model_version "
            "FROM extraction_results WHERE session_id = ? ORDER BY rowid DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        observations = connection.execute(
            "SELECT COUNT(*) AS count FROM observations WHERE user_id = ?", (user_id,)
        ).fetchone()
        reading = connection.execute(
            "SELECT ranking_status, provider, ranker_provider FROM advice_readings "
            "WHERE session_id = ? ORDER BY rowid DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        messages = connection.execute(
            "SELECT role, provider, model_version FROM chat_messages WHERE session_id = ? "
            "ORDER BY created_at",
            (session_id,),
        ).fetchall()
    finally:
        connection.close()
    return {
        "session_status": decision["status"] if decision else None,
        "needs_retry": bool(decision["retry_flag"]) if decision else None,
        "extraction_ok": (extraction["extraction_status"] == "success") if extraction else False,
        "extraction_status": extraction["extraction_status"] if extraction else None,
        "extraction_error": (
            f"{extraction['error_type']}: {extraction['error_message']}"
            if extraction and extraction["error_type"]
            else None
        ),
        "extraction_provider": extraction["provider"] if extraction else None,
        "extraction_model": extraction["model_version"] if extraction else None,
        "observations_stored": observations["count"] if observations else 0,
        "reading_status": reading["ranking_status"] if reading else None,
        "reading_provider": reading["provider"] if reading else None,
        "ranking_provider": reading["ranker_provider"] if reading else None,
        "assistant_messages": [
            {"provider": row["provider"], "model": row["model_version"]}
            for row in messages
            if row["role"] == "system"
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    port = args.port or free_port()
    database = os.path.join(tempfile.mkdtemp(prefix="smoke-"), "smoke.sqlite3")
    environment = dict(os.environ)
    environment["DM_DATABASE_PATH"] = database
    environment["PYTHONPATH"] = str(ROOT / "src")
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "decision_mirror.app.api:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    started = time.time()

    def mark(label: str) -> None:
        print(f"[{time.time() - started:5.1f}s] {label}", file=sys.stderr, flush=True)
    result: dict = {"port": port, "provider_order": environment.get("LLM_PROVIDER_ORDER")}
    try:
        if not wait_for(port):
            output = server.stdout.read() if server.stdout else ""
            print(output[-3000:], file=sys.stderr)
            raise SystemExit("server did not start")
        mark("server up")

        def post(path: str, payload: dict, token: str | None = None) -> tuple[int, dict]:
            """POST to our own API and return (status, decoded body)."""
            body = json.dumps(payload).encode("utf-8")
            request = urllib.request.Request(
                base + path, data=body, method="POST"
            )
            request.add_header("Content-Type", "application/json")
            if token:
                request.add_header("Authorization", f"Bearer {token}")
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                return error.code, {"detail": error.read().decode("utf-8", "replace")}

        status, auth = post(
            "/auth/register",
            {
                "email": f"smoke-{int(time.time())}@example.com",
                "password": "correct-horse-battery",
                "accepted_privacy_notice": True,
            },
        )
        if status >= 400:
            raise SystemExit(f"register failed: {status} {auth}")
        token = auth["access_token"]
        user_id = auth["user_id"]
        status, opened = post(
            "/sessions",
            {"name": "Two offers", "context_paragraph": CONTEXT, "options": OPTIONS},
            token,
        )
        if status >= 400:
            raise SystemExit(f"open session failed: {status} {opened}")
        session_id = opened["session_id"]
        result["session_id"] = session_id
        mark("session open")
        replies = []
        for message in MESSAGES:
            status, sent = post(
                f"/sessions/{session_id}/messages", {"message": message}, token
            )
            if status >= 400:
                raise SystemExit(f"message failed: {status} {sent}")
            replies.append(sent["assistant_message"]["text"][:120])
            mark(f"message {len(replies)}")
        result["question_count"] = len(replies)
        status, reading = post(f"/sessions/{session_id}/advice", {}, token)
        if status >= 400:
            raise SystemExit(f"advice failed: {status} {reading}")
        mark("reading")
        result["reading"] = {
            "pattern": reading["pattern"][:400],
            "tension": reading["tension"][:300],
            "ranking_status": reading.get("ranking_status"),
            "ranked": [item["option"] for item in reading.get("ranked_options", [])],
        }
        approve_status, approved = post(
            f"/sessions/{session_id}/approve", {}, token
        )
        mark("approve")
        result["approve_status_code"] = approve_status
        if approve_status >= 400:
            result["approve_error"] = json.dumps(approved)[:300]
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        if server.stdout is not None:
            tail = server.stdout.read() or ""
            result["server_log"] = [
                line for line in tail.splitlines()
                if "soft problem" in line or "rejected" in line or "failed" in line
            ][-10:]
        result.update(read_database(database, result.get("session_id", ""), locals().get("user_id", "")))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
