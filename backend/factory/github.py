"""The factory's only dealings with GitHub: find, create and update one draft pull request, and mark it ready.

There is deliberately no merge here, and no code path anywhere that could merge (the Owner merges on GitHub)."""
from typing import Protocol

import httpx


class GitHubError(Exception):
    pass


class PullRequests(Protocol):
    async def find_open(self, head_branch: str) -> dict | None: ...
    async def create_draft(self, head: str, base: str, title: str, body: str) -> dict: ...
    async def update(self, number: int, title: str, body: str) -> None: ...
    async def mark_ready(self, number: int, node_id: str) -> None: ...
    async def check_runs(self, sha: str) -> list[dict]: ...
    async def comments(self, number: int) -> list[dict]: ...


class GitHubClient:
    def __init__(self, repo: str, token: str, client: httpx.AsyncClient | None = None):
        self._repo, self._token = repo, token
        self._client = client or httpx.AsyncClient(timeout=30)

    def set_repo(self, repo: str) -> None:
        """The Product changed (the Owner created a repository): later calls go to the new one."""
        self._repo = repo

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28"}

    async def _req(self, method: str, url: str, **kw):
        if not self._token:
            raise GitHubError("no GitHub token configured (FACTORY_GITHUB_TOKEN)")
        try:
            r = await self._client.request(method, url, headers=self._headers(), **kw)
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub unreachable: {exc}") from exc
        if r.status_code >= 400:
            raise GitHubError(f"GitHub {method} {url.split('github.com')[-1]} -> {r.status_code}: {r.text[:200]}")
        return r.json()

    @staticmethod
    def _view(pr: dict) -> dict:
        return {"number": pr["number"], "node_id": pr["node_id"], "html_url": pr["html_url"],
                "draft": pr.get("draft", False)}

    async def find_open(self, head_branch: str) -> dict | None:
        owner = self._repo.split("/")[0]
        found = await self._req("GET", f"https://api.github.com/repos/{self._repo}/pulls",
                                params={"head": f"{owner}:{head_branch}", "state": "open"})
        return self._view(found[0]) if found else None

    async def create_draft(self, head: str, base: str, title: str, body: str) -> dict:
        return self._view(await self._req("POST", f"https://api.github.com/repos/{self._repo}/pulls",
                                          json={"title": title, "head": head, "base": base, "body": body, "draft": True}))

    async def update(self, number: int, title: str, body: str) -> None:
        await self._req("PATCH", f"https://api.github.com/repos/{self._repo}/pulls/{number}",
                        json={"title": title, "body": body})

    async def mark_ready(self, number: int, node_id: str) -> None:
        d = await self._req("POST", "https://api.github.com/graphql", json={
            "query": "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
                     "{ pullRequest { isDraft } } }", "variables": {"id": node_id}})
        if d.get("errors"):
            raise GitHubError(f"could not mark the pull request ready: {d['errors'][0].get('message', '')[:200]}")

    # --- what GitHub says about the pull request after it opened (read only) ---------------------
    async def check_runs(self, sha: str) -> list[dict]:
        """The CI check runs of a commit: id, name, status, conclusion, title, summary, url."""
        d = await self._req("GET", f"https://api.github.com/repos/{self._repo}/commits/{sha}/check-runs",
                            params={"per_page": 100})
        out = []
        for c in d.get("check_runs", []):
            o = c.get("output") or {}
            out.append({"id": c["id"], "name": c["name"], "status": c.get("status"), "conclusion": c.get("conclusion"),
                        "title": o.get("title") or "", "summary": o.get("summary") or "",
                        "url": c.get("html_url") or ""})
        return out

    async def comments(self, number: int) -> list[dict]:
        """Reviews, inline review comments and conversation comments: id, kind, author, body, path, url."""
        base = f"https://api.github.com/repos/{self._repo}"
        out = []
        for kind, url in (("review", f"{base}/pulls/{number}/reviews"), ("inline", f"{base}/pulls/{number}/comments"),
                          ("issue", f"{base}/issues/{number}/comments")):
            for c in await self._req("GET", url, params={"per_page": 100}):
                body = c.get("body") or ""
                if kind == "review" and not body.strip():
                    continue  # an approval or a bundle of inline comments with no text of its own
                out.append({"id": c["id"], "kind": kind, "author": (c.get("user") or {}).get("login") or "unknown",
                            "body": body, "path": c.get("path"), "url": c.get("html_url") or ""})
        return out


class GitHubForRepos:
    """One client per repository, all with the account's single token (ADR 0007). Called with "owner/name"."""

    def __init__(self, token: str):
        self._token = token
        self._clients: dict[str, GitHubClient] = {}

    def __call__(self, repo: str) -> GitHubClient:
        if repo not in self._clients:
            self._clients[repo] = GitHubClient(repo, self._token)
        return self._clients[repo]
