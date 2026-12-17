import hashlib
import inspect
import json
from pathlib import Path

import pytest

from decision_mirror.advisory import prompt_registry as registry
from decision_mirror.advisory.prompt_registry import (
    PromptFileError,
    PromptHashMismatchError,
    PromptPlaceholderError,
    PromptRegistryError,
    RegistryError,
    UnknownRoleError,
    load_prompt,
    sync_draft_hash,
)

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("elicitation", "advisor", "describer", "ranker")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_role(
    root: Path,
    role: str,
    text: str = "prompt text",
    status: str = "draft",
    registered_sha: str | None = None,
    placeholder: bool | None = None,
    version: str = "v0.1",
    file_name: str = "v0.1.md",
) -> Path:
    role_dir = root / role
    role_dir.mkdir(parents=True, exist_ok=True)
    (role_dir / file_name).write_bytes(text.encode("utf-8"))
    entry = {
        "version": version,
        "file": file_name,
        "sha256": registered_sha or sha(text),
        "status": status,
    }
    if placeholder is not None:
        entry["placeholder"] = placeholder
    (role_dir / "registry.json").write_text(
        json.dumps({"role": role, "prompts": [entry]}), encoding="utf-8"
    )
    return role_dir


def write_registry(role_dir: Path, data) -> None:
    (role_dir / "registry.json").write_text(json.dumps(data), encoding="utf-8")


# Test 1: loading ---------------------------------------------------------


def test_loads_valid_prompt_for_each_role(tmp_path):
    for role in ROLES:
        make_role(tmp_path, role, text=f"{role} prompt text")

    for role in ROLES:
        loaded = load_prompt(role, prompts_root=tmp_path)
        assert loaded.role == role
        assert loaded.version == "v0.1"
        assert loaded.text == (tmp_path / role / "v0.1.md").read_bytes().decode("utf-8")


# Test 2: hash --------------------------------------------------------------


def test_sha256_matches_independent_calculation(tmp_path):
    text = "Ask one open question.\nنص عربي للتجربة\n"
    make_role(tmp_path, "elicitation", text=text)

    loaded = load_prompt("elicitation", prompts_root=tmp_path)

    assert loaded.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert loaded.sha256 == loaded.registered_sha256
    assert loaded.matches_registry


def test_hash_changes_when_content_changes(tmp_path):
    make_role(tmp_path, "advisor", text="first")
    first = load_prompt("advisor", prompts_root=tmp_path).sha256
    (tmp_path / "advisor" / "v0.1.md").write_bytes(b"second")
    second = load_prompt("advisor", prompts_root=tmp_path).sha256
    assert first != second


# Test 3: draft ---------------------------------------------------------------


def test_draft_prompt_loads(tmp_path):
    make_role(tmp_path, "describer", status="draft")
    loaded = load_prompt("describer", prompts_root=tmp_path)
    assert loaded.status == "draft"


def test_edited_draft_still_loads_and_reports_real_hash(tmp_path):
    role_dir = make_role(tmp_path, "describer", text="original", status="draft")
    (role_dir / "v0.1.md").write_bytes(b"edited while still a draft")

    loaded = load_prompt("describer", prompts_root=tmp_path)

    assert loaded.text == "edited while still a draft"
    assert loaded.sha256 == sha("edited while still a draft")
    assert loaded.registered_sha256 == sha("original")
    assert not loaded.matches_registry


# Test 4: frozen ----------------------------------------------------------------


def test_frozen_prompt_loads_when_hash_matches(tmp_path):
    make_role(tmp_path, "advisor", status="frozen")
    loaded = load_prompt("advisor", prompts_root=tmp_path)
    assert loaded.status == "frozen"
    assert loaded.matches_registry


# Test 5: frozen edit detection ---------------------------------------------------


def test_frozen_prompt_edit_is_detected(tmp_path):
    role_dir = make_role(tmp_path, "advisor", text="original", status="frozen")
    registered = sha("original")

    (role_dir / "v0.1.md").write_bytes(b"changed after freezing")

    with pytest.raises(PromptHashMismatchError, match="SHA-256 mismatch"):
        load_prompt("advisor", prompts_root=tmp_path)

    # The registry is not silently updated to match the edit.
    stored = json.loads((role_dir / "registry.json").read_text(encoding="utf-8"))
    assert stored["prompts"][0]["sha256"] == registered


def test_frozen_mismatch_is_a_runtime_error_like_task4(tmp_path):
    role_dir = make_role(tmp_path, "advisor", text="original", status="frozen")
    (role_dir / "v0.1.md").write_bytes(b"changed")
    with pytest.raises(RuntimeError):
        load_prompt("advisor", prompts_root=tmp_path)


# Test 6: role isolation --------------------------------------------------------------


