"""Short-lived detached worktrees. Materialize only Cogbot's filtered snapshot."""
from contextlib import contextmanager
from copy import copy
import os
from pathlib import Path
import tempfile
import threading

from . import changes, runner
from .index import RepoIndex


@contextmanager
def isolated(work):
    child = copy(work)
    child.lock, child._index, child.edits = threading.RLock(), RepoIndex(), work.edits.copy()
    child.moves = work.moves.copy()
    child._index.catalog.folder = work._index.catalog.folder
    revision = changes.revision(work)
    if not revision or not revision[1]:
        yield child
        return
    with tempfile.TemporaryDirectory(prefix="cogbot-task-") as tmp:
        root = Path(tmp).resolve() / "project"
        if root.is_relative_to(work.root):
            raise ValueError("Choose a temporary directory outside the project.")
        # No checkout filters, hooks, submodules or auto-created branches. Include dirty
        # tracked files exactly as observed, excluding secrets, links and binaries.
        git = ("-c", "core.hooksPath=" + str(root.parent / "empty-hooks"), "worktree")
        changes.git(work, *git, "add", "--detach", "--no-checkout", str(root), revision[1])
        try:
            child.root = root
            changes.git(child, "-c", "core.hooksPath=" + str(root.parent / "empty-hooks"),
                        "read-tree", "HEAD")
            runner.snapshot(child, root)
            for name in child.files():
                if os.name != "nt" and os.access(work.root / name, os.X_OK):
                    (root / name).chmod(0o755)
            yield child
        finally:
            changes.git(work, *git, "remove", "--force", str(root))
