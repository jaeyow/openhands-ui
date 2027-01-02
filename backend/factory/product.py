"""Products: the repositories the factory builds (ADR 0007). The Owner adds an existing GitHub repository or creates a
new one from the app; each becomes a record in the database.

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
    async def list_repositories(self) -> list[dict]: ...
    async def get_repository(self, full_name: str) -> dict: ...
    async def read_file(self, full_name: str, path: str, branch: str) -> str | None: ...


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

    async def list_repositories(self) -> list[dict]:
        """The repositories the token can push to, most recently pushed first (at most 100)."""
        r = await self._req("GET", "https://api.github.com/user/repos",
                            params={"per_page": 100, "sort": "pushed", "affiliation": "owner,collaborator,organization_member"})
        if r.status_code >= 400:
            raise RepoError("no_permission" if r.status_code in (401, 403) else "other",
                            f"GitHub could not list repositories ({r.status_code}): {self._gh_message(r)}")
        return [{"full_name": d["full_name"], "default_branch": d.get("default_branch") or "main",
                 "private": bool(d.get("private")), "description": d.get("description") or ""} for d in r.json()]

    async def get_repository(self, full_name: str) -> dict:
        r = await self._req("GET", f"https://api.github.com/repos/{full_name}")
        if r.status_code == 404:
            raise RepoError("not_found", f"GitHub has no repository {full_name} that this token can see.")
        if r.status_code >= 400:
            raise RepoError("other", f"GitHub could not read {full_name} ({r.status_code}): {self._gh_message(r)}")
        d = r.json()
        return {"full_name": d["full_name"], "default_branch": d.get("default_branch") or "main",
                "clone_url": d["clone_url"], "private": bool(d.get("private"))}

    async def read_file(self, full_name: str, path: str, branch: str) -> str | None:
        """A text file from the repository, or None if it is not there (or not readable)."""
        import base64
        r = await self._req("GET", f"https://api.github.com/repos/{full_name}/contents/{path}", params={"ref": branch})
        if r.status_code != 200 or not isinstance(r.json(), dict) or r.json().get("encoding") != "base64":
            return None
        try:
            return base64.b64decode(r.json()["content"]).decode()[:200_000]
        except (ValueError, UnicodeDecodeError):
            return None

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


# --- the Products (ADR 0007) -----------------------------------------------------------------------------

_REPO = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
PULL_REQUEST_MODES = ("github", "none")
EDITABLE = ("name", "branch", "clone_url", "push_url", "install_command", "build_command", "test_command",
            "run_command", "pull_requests")
_COLUMNS = "id, name, repo, branch, clone_url, push_url, install_command, build_command, test_command, run_command, " \
           "pull_requests, private, archived_at, created_at"


class ProductError(Exception):
    """kind: 'invalid', 'missing', 'duplicate' or 'in_use'. The message is safe to show the Owner."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def check_repo(repo: str) -> str:
    repo = repo.strip()
    if not _REPO.match(repo):
        raise ProductError("invalid", "A repository is written owner/name, with letters, digits, '-', '_' and '.' only.")
    return repo


