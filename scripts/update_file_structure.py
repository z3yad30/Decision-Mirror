import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".venv", ".git", "__pycache__", ".pytest_cache", ".env"}
COLLAPSED = {"node_modules", "dist", ".vite"}
PURPOSES = {
    ".vscode": "Workspace editor settings",
    "data": "Gold, raw, and processed datasets",
    "docs": "Project documentation and source archives",
    "evaluation": "Evaluation outputs and results",
    "experiments": "Experimental and legacy implementations",
    "prompts": "Versioned model prompts",
    "schemas": "Data contracts and validation schemas",
    "scripts": "Project maintenance utilities",
    "src": "Decision Mirror application source",
    "tests": "Automated test suite",
}


def visible_paths(root: Path) -> set[Path] | None:
    """The paths git would keep: tracked, plus untracked and not ignored.

    The tree is a map of the repository, so a file git ignores - the untracked
    `.env` that holds a key, a local database - does not belong in it. Returns
    None outside a git checkout, where the walk falls back to EXCLUDED.
    """
    try:
        result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return {root / line for line in result.stdout.splitlines() if line.strip()}


def _kept(entry: Path, visible: set[Path] | None) -> bool:
    if visible is None:
        return True
    if entry in visible:
        return True
    return any(entry in path.parents for path in visible)


def render_tree(
    path: Path, prefix: str = "", visible: set[Path] | None = None
) -> list[str]:
    entries = sorted(
        (
            entry
            for entry in path.iterdir()
            if entry.name not in EXCLUDED
            and not entry.name.endswith(".egg-info")
            and _kept(entry, visible)
        ),
        key=lambda entry: (not entry.is_dir(), entry.name.casefold()),
    )
    lines = []
    for index, entry in enumerate(entries):
        is_last = index == len(entries) - 1
        connector = "`-- " if is_last else "|-- "
        name = entry.name + ("/" if entry.is_dir() else "")
        if path == ROOT and entry.is_dir():
            purpose = PURPOSES.get(entry.name)
            if purpose:
                name += f"  # {purpose}"
        lines.append(prefix + connector + name)
        if entry.is_dir() and entry.name not in COLLAPSED:
            child_prefix = prefix + ("    " if is_last else "|   ")
            lines.extend(render_tree(entry, child_prefix, visible))
    return lines


def main() -> None:
    output = "Decision-Mirror/\n" + "\n".join(render_tree(ROOT, visible=visible_paths(ROOT))) + "\n"
    (ROOT / "file_structure.txt").write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
