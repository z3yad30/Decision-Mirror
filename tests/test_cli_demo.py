"""C7 test: the Omar scenario completes end to end with the fake client.

No real API call is made (team rule 6): the demo builds its own runtime from the
project's fake chat client, fake embedder and mock extraction client, and the
autouse fixture below turns any socket connection into a failure.
"""
import importlib.util
import json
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


@pytest.fixture
def demo(tmp_path, monkeypatch, capsys):
    """Run the demo in a temporary directory and return (code, printed output)."""
    monkeypatch.chdir(tmp_path)
    # The demo points DM_DATABASE_PATH at its own database; monkeypatch puts the
    # original value back afterwards so other tests are unaffected.
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "unused.db"))
    cli = _load()
    code = cli.main(["--db", str(tmp_path / "demo.db")])
    return code, capsys.readouterr().out


def test_omar_journey_with_fake_client(demo):
    code, out = demo
    assert code == 0
    for marker in ("Registered", "Quiz submitted", "Advice",
                   "Approved: extraction ran", "Updated profile",
                   "Demo finished OK"):
        assert marker in out


def test_chat_reaches_the_ready_signal(demo):
    _, out = demo
    assert "you> The bank pays well and my family likes it." in out
    assert "That is enough. Give me a moment and I will write up" in out


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: demo asserts a ranked advice shape")
def test_advice_ranks_every_option(demo):
    _, out = demo
    advice = out.split("=== Advice ===", 1)[1].split("=== Approved", 1)[0]
    ranked = json.loads(advice)["ranked_options"]
    assert [entry["rank"] for entry in ranked] == [1, 2]
    assert {entry["option"] for entry in ranked} == {"Bank job", "Startup job"}


def test_t06_has_a_long_history_to_work_on(demo):
    """T06 needs 8 usable decisions for the strong tier; the demo approves 12."""
    _, out = demo
    t06 = out.split("=== T06 self-consistency", 1)[1].split("=== History", 1)[0]
    assert '"tier": "strong"' in t06


def test_checkpoint_resumes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli = _load()
    cp = cli.Checkpoint(tmp_path / "cp.json", enabled=True)
    cp.mark("register", user_id="u1")
    again = cli.Checkpoint(tmp_path / "cp.json", enabled=True)
    assert again.done("register") and again.data["ids"]["user_id"] == "u1"


def test_resume_belongs_to_a_real_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli = _load()
    with pytest.raises(SystemExit):
        cli.main(["--resume", "--db", str(tmp_path / "demo.db")])


def test_real_mode_without_a_key_stops_before_any_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    cli = _load()
    assert cli.main(["--real", "--db", str(tmp_path / "demo.db")]) == 2
    assert not (tmp_path / "demo.db").exists()


def test_paths_keep_a_real_run_resumable(tmp_path):
    cli = _load()
    given = tmp_path / "demo.db"

    db, checkpoint = cli._paths(type("Args", (), {"db": str(given), "real": True})())
    assert db == str(given)
    assert checkpoint == tmp_path / "demo.checkpoint.json"

    # No --db and --real: a stable pair, so --resume finds the same database.
    db, checkpoint = cli._paths(type("Args", (), {"db": None, "real": True})())
    assert checkpoint is not None and checkpoint.name == "demo.checkpoint.json"
    assert db.endswith("/dm-cli-demo/demo.sqlite3")
    assert checkpoint.parent.name == "dm-cli-demo"

    # A fake run always starts fresh and has nothing to resume.
    db, checkpoint = cli._paths(type("Args", (), {"db": None, "real": False})())
    assert checkpoint is None and "dm-cli-demo-" in db


def test_database_directory_is_created(tmp_path, monkeypatch, capsys):
    """A --real run points at $TMPDIR/dm-cli-demo, which may not exist yet.

    SQLite will not create the directory, so without an explicit mkdir the run
    dies with "unable to open database file" before any model call.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "unused.db"))
    cli = _load()
    database = tmp_path / "nested" / "deeper" / "demo.db"
    assert not database.parent.exists()

    assert cli.main(["--db", str(database)]) == 0
    assert database.exists()


def _section(output: str, title: str) -> str:
    """The text of one printed section, so a value can be read back as JSON."""
    header = f"=== {title} ==="
    start = output.index(header) + len(header)
    end = output.find("\n=== ", start)
    return output[start:] if end == -1 else output[start:end]


HISTORY_TITLE = "History (T01-T05 over every approved decision)"


def test_second_run_on_the_same_database(tmp_path, monkeypatch, capsys):
    """Running twice on one database must not register again or add a decision."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "unused.db"))
    cli = _load()
    database = str(tmp_path / "demo.db")

    assert cli.main(["--db", database]) == 0
    first = capsys.readouterr().out
    first_decisions = json.loads(_section(first, HISTORY_TITLE))["decisions"]

    assert cli.main(["--db", database]) == 0
    out = capsys.readouterr().out
    assert "Signed in to the existing demo account" in out
    assert "Quiz already submitted for this account" in out
    assert "Skipped the Omar session" in out
    assert "Demo finished OK" in out

    # T06 must keep counting the same decisions instead of gaining one per run.
    second_decisions = json.loads(_section(out, HISTORY_TITLE))["decisions"]
    assert second_decisions == first_decisions
    assert second_decisions == len(cli.SYNTHETIC_HISTORY) + 1
