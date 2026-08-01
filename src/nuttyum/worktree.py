"""Git worktree management for Nuttyum jobs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def _run_git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
    )


def base_branch(root: Path) -> str:
    for name in ("main", "master"):
        try:
            _run_git(["rev-parse", "--verify", name], root)
            return name
        except subprocess.CalledProcessError:
            continue
    raise RuntimeError("No 'main' or 'master' branch. Run an initial commit first.")


def ensure_initial_commit(root: Path) -> None:
    try:
        base_branch(root)
        return
    except RuntimeError:
        pass
    try:
        _run_git(["checkout", "-b", "main"], root, check=False)
    except subprocess.CalledProcessError:
        pass
    _run_git(["add", "-A"], root)
    _run_git(["commit", "-m", "initial"], root, check=False)


def create_worktree(root: Path, worktrees_dir: Path, job_id: str) -> Path:
    worktree = worktrees_dir / job_id
    if worktree.exists():
        try:
            shutil.rmtree(worktree)
        except Exception:
            pass
    worktree.parent.mkdir(parents=True, exist_ok=True)

    base = base_branch(root)
    branch = f"nuttyum/{job_id}"

    _run_git(["branch", "-D", branch], root, check=False)
    _run_git(["worktree", "prune"], root, check=False)

    result = _run_git(
        ["worktree", "add", "-b", branch, str(worktree), base], root, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"git worktree failed: {result.stderr}")
    return worktree


def remove_worktree(root: Path, job_id: str, worktree: Path) -> str:
    """Remove a worktree and its branch. Returns a status message."""
    msgs: list[str] = []
    r = _run_git(["worktree", "remove", "--force", str(worktree)], root, check=False)
    if r.returncode != 0:
        msgs.append(f"worktree remove: {r.stderr.strip()}")
        if worktree.exists():
            try:
                shutil.rmtree(worktree)
            except Exception as exc:
                msgs.append(f"rmtree: {exc}")
    _run_git(["worktree", "prune"], root, check=False)
    branch = f"nuttyum/{job_id}"
    r = _run_git(["branch", "-D", branch], root, check=False)
    if r.returncode != 0:
        msgs.append(f"branch delete: {r.stderr.strip()}")
    return "; ".join(msgs) if msgs else "removed"


def commit_worktree(worktree: Path, message: str = "Nuttyum auto-commit") -> str:
    """Stage and commit pending changes inside a worktree. Returns git output."""
    _run_git(["add", "-A"], worktree, check=False)
    r = _run_git(["commit", "-m", message], worktree, check=False)
    if r.returncode != 0 and "nothing to commit" not in (r.stdout + r.stderr):
        return r.stderr.strip() or r.stdout.strip()
    return r.stdout.strip() or "nothing to commit"


def merge_branch(root: Path, job_id: str, target_branch: str = "main") -> dict:
    """Merge ``nuttyum/<job_id>`` into ``target_branch``. Returns a result dict."""
    branch = f"nuttyum/{job_id}"
    checkout = _run_git(["checkout", target_branch], root, check=False)
    if checkout.returncode != 0:
        return {"ok": False, "error": f"checkout {target_branch}: {checkout.stderr.strip()}"}
    merge = _run_git(["merge", "--no-ff", branch, "-m", f"Merge Nuttyum job {job_id}"], root, check=False)
    if merge.returncode != 0:
        # detect conflict
        status = _run_git(["status", "--porcelain"], root, check=False)
        return {
            "ok": False,
            "error": merge.stderr.strip() or merge.stdout.strip(),
            "conflict": bool(status.stdout.strip()),
            "status": status.stdout.strip(),
        }
    return {"ok": True, "output": merge.stdout.strip()}
