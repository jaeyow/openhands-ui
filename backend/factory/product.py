"""The Product: which repository the factory builds. Config names a default; the Owner can create a new GitHub
repository from the app and make it the Product, and that choice is kept in the database (it wins over config).

Creating a repository is the only GitHub call here that needs more than pull-request access, and it uses the
factory's own token, which never appears in a response, an event or an agent prompt."""
import re
from typing import Protocol

import httpx

from .config import Settings
from .db import Database
from .github import GitHubError


class RepoError(GitHubError):
    """kind: 'no_token', 'no_permission', 'name_taken' or 'other'. The message is safe to show the Owner."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class Repositories(Protocol):
    async def create_repository(self, name: str, private: bool, description: str = "") -> dict: ...
    async def create_file(self, full_name: str, path: str, content: str, message: str) -> None: ...


class GitHubRepositories:
    """Creates a repository under the token's own account. Needs a token that may create repositories: a classic
    token with the `repo` scope, or a fine-grained token with the account permission "Administration: write"
    (to create) and the new repository's "Contents: write" (for the first commit)."""

    def __init__(self, token: str, client: httpx.AsyncClient | None = None):
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=30)

    async def _req(self, method: str, url: str, **kw) -> httpx.Response:
        if not self._token:
            raise RepoError("no_token", "No GitHub token is configured (FACTORY_GITHUB_TOKEN), so no repository can be created.")
        try:
            return await self._client.request(
                method, url, **kw, headers={"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                                            "X-GitHub-Api-Version": "2022-11-28"})
        except httpx.HTTPError as exc:
            raise RepoError("other", f"GitHub could not be reached: {type(exc).__name__}") from exc

    @staticmethod
    def _gh_message(r: httpx.Response) -> str:
        try:
            return str(r.json().get("message", ""))[:200]
        except ValueError:
            return ""

    async def create_repository(self, name: str, private: bool, description: str = "") -> dict:
        # No auto_init: the first commit is made by create_file, so the starter files and the commit are one step.
        r = await self._req("POST", "https://api.github.com/user/repos",
                            json={"name": name, "private": private, "description": description, "auto_init": False})
        if r.status_code in (401, 403, 404):
            raise RepoError("no_permission", "The GitHub token is not allowed to create repositories "
                            f"(GitHub answered {r.status_code}). Give it permission to create repositories and try again.")
        if r.status_code == 422:
            raise RepoError("name_taken", f"GitHub refused the name '{name}': a repository with that name probably "
                            f"already exists on the account ({self._gh_message(r)}). Pick another name.")
        if r.status_code >= 400:
            raise RepoError("other", f"GitHub could not create the repository ({r.status_code}): {self._gh_message(r)}")
        d = r.json()
        return {"full_name": d["full_name"], "default_branch": d.get("default_branch") or "main",
                "clone_url": d["clone_url"], "html_url": d["html_url"], "private": d["private"]}

    async def create_file(self, full_name: str, path: str, content: str, message: str) -> None:
        import base64
        r = await self._req("PUT", f"https://api.github.com/repos/{full_name}/contents/{path}",
                            json={"message": message, "content": base64.b64encode(content.encode()).decode()})
        if r.status_code >= 400:
            raise RepoError("other", f"The repository exists but GitHub refused a starter file '{path}' "
                            f"({r.status_code}): {self._gh_message(r)}")


# --- what the Owner may ask for -------------------------------------------------------------------------

_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
MAX_FILES, MAX_FILE_BYTES = 20, 100_000


def check_name(name: str) -> str:
    name = name.strip()
    if not _NAME.match(name) or name in (".", "..") or name.endswith(".git"):
        raise ValueError("A repository name may use letters, digits, '-', '_' and '.' only (no spaces, no slashes).")
    return name


# letters, digits and . _ - only (plus / between folders): nothing that means something in a URL or a shell
_SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]+")


def check_files(files: dict[str, str]) -> dict[str, str]:
    if len(files) > MAX_FILES:
        raise ValueError(f"At most {MAX_FILES} starter files.")
    for path, content in files.items():
        parts = path.split("/")
        if (not path or path.startswith("/") or not _SAFE_PATH.fullmatch(path)
                or any(p in ("", ".", "..") or p.lower() == ".git" for p in parts)):
            raise ValueError(f"'{path}' is not a usable file path (relative, no '..', not inside .git).")
        if len(content.encode()) > MAX_FILE_BYTES:
            raise ValueError(f"'{path}' is larger than {MAX_FILE_BYTES // 1000} KB.")
    return files


# --- the stored choice ---------------------------------------------------------------------------------

class ProductStore:
    def __init__(self, db: Database):
        self._db = db

    def get(self) -> dict | None:
        r = self._db.one("SELECT repo, branch, clone_url, private, created_at FROM product WHERE id=1")
        return dict(r) if r else None

    def save(self, repo: str, branch: str, clone_url: str, private: bool) -> None:
        self._db.execute(
            "INSERT INTO product(id, repo, branch, clone_url, private) VALUES (1,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET repo=excluded.repo, branch=excluded.branch, clone_url=excluded.clone_url, "
            "private=excluded.private, created_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
            (repo, branch, clone_url, int(private)))


def adopt(settings: Settings, saved: dict) -> None:
    """Make the saved product the effective one. Everything that builds, pushes or opens pull requests reads these
    settings, so none of it needs to know where the Product came from. Config's clone/push overrides described the
    old product, so they are dropped."""
    settings.product_repo = saved["repo"]
    settings.product_branch = saved["branch"]
    settings.product_clone_url = saved["clone_url"]
    settings.product_push_url = ""


def view(settings: Settings, saved: dict | None) -> dict:
    """What the app shows about the Product. Never includes the token."""
    return {"repo": settings.product_repo, "branch": settings.product_branch,
            "source": "created" if saved else "config", "private": bool(saved["private"]) if saved else None,
            "can_create": bool(settings.github_token.get_secret_value())}


async def create_product(repos: Repositories, name: str, private: bool, description: str, files: dict[str, str]) -> dict:
    """Create the repository, then its first commit (starter files, or a README), so features can branch from it.

    The first commit is made with GitHub's contents API rather than auto_init, so that the Owner's own README (or any
    other starter files) is the initial commit rather than a second one on top of a generated README."""
    made = await repos.create_repository(name, private, description)
    files = dict(files) or {"README.md": f"# {name}\n\n{description}\n".rstrip("\n") + "\n"}
    try:
        for path, content in files.items():
            await repos.create_file(made["full_name"], path, content, "Initial commit" if len(files) == 1 else f"Add {path}")
    except RepoError as exc:
        raise RepoError("other", f"{made['full_name']} was created, but its first commit failed: {exc} "
                        "It was not made the Product; delete or fix it on GitHub, then try again.") from exc
    return made
