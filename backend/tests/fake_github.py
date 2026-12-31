"""A stand-in for GitHub's pull request API. It has no merge method: the factory must never need one."""
from factory.github import GitHubError


class FakeGitHub:
    def __init__(self):
        self.prs: dict[int, dict] = {}
        self.calls: list[tuple] = []
        self.checks: list[dict] = []    # as GitHubClient.check_runs returns them
        self.feedback: list[dict] = []  # as GitHubClient.comments returns them
        self.fail_next: dict[str, int] = {}  # method name -> how many calls should fail with a GitHubError

    def _maybe_fail(self, name: str):
        if self.fail_next.get(name, 0) > 0:
            self.fail_next[name] -= 1
            raise GitHubError(f"simulated GitHub failure in {name}")

    async def find_open(self, head_branch):
        self.calls.append(("find_open", head_branch))
        self._maybe_fail("find_open")
        return next((p for p in self.prs.values() if p["head"] == head_branch and p["state"] == "open"), None)

    async def create_draft(self, head, base, title, body):
        self.calls.append(("create_draft", head, base, title))
        self._maybe_fail("create_draft")
        n = len(self.prs) + 1
        pr = {"number": n, "node_id": f"PR_{n}", "html_url": f"https://github.com/o/r/pull/{n}", "head": head,
              "base": base, "title": title, "body": body, "draft": True, "state": "open"}
        self.prs[n] = pr
        return {k: pr[k] for k in ("number", "node_id", "html_url", "draft")}

    async def update(self, number, title, body):
        self.calls.append(("update", number))
        self._maybe_fail("update")
        self.prs[number].update(title=title, body=body)

    async def mark_ready(self, number, node_id):
        self.calls.append(("mark_ready", number))
        self._maybe_fail("mark_ready")
        self.prs[number]["draft"] = False

    # what GitHub would say about the pull request after it opened (tests fill these in)
    async def check_runs(self, sha):
        self.calls.append(("check_runs", sha))
        self._maybe_fail("check_runs")
        return list(self.checks)

    async def comments(self, number):
        self.calls.append(("comments", number))
        self._maybe_fail("comments")
        return list(self.feedback)
