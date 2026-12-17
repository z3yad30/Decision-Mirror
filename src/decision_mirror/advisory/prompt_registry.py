"""Prompt registry for the three advisory roles (C2).

Each role (elicitation, advisor, describer) has its own folder under
``prompts/`` with a ``registry.json`` in the same shape as Task 4's
``prompts/extraction/registry.json``. The loader returns the prompt text, its
real SHA-256 and its metadata, and refuses a frozen prompt whose file no longer
matches the registered hash.

The loader only reads static prompt files. It takes no user data and returns
none, so it cannot mix one user's data into a role's prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

ROLES = ("elicitation", "advisor", "describer", "ranker")
STATUSES = ("draft", "frozen")
PROMPTS_ROOT = Path(__file__).resolve().parents[3] / "prompts"

_REQUIRED_ENTRY_FIELDS = ("version", "file", "sha256", "status")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class PromptRegistryError(Exception):
    """Base class for every prompt registry problem."""


class UnknownRoleError(PromptRegistryError, ValueError):
    """The requested role is not one of the supported roles."""


class RegistryError(PromptRegistryError, ValueError):
    """A registry is missing, unreadable, malformed or inconsistent."""


class PromptFileError(PromptRegistryError, FileNotFoundError):
    """A registered prompt file is missing or cannot be read as UTF-8."""


class PromptHashMismatchError(PromptRegistryError, RuntimeError):
    """A frozen prompt's file no longer matches its registered SHA-256."""


class PromptPlaceholderError(PromptRegistryError, RuntimeError):
    """The prompt is still a placeholder and its owner has not written it."""


@dataclass(frozen=True)
class LoadedPrompt:
    role: str
    version: str
    status: str
    text: str
    sha256: str  # calculated from the file, never copied from the registry
    registered_sha256: str
    path: Path
    placeholder: bool

    @property
    def matches_registry(self) -> bool:
        return self.sha256 == self.registered_sha256


def _check_role(role: str) -> None:
    if role not in ROLES:
        raise UnknownRoleError(
            f"unknown prompt role: {role!r} (expected one of {', '.join(ROLES)})"
        )


def _role_dir(role: str, prompts_root: Path | None) -> Path:
    _check_role(role)
    return (prompts_root if prompts_root is not None else PROMPTS_ROOT) / role


def _read_registry(role: str, role_dir: Path) -> list[dict[str, Any]]:
    registry_path = role_dir / "registry.json"
    try:
        raw = registry_path.read_bytes()
    except FileNotFoundError as exc:
        raise RegistryError(f"missing registry file for {role}: {registry_path}") from exc
    try:
        registry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError(f"invalid registry JSON for {role}: {registry_path}") from exc

    if not isinstance(registry, dict):
        raise RegistryError(f"registry for {role} must be a JSON object")
    if registry.get("role") != role:
        raise RegistryError(
            f"registry in {role} folder declares role {registry.get('role')!r}"
        )
    entries = registry.get("prompts")
    if not isinstance(entries, list) or not entries:
        raise RegistryError(f"registry for {role} has no prompts list")

    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RegistryError(f"registry for {role} has a non-object prompt entry")
        missing = [name for name in _REQUIRED_ENTRY_FIELDS if name not in entry]
        if missing:
            raise RegistryError(
                f"registry for {role} entry is missing: {', '.join(missing)}"
            )
        for name in _REQUIRED_ENTRY_FIELDS:
            if not isinstance(entry[name], str) or not entry[name]:
                raise RegistryError(
                    f"registry for {role}: {name!r} must be a non-empty string"
                )
        if entry["status"] not in STATUSES:
            raise RegistryError(
                f"registry for {role} version {entry['version']}: invalid status "
                f"{entry['status']!r} (expected draft or frozen)"
            )
        if not _SHA256_PATTERN.match(entry["sha256"]):
            raise RegistryError(
                f"registry for {role} version {entry['version']}: sha256 must be "
                "64 lowercase hex characters"
            )
        if entry["version"] in seen:
            raise RegistryError(
                f"registry for {role} lists version {entry['version']} twice"
            )
        seen.add(entry["version"])
    return entries