def test_each_role_gets_only_its_own_prompt(tmp_path):
    for role in ROLES:
        make_role(tmp_path, role, text=f"ONLY-{role.upper()}")

    for role in ROLES:
        loaded = load_prompt(role, prompts_root=tmp_path)
        assert loaded.text == f"ONLY-{role.upper()}"
        for other in ROLES:
            if other != role:
                assert f"ONLY-{other.upper()}" not in loaded.text


def test_loading_a_role_does_not_read_other_roles(tmp_path, monkeypatch):
    for role in ROLES:
        make_role(tmp_path, role, text=f"{role} text")

    read_paths = []
    original = Path.read_bytes

    def tracking_read_bytes(self):
        read_paths.append(self)
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", tracking_read_bytes)
    load_prompt("elicitation", prompts_root=tmp_path)

    assert read_paths
    for path in read_paths:
        assert "elicitation" in path.parts
        assert "advisor" not in path.parts
        assert "describer" not in path.parts


def test_registry_cannot_point_at_another_roles_prompt(tmp_path):
    make_role(tmp_path, "advisor", text="advisor-only text")
    describer_dir = make_role(tmp_path, "describer")
    write_registry(
        describer_dir,
        {
            "role": "describer",
            "prompts": [
                {
                    "version": "v0.1",
                    "file": "../advisor/v0.1.md",
                    "sha256": sha("advisor-only text"),
                    "status": "draft",
                }
            ],
        },
    )

    with pytest.raises(RegistryError, match="inside"):
        load_prompt("describer", prompts_root=tmp_path)


