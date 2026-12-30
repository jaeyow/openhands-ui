"""Git operations. The factory's GitHub token is used here and nowhere an agent can see it."""
import asyncio
import os
import re
import shutil
from urllib.parse import quote


class GitError(Exception):
    pass


async def run_git(*args: str, cwd: str | None = None) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "HOME": "/tmp", "PATH": "/usr/local/bin:/usr/bin:/bin"},
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise GitError(_scrub(f"git {args[0]} failed: {err.decode().strip()}"))
    return out.decode().strip()


def _scrub(text: str) -> str:
    return re.sub(r"(https://[^:/@\s]+:)[^@\s]+@", r"\1***@", text)


def authenticated(url: str, token: str) -> str:
    """Embed the token for one clone. Only https GitHub URLs get a token."""
    if token and url.startswith("https://github.com/"):
        return url.replace("https://", f"https://x-access-token:{quote(token, safe='')}@", 1)
    return url


async def clone_product(url: str, token: str, dest: str, branch: str) -> None:
    """Clone the product, then strip the token from the stored remote."""
    await run_git("clone", "--branch", branch, authenticated(url, token), dest)
    await run_git("remote", "set-url", "origin", url, cwd=dest)


async def _fresh_partial(dest: str) -> str:
    """A clone is built beside its final place and renamed in, so a crash never leaves half a clone there."""
    partial = dest + ".partial"
    if os.path.isdir(partial):
        await asyncio.to_thread(shutil.rmtree, partial)
    return partial


async def prepare_feature_repo(url: str, token: str, dest: str, branch: str, feature_branch: str) -> None:
    partial = await _fresh_partial(dest)
    await clone_product(url, token, partial, branch)
    await run_git("checkout", "-B", feature_branch, cwd=partial)
    await _identity(partial)
    os.rename(partial, dest)


async def _identity(repo: str) -> None:
    await run_git("config", "user.name", "Software Factory", cwd=repo)
    await run_git("config", "user.email", "factory@localhost", cwd=repo)


async def clone_for_ticket(feature_repo: str, dest: str, feature_branch: str, ticket_branch: str) -> None:
    """A fresh clone of the feature repo (holding earlier tickets' work); no remote credentials exist."""
    partial = await _fresh_partial(dest)
    await run_git("clone", "--branch", feature_branch, feature_repo, partial)
    await run_git("checkout", "-b", ticket_branch, cwd=partial)
    await _identity(partial)
    os.rename(partial, dest)


async def commits_ahead(repo: str, base_ref: str) -> list[str]:
    out = await run_git("log", "--format=%h %s", f"{base_ref}..HEAD", cwd=repo)
    return [ln for ln in out.splitlines() if ln]


async def integrate(feature_repo: str, ticket_repo: str, ticket_branch: str, feature_branch: str) -> str:
    """Fast-forward the feature branch to the ticket's work. Returns the new head."""
    await run_git("fetch", ticket_repo, f"{ticket_branch}:refs/heads/{ticket_branch}", cwd=feature_repo)
    await run_git("checkout", feature_branch, cwd=feature_repo)
    await run_git("merge", "--ff-only", ticket_branch, cwd=feature_repo)
    return await run_git("rev-parse", "--short", "HEAD", cwd=feature_repo)


async def push_branch(repo: str, url: str, token: str, branch: str) -> None:
    """Push the feature branch with the factory's own token. Never forced; pushing what is already there is a no-op."""
    await run_git("push", authenticated(url, token), f"{branch}:{branch}", cwd=repo)