class Products:
    """Every Product the Owner has added. A Product is archived, never deleted, so the history of its Features stays."""

    def __init__(self, db: Database):
        self._db = db

    @staticmethod
    def _view(r) -> dict:
        d = dict(r)
        d["private"] = None if d["private"] is None else bool(d["private"])
        return d

    def list(self, include_archived: bool = False) -> list[dict]:
        where = "" if include_archived else "WHERE archived_at IS NULL "
        return [self._view(r) for r in self._db.query(f"SELECT {_COLUMNS} FROM products {where}ORDER BY id")]

    def get(self, product_id: int) -> dict | None:
        r = self._db.one(f"SELECT {_COLUMNS} FROM products WHERE id=?", (product_id,))
        return self._view(r) if r else None

    def create(self, repo: str, *, name: str = "", branch: str = "main", clone_url: str = "", push_url: str = "",
               install_command: str = "", build_command: str = "", test_command: str = "", run_command: str = "",
               pull_requests: str = "github", private: bool | None = None) -> dict:
        repo = check_repo(repo)
        if pull_requests not in PULL_REQUEST_MODES:
            raise ProductError("invalid", "Pull requests must be 'github' or 'none'.")
        if not branch.strip():
            raise ProductError("invalid", "A Product needs a branch.")
        if self._db.one("SELECT id FROM products WHERE repo=? AND archived_at IS NULL", (repo,)):
            raise ProductError("duplicate", f"{repo} is already a Product.")
        cur = self._db.execute(
            "INSERT INTO products (name, repo, branch, clone_url, push_url, install_command, build_command, "
            "test_command, run_command, pull_requests, private) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (name.strip() or repo.split("/")[1], repo, branch.strip(), clone_url, push_url, install_command,
             build_command, test_command, run_command, pull_requests, None if private is None else int(private)))
        return self.get(cur.lastrowid)

    def update(self, product_id: int, fields: dict) -> dict:
        current = self.get(product_id)
        if not current:
            raise ProductError("missing", "No such Product.")
        changes = {k: v for k, v in fields.items() if k in EDITABLE and v is not None}
        if "pull_requests" in changes and changes["pull_requests"] not in PULL_REQUEST_MODES:
            raise ProductError("invalid", "Pull requests must be 'github' or 'none'.")
        if "branch" in changes and not changes["branch"].strip():
            raise ProductError("invalid", "A Product needs a branch.")
        if changes:
            self._db.execute(f"UPDATE products SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                             (*changes.values(), product_id))
        return self.get(product_id)

    def archive(self, product_id: int) -> dict:
        if not self.get(product_id):
            raise ProductError("missing", "No such Product.")
        busy = self._db.one("SELECT COUNT(*) AS n FROM features WHERE product_id=? AND status IN "
                            "('active','waiting_on_me','paused')", (product_id,))["n"]
        if busy:
            raise ProductError("in_use", f"{busy} Feature(s) are in progress on this Product. Finish or abandon "
                                         "them before archiving it.")
        self._db.execute("UPDATE products SET archived_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                         "WHERE id=? AND archived_at IS NULL", (product_id,))
        return self.get(product_id)

    def migrate_from_settings(self, settings: Settings) -> dict | None:
        """First start after ADR 0007: if there are no Products yet and the old settings name a repository, make one
        Product from them and attach every existing Feature to it. The old variables are ignored from then on."""
        if self.list(include_archived=True) or not settings.product_repo:
            return None
        try:
            repo = check_repo(settings.product_repo)
        except ProductError:
            return None
        saved = ProductStore(self._db).get()
        made = self.create(repo, branch=settings.product_branch, clone_url=settings.product_clone_url,
                           push_url=settings.product_push_url, install_command=settings.install_command,
                           build_command=settings.build_command, test_command=settings.test_command,
                           run_command=settings.run_command, pull_requests=settings.pull_requests,
                           private=bool(saved["private"]) if saved else None)
        self._db.execute("UPDATE features SET product_id=? WHERE product_id IS NULL", (made["id"],))
        return made


# --- suggesting commands for a repository ----------------------------------------------------------------

STACKS: dict[str, dict[str, str]] = {
    "node": {"install_command": "npm install --no-audit --no-fund", "build_command": "npm run build",
             "test_command": "npm test", "run_command": "npm run dev"},
    "python": {"install_command": "", "build_command": "python -m compileall -q .",
               "test_command": "python -m unittest discover", "run_command": "python app.py"},
    "none": {"install_command": "", "build_command": "", "test_command": "", "run_command": ""},
}
DETECTABLE_FILES = ("package.json", "pyproject.toml", "requirements.txt", "app.py")


def detect_commands(files: dict[str, str]) -> dict:
    """Guess install, build, test and run commands from a few of the repository's files. The Owner always confirms or
    edits them; a repository with nothing recognisable gets empty commands and stack 'none'."""
    import json
    if "package.json" in files:
        try:
            scripts = (json.loads(files["package.json"]).get("scripts") or {})
        except (ValueError, AttributeError):
            scripts = {}
        run = "npm run dev" if "dev" in scripts else "npm start" if "start" in scripts else ""
        return {"stack": "node", "install_command": "npm install --no-audit --no-fund",
                "build_command": "npm run build" if "build" in scripts else "",
                "test_command": "npm test" if "test" in scripts else "", "run_command": run}
    if "pyproject.toml" in files or "requirements.txt" in files:
        install = "uv sync" if "[tool.uv" in files.get("pyproject.toml", "") else \
            "pip install -r requirements.txt" if "requirements.txt" in files else "pip install -e ."
        return {"stack": "python", "install_command": install, "build_command": "",
                "test_command": "python -m pytest -q" if "pytest" in (files.get("pyproject.toml", "") + files.get("requirements.txt", "")) else "python -m unittest discover",
                "run_command": "python app.py" if "app.py" in files else ""}
    return {"stack": "none", **STACKS["none"]}


async def inspect_repository(repos: Repositories, repo: str, branch: str | None) -> dict:
    """What the Add Product screen shows for an existing repository: does it exist, is the branch there with a
    commit, and which commands look right. Nothing is saved."""
    repo = check_repo(repo)
    found = await repos.get_repository(repo)
    branch = (branch or "").strip() or found["default_branch"]
    files = {}
    for name in DETECTABLE_FILES:
        text = await repos.read_file(repo, name, branch)
        if text is not None:
            files[name] = text
    has_commit = bool(files) or await repos.read_file(repo, "README.md", branch) is not None
    return {"repo": found["full_name"], "private": found["private"], "default_branch": found["default_branch"],
            "branch": branch, "clone_url": found["clone_url"], "branch_ok": has_commit,
            "suggested": detect_commands(files)}