def test_registry_must_declare_its_own_role(tmp_path):
    advisor_dir = make_role(tmp_path, "advisor")
    stored = json.loads((advisor_dir / "registry.json").read_text(encoding="utf-8"))
    stored["role"] = "describer"
    write_registry(advisor_dir, stored)

    with pytest.raises(RegistryError, match="declares role"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_loader_takes_no_user_data():
    # The registry only reads static prompt files. It has no parameter through
    # which user data could enter, and it returns no user data. Keeping one
    # user's data out of another role's call is enforced in the role modules
    # (C4 to C6) and the services layer, not here.
    for func in (load_prompt, sync_draft_hash):
        names = set(inspect.signature(func).parameters)
        assert names <= {
            "role",
            "version",
            "allow_placeholder",
            "prompts_root",
        }
        assert not any("user" in name for name in names)


# Test 7: invalid role ------------------------------------------------------------------


def test_unknown_role_raises_clear_error(tmp_path):
    with pytest.raises(UnknownRoleError, match="unknown prompt role"):
        load_prompt("extraction", prompts_root=tmp_path)
    with pytest.raises(UnknownRoleError):
        load_prompt("../advisor", prompts_root=tmp_path)
    with pytest.raises(ValueError):
        load_prompt("", prompts_root=tmp_path)


# Test 8: missing or invalid files --------------------------------------------------------


def test_missing_registry_file(tmp_path):
    (tmp_path / "advisor").mkdir()
    with pytest.raises(RegistryError, match="missing registry file"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_invalid_registry_json(tmp_path):
    role_dir = make_role(tmp_path, "advisor")
    (role_dir / "registry.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistryError, match="invalid registry JSON"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_missing_prompt_file(tmp_path):
    role_dir = make_role(tmp_path, "advisor")
    (role_dir / "v0.1.md").unlink()
    with pytest.raises(PromptFileError, match="missing advisor prompt file"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_missing_registry_metadata(tmp_path):
    role_dir = make_role(tmp_path, "advisor")
    write_registry(
        role_dir,
        {"role": "advisor", "prompts": [{"version": "v0.1", "file": "v0.1.md"}]},
    )
    with pytest.raises(RegistryError, match="missing: sha256, status"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_empty_or_missing_prompts_list(tmp_path):
    role_dir = make_role(tmp_path, "advisor")
    write_registry(role_dir, {"role": "advisor", "prompts": []})
    with pytest.raises(RegistryError, match="no prompts list"):
        load_prompt("advisor", prompts_root=tmp_path)
    write_registry(role_dir, {"role": "advisor"})
    with pytest.raises(RegistryError, match="no prompts list"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_invalid_status_is_rejected(tmp_path):
    for bad in ("legacy", "final", "Draft", ""):
        make_role(tmp_path, "advisor", status=bad)
        with pytest.raises(RegistryError):
            load_prompt("advisor", prompts_root=tmp_path)


def test_malformed_sha256_is_rejected(tmp_path):
    make_role(tmp_path, "advisor", registered_sha="abc123")
    with pytest.raises(RegistryError, match="64 lowercase hex"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_unknown_version_and_duplicate_version(tmp_path):
    role_dir = make_role(tmp_path, "advisor")
    with pytest.raises(RegistryError, match="unknown advisor prompt version"):
        load_prompt("advisor", "v9.9", prompts_root=tmp_path)

    entry = json.loads((role_dir / "registry.json").read_text(encoding="utf-8"))[
        "prompts"
    ][0]
    write_registry(role_dir, {"role": "advisor", "prompts": [entry, dict(entry)]})
    with pytest.raises(RegistryError, match="twice"):
        load_prompt("advisor", prompts_root=tmp_path)


def test_version_none_loads_last_registered_version(tmp_path):
    role_dir = make_role(tmp_path, "advisor", text="old", file_name="v0.1.md")
    (role_dir / "v0.2.md").write_bytes(b"new")
    first = json.loads((role_dir / "registry.json").read_text(encoding="utf-8"))[
        "prompts"
    ][0]
    second = {**first, "version": "v0.2", "file": "v0.2.md", "sha256": sha("new")}
    write_registry(role_dir, {"role": "advisor", "prompts": [first, second]})

    assert load_prompt("advisor", prompts_root=tmp_path).text == "new"
    assert load_prompt("advisor", "v0.1", prompts_root=tmp_path).text == "old"


# Placeholders ------------------------------------------------------------------------------


def test_placeholder_prompt_is_refused_unless_allowed(tmp_path):
    make_role(tmp_path, "advisor", placeholder=True)

    with pytest.raises(PromptPlaceholderError, match="placeholder"):
        load_prompt("advisor", prompts_root=tmp_path)

    loaded = load_prompt("advisor", allow_placeholder=True, prompts_root=tmp_path)
    assert loaded.placeholder


def test_non_placeholder_prompt_loads_normally(tmp_path):
    make_role(tmp_path, "advisor", placeholder=False)
    assert not load_prompt("advisor", prompts_root=tmp_path).placeholder


# sync_draft_hash -----------------------------------------------------------------------------


def test_sync_draft_hash_updates_registry(tmp_path):
    role_dir = make_role(tmp_path, "advisor", text="original", status="draft")
    (role_dir / "v0.1.md").write_bytes(b"rewritten")

    new_hash = sync_draft_hash("advisor", prompts_root=tmp_path)

    assert new_hash == sha("rewritten")
    assert load_prompt("advisor", prompts_root=tmp_path).matches_registry


def test_sync_draft_hash_refuses_frozen_prompts(tmp_path):
    role_dir = make_role(tmp_path, "advisor", text="original", status="frozen")
    (role_dir / "v0.1.md").write_bytes(b"changed")

    with pytest.raises(PromptRegistryError, match="only draft"):
        sync_draft_hash("advisor", prompts_root=tmp_path)

    stored = json.loads((role_dir / "registry.json").read_text(encoding="utf-8"))
    assert stored["prompts"][0]["sha256"] == sha("original")


# The real registries in the repository ----------------------------------------------------------


def test_real_registries_exist_and_are_all_draft():
    for role in ROLES:
        role_dir = ROOT / "prompts" / role
        for name in ("registry.json", "v0.1.md", "CHANGELOG.md"):
            assert (role_dir / name).is_file(), f"{role}/{name} is missing"

        stored = json.loads((role_dir / "registry.json").read_text(encoding="utf-8"))
        assert stored["role"] == role
        statuses = [entry["status"] for entry in stored["prompts"]]
        assert statuses, role
        assert set(statuses) == {"draft"}, role


def test_real_registry_hashes_match_the_files():
    for role in ROLES:
        loaded = load_prompt(role, allow_placeholder=True)
        assert loaded.status == "draft"
        assert loaded.matches_registry, f"{role} registry hash is out of date"
        assert loaded.sha256 == hashlib.sha256(loaded.path.read_bytes()).hexdigest()


def test_unwritten_real_prompts_are_placeholders_until_written():
    # Roles whose prompt text has not been written yet are still placeholders.
    # Once a role's prompt is written, its registry entry sets
    # "placeholder": false and it loads normally.
    for role in ROLES:
        stored = json.loads(
            (ROOT / "prompts" / role / "registry.json").read_text(encoding="utf-8")
        )
        flagged = stored["prompts"][-1].get("placeholder") is True
        if flagged:
            with pytest.raises(PromptPlaceholderError):
                load_prompt(role)
            assert load_prompt(role, allow_placeholder=True).placeholder
        else:
            assert not load_prompt(role).placeholder


def test_no_role_prompt_is_frozen_in_c2():
    for role in ROLES:
        assert load_prompt(role, allow_placeholder=True).status != "frozen"


def test_module_lists_the_roles_and_two_statuses():
    assert registry.ROLES == ROLES
    assert registry.STATUSES == ("draft", "frozen")
