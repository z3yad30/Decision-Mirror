"""C7 test: the Omar scenario completes end to end with the fake client.
No real API call is made (team rule 6)."""
import importlib.util
import socket
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cli_demo.py"


def _load():
    spec = importlib.util.spec_from_file_location("cli_demo", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("real network call in a test")
    monkeypatch.setattr(socket.socket, "connect", blocked)


def test_omar_journey_with_fake_client(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli = _load()
    code = cli.main(["--db", str(tmp_path / "demo.db")])
    out = capsys.readouterr().out
    assert code == 0
    for marker in ("Registered", "Quiz submitted", "Advice",
                   "Approved: extraction ran", "Updated profile", "Demo finished OK"):
        assert marker in out


def test_checkpoint_resumes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli = _load()
    cp = cli.Checkpoint(tmp_path / "cp.json", enabled=True)
    cp.mark("register", user_id="u1")
    again = cli.Checkpoint(tmp_path / "cp.json", enabled=True)
    assert again.done("register") and again.data["ids"]["user_id"] == "u1"
