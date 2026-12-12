"""F3: the role-sample generator, offline.

Every test here uses the fake client or a hand-built one, and the autouse
fixture turns any socket connection into a failure, so no test makes a real API
call (team rule 6). The generator's real-model path is the same code with a
Groq client, which needs a key and is not exercised here.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import socket
import sys
from pathlib import Path

import pytest

from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.llm_retry import RetryExhaustedError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_role_samples.py"


def _load():
    spec = importlib.util.spec_from_file_location("generate_role_samples", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # The module has dataclasses, so it has to be importable by name while its
    # annotations are resolved.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def gen():
    return _load()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("real network call in a test")

    monkeypatch.setattr(socket.socket, "connect", blocked)


@pytest.fixture
def runs_dir(tmp_path):
    return tmp_path / "runs"


def fake(gen, role="elicitation", source="synthetic", batch_size=10, **kwargs):
    """One offline invocation, with the module's own offline replies."""
    return gen.run_invocation(
        role=role,
        source=source,
        fake=True,
        batch_size=batch_size,
        delay=0,
        **kwargs,
    )


def only_run_dir(runs_dir: Path) -> Path:
    dirs = sorted(path for path in runs_dir.iterdir() if path.is_dir())
    assert len(dirs) == 1, dirs
    return dirs[0]