def _select_entry(
    role: str, entries: list[dict[str, Any]], version: str | None
) -> dict[str, Any]:
    if version is None:
        return entries[-1]  # the last registered version
    for entry in entries:
        if entry["version"] == version:
            return entry
    raise RegistryError(f"unknown {role} prompt version: {version}")


def _prompt_path(role: str, role_dir: Path, entry: dict[str, Any]) -> Path:
    file_name = entry["file"]
    if (
        PurePosixPath(file_name).is_absolute()
        or PureWindowsPath(file_name).is_absolute()
        or ".." in PurePosixPath(file_name.replace("\\", "/")).parts
    ):
        raise RegistryError(
            f"{role} prompt file {file_name!r} must stay inside the {role} folder"
        )
    return role_dir / file_name


def load_prompt(
    role: str,
    version: str | None = None,
    *,
    allow_placeholder: bool = False,
    prompts_root: Path | None = None,
) -> LoadedPrompt:
    """Load a role's prompt, verify it, and return text, hash and metadata.

    ``version=None`` loads the last version listed in the role's registry.
    A frozen prompt whose file hash differs from the registry raises
    ``PromptHashMismatchError``. A draft may differ; its real hash is returned
    and ``matches_registry`` says whether the registry is up to date.
    A prompt marked ``"placeholder": true`` is refused unless
    ``allow_placeholder=True``, so an unwritten prompt is never used by mistake.
    """
    role_dir = _role_dir(role, prompts_root)
    entries = _read_registry(role, role_dir)
    entry = _select_entry(role, entries, version)

    path = _prompt_path(role, role_dir, entry)
    try:
        prompt_bytes = path.read_bytes()
    except FileNotFoundError as exc:
        raise PromptFileError(f"missing {role} prompt file: {path}") from exc
    try:
        text = prompt_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PromptFileError(f"{role} prompt file is not valid UTF-8: {path}") from exc

    sha256 = hashlib.sha256(prompt_bytes).hexdigest()
    if entry["status"] == "frozen" and sha256 != entry["sha256"]:
        raise PromptHashMismatchError(
            f"SHA-256 mismatch for frozen {role} prompt {entry['version']}"
        )

    placeholder = entry.get("placeholder") is True
    if placeholder and not allow_placeholder:
        raise PromptPlaceholderError(
            f"{role} prompt {entry['version']} is a placeholder; its owner must "
            "write the real prompt first"
        )

    return LoadedPrompt(
        role=role,
        version=entry["version"],
        status=entry["status"],
        text=text,
        sha256=sha256,
        registered_sha256=entry["sha256"],
        path=path,
        placeholder=placeholder,
    )


def sync_draft_hash(
    role: str,
    version: str | None = None,
    *,
    prompts_root: Path | None = None,
) -> str:
    """Record a draft prompt's current file hash in its registry.

    Only drafts can be re-hashed. A frozen prompt is never updated, so a
    changed frozen prompt stays detectable. Returns the new hash.
    """
    role_dir = _role_dir(role, prompts_root)
    entries = _read_registry(role, role_dir)
    entry = _select_entry(role, entries, version)
    if entry["status"] != "draft":
        raise PromptRegistryError(
            f"{role} prompt {entry['version']} is {entry['status']}; "
            "only draft prompts can be re-hashed"
        )

    path = _prompt_path(role, role_dir, entry)
    try:
        new_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError as exc:
        raise PromptFileError(f"missing {role} prompt file: {path}") from exc

    registry_path = role_dir / "registry.json"
    registry = json.loads(registry_path.read_bytes().decode("utf-8"))
    for item in registry["prompts"]:
        if item["version"] == entry["version"]:
            item["sha256"] = new_sha256
    registry_path.write_bytes(
        (json.dumps(registry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    return new_sha256
