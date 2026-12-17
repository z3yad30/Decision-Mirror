"""D5: the latency harness itself, run against stubs so no test calls the model."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_latency.py"
ROLES = {
    "elicitation.next_turn",
    "elicitation.consolidate",
    "advisor.advise",
    "extraction.decision",
}


@pytest.fixture(scope="module")
def harness():
    spec = importlib.util.spec_from_file_location("measure_latency_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # Dataclasses resolve their annotations through sys.modules, so register it.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def no_dotenv(harness, monkeypatch):
    """Never read the developer's real .env while testing the harness."""
    monkeypatch.setattr(harness, "load_dotenv", lambda *args, **kwargs: None)


def test_percentile_uses_nearest_rank(harness):
    values = [10.0, 20.0, 30.0, 40.0]
    assert harness._percentile(values, 0.50) == 20.0
    assert harness._percentile(values, 0.95) == 40.0
    assert harness._percentile([7.0], 0.95) == 7.0


def test_summary_reports_the_usual_columns(harness):
    summary = harness._summary([100.0, 200.0, 300.0, 400.0])
    assert summary == {
        "count": 4,
        "min_ms": 100.0,
        "p50_ms": 200.0,
        "p95_ms": 400.0,
        "max_ms": 400.0,
        "mean_ms": 250.0,
    }
    assert harness._summary([]) == {}


def test_a_dry_run_is_marked_and_never_touches_the_measured_report(
    harness, tmp_path, capsys
):
    measured_path = tmp_path / "latency_table.md"

    assert (
        harness.main(["--dry-run", "--runs", "2", "--out", str(measured_path)]) == 0
    )

    dry_markdown = tmp_path / "latency_table-dry-run.md"
    dry_json = tmp_path / "latency_table-dry-run.json"
    assert dry_markdown.exists() and dry_json.exists()
    assert not measured_path.exists()
    text = dry_markdown.read_text(encoding="utf-8")
    assert "DRY RUN" in text
    assert "Do not cite them" in text
    for role in ROLES:
        assert f"`{role}`" in text
    data = json.loads(dry_json.read_text(encoding="utf-8"))
    assert data["measured"] is False
    assert data["runs"] == 2
    assert set(data["roles"]) == ROLES
    assert all(role["ok"] == 2 for role in data["roles"].values())
    assert "Wrote" in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: canned dry-run reply is the ranked advice shape")
def test_a_dry_run_shows_what_a_retry_costs(harness, tmp_path):
    out = tmp_path / "report.md"

    assert (
        harness.main(
            ["--dry-run", "--runs", "1", "--simulate-rate-limit", "--out", str(out)]
        )
        == 0
    )

    data = json.loads((tmp_path / "report-dry-run.json").read_text(encoding="utf-8"))
    assert data["simulated_rate_limit"] is True
    assert all(role["retries"] == 1 for role in data["roles"].values())


def test_no_key_is_a_clear_message_and_no_report(harness, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    out = tmp_path / "report.md"

    assert harness.main(["--out", str(out)]) == 2

    assert "GROQ_API_KEY" in capsys.readouterr().err
    assert not out.exists()


def test_runs_must_be_positive(harness):
    with pytest.raises(SystemExit):
        harness.main(["--dry-run", "--runs", "0"])


def test_a_failed_role_is_reported_separately(harness):
    class Boom:
        def complete(self, messages, *, temperature=None, max_tokens=None):
            raise ValueError("unusable reply")

    result = harness.RoleResult("advisor.advise")
    result.samples = [
        harness.Sample(role="advisor.advise", ok=False, ms=5.0, error_type="ValueError")
    ]
    text = harness.render_report(
        [result],
        model="test-model",
        policy=harness.DEFAULT_POLICY,
        runs=1,
        dry_run=False,
        simulate_rate_limit=False,
        measured_at="2026-12-12 00:00 UTC",
        python_version="3.11.0",
    )
    assert "`advisor.advise` | 0 | 1 | n/a" in text
    assert "| `advisor.advise` | `ValueError` | 1 |" in text
    assert "Measured against the real model" in text


def test_a_measured_run_fills_the_block_and_keeps_the_document(
    harness, tmp_path, monkeypatch
):
    monkeypatch.setenv("GROQ_API_KEY", "not-used-in-this-test")

    def fake_measure(**kwargs):
        results = []
        for spec in harness.ROLES:
            result = harness.RoleResult(spec.name)
            result.samples.append(harness.Sample(role=spec.name, ok=True, ms=1234.5))
            results.append(result)
        return results

    monkeypatch.setattr(harness, "measure", fake_measure)
    out = tmp_path / "latency_table.md"
    out.write_text(
        "# D5\n\nintro\n\n"
        f"{harness.TABLE_START}\nplaceholder\n{harness.TABLE_END}\n\n"
        "## What was added\n\nkeep me\n",
        encoding="utf-8",
    )

    assert harness.main(["--runs", "1", "--out", str(out)]) == 0

    text = out.read_text(encoding="utf-8")
    assert "Measured against the real model" in text
    assert "placeholder" not in text
    assert "## What was added" in text and "keep me" in text
    assert "| `elicitation.next_turn` | 1 | 0 | 1234.5" in text
    data = json.loads((tmp_path / "latency_table.json").read_text(encoding="utf-8"))
    assert data["measured"] is True
    assert data["roles"]["advisor.advise"]["summary"]["p50_ms"] == 1234.5