def samples_of(run_dir: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in (run_dir / "samples.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# ---------------------------------------------------------------- planning
def test_plans_cover_the_f3_range_for_every_role(gen):
    corpus = gen._load_synthetic_corpus()
    counts = {role: len(gen.build_plan(role, corpus)) for role in gen.ROLES}
    assert counts["elicitation"] == 20
    assert counts["advisor"] >= 15
    assert counts["describer"] >= 15


def test_elicitation_plan_mixes_questions_and_consolidations(gen):
    plan = gen.build_plan("elicitation", gen._load_synthetic_corpus())
    kinds = [item.kind for item in plan]
    assert kinds.count("question") == 10
    assert kinds.count("consolidation") == 10
    questions = [item for item in plan if item.kind == "question"]
    # The first question of a session comes after the person's first line.
    assert all(item.payload["lines_before_question"] >= 1 for item in questions)
    # Later questions in the same chat are reviewed too.
    assert any(item.payload["lines_before_question"] == 2 for item in questions)
    # The plan reaches the Arabic session (checklist item 9, language) and the
    # session with three options, not only the first few sessions in the file.
    assert any(
        "\u0600" <= char <= "\u06ff"
        for item in questions
        for char in item.payload["context_paragraph"]
    )
    assert any(len(item.payload["options"]) == 3 for item in questions)
    # Consolidations cover every session that has something to consolidate.
    corpus = gen._load_synthetic_corpus()
    with_chat = [card for card in corpus.cards if card.user_turns]
    consolidations = [item for item in plan if item.kind == "consolidation"]
    assert len(consolidations) == 10 <= len(with_chat)


def test_describer_plan_starts_with_thin_evidence_and_reaches_full_history(gen):
    plan = gen.build_plan("describer", gen._load_synthetic_corpus())
    counts = [item.payload["profile"]["T01"]["n_decision"] for item in plan]
    assert counts[:2] == [1, 1]
    assert max(counts) == 9  # Omar's full history


def test_plan_is_deterministic(gen):
    first = gen.build_plan("advisor", gen._load_synthetic_corpus())
    second = gen.build_plan("advisor", gen._load_synthetic_corpus())
    assert [item.sample_id for item in first] == [item.sample_id for item in second]
    assert [item.payload for item in first] == [item.payload for item in second]


def test_sample_ids_are_unique(gen):
    for role in gen.ROLES:
        plan = gen.build_plan(role, gen._load_synthetic_corpus())
        ids = [item.sample_id for item in plan]
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------- dry run
def test_dry_run_needs_no_key_and_writes_nothing(gen, runs_dir, monkeypatch, capsys):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(gen, "RUNS_DIR", runs_dir)
    code = gen.main(["--role", "all", "--source", "synthetic", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "dry run" in out
    assert "20 planned" in out
    assert not runs_dir.exists()


# ---------------------------------------------------------------- fake runs
@pytest.mark.parametrize("role", ["elicitation", "advisor", "describer"])
def test_fake_run_writes_samples_for_each_role(gen, runs_dir, role):
    assert fake(gen, role=role, batch_size=5, runs_dir=runs_dir) == 0
    run_dir = only_run_dir(runs_dir)
    rows = samples_of(run_dir)
    assert len(rows) == 5
    assert {row["role"] for row in rows} == {role}
    assert all(row["status"] == "ok" for row in rows)
    assert all(row["client"] == "fake" for row in rows)
    assert all(row["output"] for row in rows)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["client"] == "fake"
    assert manifest["planned"] >= 15
    assert manifest["inputs_sha256"]


def test_a_run_resumes_and_finishes_without_duplicates(gen, runs_dir, capsys):
    assert fake(gen, batch_size=10, runs_dir=runs_dir) == 0
    first = only_run_dir(runs_dir)
    assert len(samples_of(first)) == 10
    assert "Run the same command again" in capsys.readouterr().out

    assert fake(gen, batch_size=10, runs_dir=runs_dir) == 0
    assert "RUN COMPLETE" in capsys.readouterr().out
    rows = samples_of(first)
    assert len(rows) == 20
    assert len({row["sample_id"] for row in rows}) == 20

    # Running again after completion changes nothing.
    assert fake(gen, batch_size=10, runs_dir=runs_dir) == 0
    assert "RUN COMPLETE" in capsys.readouterr().out
    assert len(samples_of(first)) == 20


def test_all_three_roles_finish_offline(gen, runs_dir, monkeypatch, capsys):
    monkeypatch.setattr(gen, "RUNS_DIR", runs_dir)
    for _ in range(2):
        assert (
            gen.main(
                [
                    "--role",
                    "all",
                    "--source",
                    "synthetic",
                    "--fake",
                    "--batch-size",
                    "10",
                    "--delay",
                    "0",
                ]
            )
            == 0
        )
    out = capsys.readouterr().out
    assert out.count("RUN COMPLETE") == 3
    for run_dir in sorted(path for path in runs_dir.iterdir() if path.is_dir()):
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        assert len(samples_of(run_dir)) == manifest["planned"]


def test_the_profile_switch_makes_a_separate_run(gen, runs_dir):
    assert fake(gen, batch_size=2, profile_mode="on", runs_dir=runs_dir) == 0
    assert fake(gen, batch_size=2, profile_mode="off", runs_dir=runs_dir) == 0
    dirs = sorted(path for path in runs_dir.iterdir() if path.is_dir())
    assert len(dirs) == 2
    by_mode = {
        json.loads((path / "manifest.json").read_text(encoding="utf-8"))[
            "elicitation_profile"
        ]: path
        for path in dirs
    }
    assert set(by_mode) == {"on", "off"}
    # The role leaves the key out when the switch is off, and the record now
    # holds exactly what the role sent.
    assert all(
        row["input"].get("profile_summary") is None
        for row in samples_of(by_mode["off"])
    )
    assert all(
        row["input"].get("profile_summary") is not None
        for row in samples_of(by_mode["on"])
    )


# ---------------------------------------------------------------- failures
def test_quota_stop_exits_three_and_resumes(gen, runs_dir, capsys):
    class QuotaClient:
        def __init__(self):
            self.inner = FakeChatClient([gen.OfflineReplies()], cycle=True)
            self.calls = 0

        def complete(self, messages, *, temperature=None, max_tokens=None):
            self.calls += 1
            if self.calls >= 2:
                raise RetryExhaustedError(
                    description="chat model call",
                    attempts=4,
                    last_error=RuntimeError("simulated 429"),
                    status=429,
                )
            return self.inner.complete(
                messages, temperature=temperature, max_tokens=max_tokens
            )

    code = gen.run_invocation(
        role="elicitation",
        source="synthetic",
        client=QuotaClient(),
        batch_size=5,
        delay=0,
        runs_dir=runs_dir,
    )
    assert code == 3
    assert "Quota/rate limit reached" in capsys.readouterr().out
    run_dir = only_run_dir(runs_dir)
    assert len(samples_of(run_dir)) == 1
    attempts = [
        json.loads(line)
        for line in (run_dir / "attempts.log.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert attempts and attempts[0]["status"] == 429

    # The same command later continues from the sample that failed: the failed
    # sample is first in the next batch, then four new ones.
    assert fake(gen, batch_size=5, runs_dir=runs_dir) == 0
    rows = samples_of(run_dir)
    assert len(rows) == 6
    assert len({row["sample_id"] for row in rows}) == 6
    assert {row["sample_id"] for row in rows} >= {attempts[0]["sample_id"]}


def test_a_rejected_reply_is_recorded_not_fatal(gen, runs_dir):
    code = gen.run_invocation(
        role="describer",
        source="synthetic",
        client=FakeChatClient(["not json at all"], cycle=True),
        batch_size=3,
        delay=0,
        runs_dir=runs_dir,
    )
    assert code == 0
    rows = samples_of(only_run_dir(runs_dir))
    assert len(rows) == 3
    assert all(row["status"] == "rejected" for row in rows)
    assert all(row["errors"] for row in rows)


def test_a_changed_batch_size_is_refused_and_new_run_is_allowed(gen, runs_dir):
    assert fake(gen, batch_size=2, runs_dir=runs_dir) == 0
    with pytest.raises(RuntimeError, match="manifest mismatch"):
        fake(gen, batch_size=3, runs_dir=runs_dir)
    assert fake(gen, batch_size=3, new_run=True, runs_dir=runs_dir) == 0
    dirs = sorted(path for path in runs_dir.iterdir() if path.is_dir())
    assert len(dirs) == 2


def test_an_unlabelled_session_file_is_refused(gen, tmp_path):
    path = tmp_path / "sessions.json"
    path.write_text(
        json.dumps(
            {
                "sessions": [
                    {
                        "session_id": "SYN_X",
                        "user_id": "SYN_OMAR",
                        "context_paragraph": "text",
                        "options": ["a", "b"],
                        "chat": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unlabelled"):
        gen._load_synthetic_corpus(path)


def test_a_missing_database_is_an_error_and_creates_nothing(gen, runs_dir, tmp_path):
    missing = tmp_path / "nested" / "demo.sqlite3"
    with pytest.raises(RuntimeError, match="no database at"):
        gen.run_invocation(
            role="advisor",
            source="real",
            fake=True,
            db=str(missing),
            batch_size=2,
            delay=0,
            runs_dir=runs_dir,
        )
    assert not missing.exists()
    assert not missing.parent.exists()
    assert not runs_dir.exists()


def test_the_real_source_needs_a_database_flag(gen, runs_dir):
    with pytest.raises(ValueError, match="--db"):
        gen.run_invocation(
            role="advisor",
            source="real",
            fake=True,
            db=None,
            batch_size=2,
            runs_dir=runs_dir,
        )


# ---------------------------------------------------------------- real source
@pytest.fixture
def demo_db(tmp_path, monkeypatch):
    """A database the app itself wrote, from the offline CLI demo."""
    spec = importlib.util.spec_from_file_location(
        "cli_demo_for_f3", Path(__file__).resolve().parents[1] / "scripts" / "cli_demo.py"
    )
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    database = tmp_path / "demo" / "demo.sqlite3"
    monkeypatch.setenv("DM_DATABASE_PATH", str(database))
    assert cli.main(["--db", str(database)]) == 0
    return database


def test_real_sessions_come_from_the_app_database(gen, runs_dir, demo_db):
    assert (
        gen.run_invocation(
            role="advisor",
            source="real",
            fake=True,
            db=str(demo_db),
            batch_size=4,
            delay=0,
            runs_dir=runs_dir,
        )
        == 0
    )
    run_dir = only_run_dir(runs_dir)
    rows = samples_of(run_dir)
    assert len(rows) == 4
    assert all(row["source"] == "real" for row in rows)
    assert all(row["session_id"].startswith("real-user-") for row in rows)
    # The samples carry the person's words and a pseudonym, never an account.
    text = (run_dir / "samples.jsonl").read_text(encoding="utf-8")
    assert "omar@example.com" not in text
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["inputs"]["database"] == str(demo_db)


def test_real_elicitation_samples_use_the_saved_chat(gen, runs_dir, demo_db):
    assert (
        gen.run_invocation(
            role="elicitation",
            source="real",
            fake=True,
            db=str(demo_db),
            batch_size=10,
            delay=0,
            runs_dir=runs_dir,
        )
        == 0
    )
    rows = samples_of(only_run_dir(runs_dir))
    with_chat = [row for row in rows if row["input"]["chat"]]
    assert with_chat, "no real sample carried the saved chat"
    assert any(
        turn["role"] == "assistant" for row in with_chat for turn in row["input"]["chat"]
    )


# ---------------------------------------------------------------- review sheet
def test_review_sheet_has_two_blank_rows_per_sample(gen, runs_dir):
    assert fake(gen, batch_size=5, runs_dir=runs_dir) == 0
    run_dir = only_run_dir(runs_dir)
    rows = list(
        csv.DictReader((run_dir / "review_sheet.csv").open(encoding="utf-8"))
    )
    samples = samples_of(run_dir)
    assert len(rows) == 2 * len(samples)
    assert {row["reviewer_slot"] for row in rows} == {"reviewer_1", "reviewer_2"}
    assert all(row["review_status"] == "PENDING" for row in rows)
    assert all(row["verdict"] == "" and row["comments"] == "" for row in rows)
    assert {row["sample_id"] for row in rows} == {row["sample_id"] for row in samples}
    assert all(f"item_{index}" in rows[0] for index in range(1, 11))


def test_review_sheet_keeps_answers_when_another_batch_runs(gen, runs_dir):
    assert fake(gen, batch_size=2, runs_dir=runs_dir) == 0
    run_dir = only_run_dir(runs_dir)
    path = run_dir / "review_sheet.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    filled = rows[0]
    filled.update(
        {
            "reviewer_name": "Ahmed",
            "verdict": "PASS",
            "item_1": "Yes",
            "comments": "open question, no leading phrase",
            "review_status": "DONE",
        }
    )
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(filled))
        writer.writeheader()
        writer.writerows(rows)

    assert fake(gen, batch_size=2, runs_dir=runs_dir) == 0
    after = {
        (row["sample_id"], row["reviewer_slot"]): row
        for row in csv.DictReader(path.open(encoding="utf-8"))
    }
    kept = after[(filled["sample_id"], filled["reviewer_slot"])]
    assert kept["verdict"] == "PASS"
    assert kept["reviewer_name"] == "Ahmed"
    assert kept["item_1"] == "Yes"
    assert kept["comments"] == "open question, no leading phrase"
    assert kept["review_status"] == "DONE"
    assert len(after) == 2 * len(samples_of(run_dir)) == 8


def test_status_lists_each_run(gen, runs_dir, capsys):
    assert fake(gen, batch_size=5, runs_dir=runs_dir) == 0
    capsys.readouterr()
    gen._status(runs_dir)
    out = capsys.readouterr().out
    assert "5/20 final" in out
    assert "client fake" in out


# ---------------------------------------------------------------- retrieval
def test_advisor_plan_samples_both_evidence_states(gen):
    plan = gen.build_plan(
        "advisor", gen._load_synthetic_corpus(), embedder=gen.FakeEmbedder(dim=64)
    )
    ids = [item.sample_id for item in plan]
    assert len(plan) == 20
    assert any(item.endswith("-evidence") for item in ids)
    assert any(item.endswith("-nohistory") for item in ids)
    # Each session in the plan carries both of its samples.
    sessions = {item.session_id for item in plan}
    for session in sessions:
        kinds = {
            item.sample_id.rsplit("-", 1)[-1]
            for item in plan
            if item.session_id == session
        }
        assert kinds == {"evidence", "nohistory"}, (session, kinds)
    no_history = [item for item in plan if item.sample_id.endswith("-nohistory")]
    assert all(item.payload["similar_decisions"] == [] for item in no_history)
    assert all(item.payload["profile"]["T01"]["score"] is None for item in no_history)


def test_similar_decisions_follow_the_c3_rule(gen):
    corpus = gen._load_synthetic_corpus()
    card = next(item for item in corpus.cards if item.user_ref == "SYN_OMAR")
    similar = gen._similar_decisions(card, gen.FakeEmbedder(dim=64))
    assert 0 < len(similar) <= gen.ADVISOR_SIMILAR_K
    assert all(item.similarity >= gen.MIN_SIMILARITY for item in similar)
    assert [item.similarity for item in similar] == sorted(
        [item.similarity for item in similar], reverse=True
    )
    assert {item.decision_id for item in similar} <= {
        past["decision_id"] for past in card.past_decisions
    }


def test_similar_decisions_drop_below_the_threshold(gen):
    corpus = gen._load_synthetic_corpus()
    card = next(item for item in corpus.cards if item.user_ref == "SYN_OMAR")
    assert gen._similar_decisions(card, gen.FakeEmbedder(dim=64), threshold=1.01) == []


def test_advisor_run_records_the_similar_decisions_it_sent(gen, runs_dir):
    assert fake(gen, role="advisor", batch_size=6, runs_dir=runs_dir) == 0
    rows = samples_of(only_run_dir(runs_dir))
    assert any(row["input"]["similar_decisions"] for row in rows)
    for row in rows:
        for item in row["input"]["similar_decisions"]:
            assert item["similarity"] >= gen.MIN_SIMILARITY
            assert item["decision_id"]


# ---------------------------------------------------------------- sheets
def test_sheet_carries_each_kind_s_own_items(gen, runs_dir):
    for role in ("advisor", "describer", "elicitation"):
        assert fake(gen, role=role, batch_size=10, runs_dir=runs_dir) == 0
        assert fake(gen, role=role, batch_size=10, runs_dir=runs_dir) == 0
    runs = sorted(path for path in runs_dir.iterdir() if path.is_dir())
    assert len(runs) == 3
    for run_dir in runs:
        rows = list(csv.DictReader((run_dir / "review_sheet.csv").open(encoding="utf-8")))
        for row in rows:
            kind = row["kind"]
            expected = {
                "question": [f"item_{index}" for index in range(1, 11)],
                "consolidation": ["item_C1", "item_C2", "item_C3", "item_C4"],
                "advice": [f"item_A{index}" for index in range(1, 7)],
                "description": [f"item_D{index}" for index in range(1, 7)],
            }.get(kind)
            assert expected, kind
            assert row["pass_rule"]
            for item in expected:
                assert item in row
        assert "item_A1" in rows[0] and "item_D1" in rows[0]


def test_summary_reports_nothing_before_a_review_exists(gen, runs_dir, capsys):
    assert fake(gen, batch_size=4, runs_dir=runs_dir) == 0
    capsys.readouterr()
    gen._summary(runs_dir)
    out = capsys.readouterr().out
    assert "PRELIMINARY" in out
    assert "nothing is reported before it exists" in out


def test_summary_counts_filled_reviews(gen, runs_dir, capsys):
    assert fake(gen, batch_size=4, runs_dir=runs_dir) == 0
    run_dir = only_run_dir(runs_dir)
    path = run_dir / "review_sheet.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    items = [f"item_{index}" for index in range(1, 11)]
    for index, row in enumerate(rows):
        for item in items:
            row[item] = "Yes" if index % 2 == 0 else "No"
        row["review_status"] = "DONE"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    capsys.readouterr()
    gen._summary(runs_dir)
    out = capsys.readouterr().out
    assert "reviews filled 8" in out
    assert "pass 4" in out
    assert "item_1 4/4" in out


# ---------------------------------------------------------------- real floors
def test_the_two_sources_together_meet_the_f3_floor(gen, demo_db):
    """15 to 20 samples per role from synthetic and real sessions.

    One real database holds as many distinct profiles as its users have
    histories, so the floor is checked on the two sources together, which is
    what the task asks for.
    """
    synthetic = gen._load_synthetic_corpus()
    real = gen._load_real_corpus(str(demo_db))
    for role in gen.ROLES:
        embedder = gen.FakeEmbedder(dim=64) if role == "advisor" else None
        combined = len(gen.build_plan(role, synthetic, embedder=embedder)) + len(
            gen.build_plan(role, real, embedder=embedder)
        )
        assert combined >= 15, (role, combined)
        # The real source alone still has to be usable, not one sample.
        assert len(gen.build_plan(role, real, embedder=embedder)) >= 12, role


def test_the_recorded_input_is_exactly_what_the_model_was_sent(gen, runs_dir):
    """A reviewer must see what the role sent, not the plan's idea of it."""
    for role in ("elicitation", "advisor", "describer"):
        client = FakeChatClient([gen.OfflineReplies()], cycle=True)
        assert (
            gen.run_invocation(
                role=role,
                source="synthetic",
                client=client,
                batch_size=1,
                delay=0,
                runs_dir=runs_dir,
            )
            == 0
        )
        run_dir = [
            path
            for path in sorted(runs_dir.iterdir())
            if path.is_dir()
            and json.loads((path / "manifest.json").read_text(encoding="utf-8"))["role"]
            == role
        ][-1]
        rows = samples_of(run_dir)
        sent = json.loads(client.calls[0]["messages"][1]["content"])
        assert rows[0]["input"] == sent, role


def test_an_elicitation_input_carries_coverage_not_scores(gen, runs_dir):
    """The role sends trait coverage only; the record must not claim more."""
    assert fake(gen, batch_size=4, runs_dir=runs_dir) == 0
    rows = samples_of(only_run_dir(runs_dir))
    question = next(row for row in rows if row["kind"] == "question")
    assert question["input"]["mode"] == "next_turn"
    summary = question["input"]["profile_summary"]
    assert summary, "the profile switch is on by default"
    for area in summary.values():
        assert set(area) == {"status", "decisions_seen"}


def test_the_bare_command_skips_the_real_source_without_a_database(
    gen, runs_dir, monkeypatch, capsys
):
    """`--role all --source all` is the default; it must not fail without --db."""
    monkeypatch.setattr(gen, "RUNS_DIR", runs_dir)
    code = gen.main(["--fake", "--batch-size", "1", "--delay", "0"])
    captured = capsys.readouterr()
    assert code == 0
    assert "real source is skipped" in captured.err
    manifests = [
        json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        for path in runs_dir.iterdir()
        if path.is_dir()
    ]
    assert {item["source"] for item in manifests} == {"synthetic"}


def test_sheet_kind_treats_a_ready_turn_as_a_ready_signal(gen):
    assert (
        gen._sheet_kind({"kind": "question", "output": {"ready": True, "question": None}})
        == "ready"
    )
    assert (
        gen._sheet_kind({"kind": "question", "output": {"ready": False, "question": "x"}})
        == "question"
    )
    assert gen._sheet_kind({"kind": "advice", "output": {"ready": True}}) == "advice"
