"""Read a cloned repo's own commit history, for explain_why.

Returns only what git says. Every "can't tell" case is a reason string
rather than a guess, because the agent cites these commits out loud.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

MAX_COMMITS = 4
_TIMEOUT_S = 5
_FIELD, _RECORD = "\x1f", "\x1e"


def _git(repo_root: str, *args: str) -> str:
    result = subprocess.run(
        ["git", "--literal-pathspecs", "-C", repo_root, *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT_S,
        check=True,
        # Never go to the network or wait for a password mid-answer.
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout


def _resolve_path(repo_root: str, path: str) -> str | None:
    """The tracked file `path` means, or None if that is not exactly one file."""
    wanted = path.replace("\\", "/").lstrip("/")
    tracked = _git(repo_root, "ls-files", "-z").split("\0")
    if wanted in tracked:
        return wanted
    matches = [t for t in tracked if t.endswith(f"/{wanted}")]
    return matches[0] if len(matches) == 1 else None


def commits_touching(repo_root: str | None, path: str) -> tuple[list[dict], str | None]:
    """The commits that changed `path`: the newest few, plus the oldest known.

    Returns (commits, problem). `problem` says why there are none.
    """
    # .git must be in this exact folder. Git otherwise searches the parents,
    # and a repo stored inside Photon's own checkout would get Photon's history.
    if not repo_root or not (Path(repo_root) / ".git").exists():
        return [], "this repo has no commit history to read"
    try:
        file_path = _resolve_path(repo_root, path)
        if file_path is None:
            return [], f"could not match '{path}' to one file in the commit history"
        log = _git(
            repo_root, "log", f"--format=%H{_FIELD}%an{_FIELD}%as{_FIELD}%B{_RECORD}", "--", file_path
        )
        shallow = Path(_git(repo_root, "rev-parse", "--absolute-git-dir").strip()) / "shallow"
        # Where a partial history is cut off, git reports that commit as having
        # created every file. It didn't, so it is not evidence.
        cut_off = set(shallow.read_text().split()) if shallow.exists() else set()
    except (OSError, subprocess.SubprocessError):
        return [], "the commit history could not be read"

    commits = []
    for record in log.split(_RECORD):
        if not record.strip():
            continue
        commit_hash, author, date, message = record.strip().split(_FIELD, 3)
        if commit_hash not in cut_off:
            commits.append(
                {"hash": commit_hash, "author": author, "date": date, "message": message.strip(), "path": file_path}
            )
    if not commits:
        return [], f"no commits found for '{file_path}' in the downloaded history"
    if len(commits) > MAX_COMMITS:
        commits = commits[: MAX_COMMITS - 1] + commits[-1:]
    return commits, None
