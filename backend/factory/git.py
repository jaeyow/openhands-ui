"""Git operations. The factory's GitHub token is used here and nowhere an agent can see it."""
import asyncio
import base64
import os
import re
import shutil


class GitError(Exception):
    pass


class MergeConflict(GitError):
    def __init__(self, files: list[str]):
        super().__init__("conflicting files: " + ", ".join(files))
        self.files = files


# The factory runs git inside clones that agents can write to. An agent could plant a command in a clone's
# config, hooks or attributes so that git would run it later, inside the factory (which holds the GitHub token).
# Two layers stop that: the repository is reset to a known-good config with no hooks before git touches it, and
# every command is run with the dangerous settings forced off. (The strongest fix, running these git commands
# inside the sandbox, remains a future step; see docs/security-review.md.)
HARDEN = [
    "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.pager=cat",
    "-c", "credential.helper=", "-c", "core.askPass=", "-c", "diff.external=", "-c", "protocol.ext.allow=never",
    "-c", "core.sshCommand=ssh -o BatchMode=yes", "-c", "gc.auto=0",
]
_SAFE_REMOTE = re.compile(r"^[^\s!;|&$`<>]+$")


def sanitize_repo(repo: str) -> None:
    """Rewrite a repository's config to a minimal known-good one and remove hooks and attribute overrides.

    Only the remote's URL survives (if it looks like a plain URL or path). Refuses a `.git` that is not a real
    directory (a file or symlink there can redirect git elsewhere)."""
    dot = os.path.join(repo, ".git")
    if not os.path.lexists(dot):
        return  # not a work tree (a bare repository, or not created yet)
    if os.path.islink(dot) or not os.path.isdir(dot):
        raise GitError(f"{repo}/.git is not a real directory; refusing to run git there")
    url = ""
    try:
        m = re.search(r'\[remote "origin"\][^\[]*?\burl\s*=\s*(.+)', open(os.path.join(dot, "config")).read())
        if m and _SAFE_REMOTE.match(m.group(1).strip()) and not m.group(1).strip().startswith("ext::"):
            url = m.group(1).strip()
    except OSError:
        pass
    config = ("[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n\tlogallrefupdates = true\n"
              "[user]\n\tname = Software Factory\n\temail = factory@localhost\n")
    if url:
        config += f'[remote "origin"]\n\turl = {url}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
    with open(os.path.join(dot, "config"), "w") as f:
        f.write(config)
    for name in ("config.worktree", "info/attributes", "commondir"):
        try:
            os.remove(os.path.join(dot, name))
        except OSError:
            pass
    hooks = os.path.join(dot, "hooks")
    if os.path.isdir(hooks):
        for name in os.listdir(hooks):
            try:
                os.remove(os.path.join(hooks, name))
            except OSError:
                pass


async def run_git(*args: str, cwd: str | None = None, env: dict[str, str] | None = None) -> str:
    if cwd:
        sanitize_repo(cwd)
    proc = await asyncio.create_subprocess_exec(
        "git", *HARDEN, *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": "/tmp",
             "PATH": "/usr/local/bin:/usr/bin:/bin", **(env or {})},
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise GitError(_scrub(f"git {args[0]} failed: {err.decode().strip()}"))
    return out.decode().strip()


def _scrub(text: str) -> str:
    text = re.sub(r"(https://[^:/@\s]+:)[^@\s]+@", r"\1***@", text)
    return re.sub(r"(?i)(authorization:\s*(?:basic|bearer)\s+)\S+", r"\1***", text)


def auth_env(url: str, token: str) -> dict[str, str]:
    """The token for one GitHub https command, passed as an environment variable (not on the command line,
    where every process on the machine could read it, and not in the URL, which git would write to its config)."""
    if token and url.startswith("https://github.com/"):
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
    return {}


async def clone_product(url: str, token: str, dest: str, branch: str) -> None:
    """Clone the product. The token is used for this one command only and is never written anywhere."""
    await run_git("clone", "--branch", branch, url, dest, env=auth_env(url, token))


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
    sanitize_repo(ticket_repo)  # fetching runs git inside the agent's clone too
    await run_git("fetch", ticket_repo, f"{ticket_branch}:refs/heads/{ticket_branch}", cwd=feature_repo)
    await run_git("checkout", feature_branch, cwd=feature_repo)
    try:
        await run_git("merge", "--ff-only", ticket_branch, cwd=feature_repo)
    except GitError:  # another ticket was integrated meanwhile (parallel tickets): a real merge is needed
        try:
            await run_git("merge", "--no-edit", ticket_branch, cwd=feature_repo)
        except GitError:
            files = (await run_git("diff", "--name-only", "--diff-filter=U", cwd=feature_repo)).split()
            await run_git("merge", "--abort", cwd=feature_repo)
            raise MergeConflict(files or ["(unknown)"])
    return await run_git("rev-parse", "--short", "HEAD", cwd=feature_repo)


async def push_branch(repo: str, url: str, token: str, branch: str) -> None:
    """Push the feature branch with the factory's own token. Never forced; pushing what is already there is a no-op."""
    await run_git("push", url, f"{branch}:{branch}", cwd=repo, env=auth_env(url, token))
