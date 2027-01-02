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


class FakeGitHubRepos:
    """A stand-in for GitHub's repository-creation API. Like GitHub, a new repository has no commits until a file is
    created in it through the contents API (which makes the first commit on the default branch). Repositories are
    real local git repositories so the factory can really clone from them."""

    def __init__(self, root):
        self.root = root
        self.owner = "owner"
        self.repos: dict[str, dict] = {}          # full_name -> {"private": bool, "path": str}
        self.calls: list[tuple] = []
        self.deny = False                          # the token may not create repositories
        self.taken: set[str] = set()               # names that already exist on the account

    @staticmethod
    def _git(*args, cwd):
        import subprocess
        subprocess.run(("git", "-c", "user.name=gh", "-c", "user.email=gh@gh", *args), cwd=cwd, check=True,
                       capture_output=True)

    async def create_repository(self, name, private, description=""):
        import os
        from factory.product import RepoError
        self.calls.append(("create_repository", name, private))
        if self.deny:
            raise RepoError("no_permission", "GitHub refused (403)")
        full = f"{self.owner}/{name}"
        if name in self.taken or full in self.repos:
            raise RepoError("name_taken", "GitHub says the name is taken (422)")
        path = os.path.join(str(self.root), "gh", self.owner, name)
        os.makedirs(path)
        self._git("init", "-q", "-b", "main", cwd=path)
        self.repos[full] = {"private": private, "path": path, "description": description}
        return {"full_name": full, "default_branch": "main", "clone_url": path,
                "html_url": f"https://github.com/{full}", "private": private}

    async def create_file(self, full_name, path, content, message):
        import os
        self.calls.append(("create_file", full_name, path))
        repo = self.repos[full_name]["path"]
        dest = os.path.join(repo, path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w") as f:
            f.write(content)
        self._git("add", "-A", cwd=repo)
        self._git("commit", "-qm", message, cwd=repo)

    # --- existing repositories (ticket 27) ---------------------------------------------------------------
    def seed(self, name, files, private=True, branch="main"):
        """An existing repository with these files already committed."""
        import os
        path = os.path.join(str(self.root), "gh", self.owner, name)
        os.makedirs(path)
        self._git("init", "-q", "-b", branch, cwd=path)
        for rel, text in files.items():
            dest = os.path.join(path, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w") as f:
                f.write(text)
        if files:
            self._git("add", "-A", cwd=path)
            self._git("commit", "-qm", "seed", cwd=path)
        self.repos[f"{self.owner}/{name}"] = {"private": private, "path": path, "description": "", "branch": branch}

    async def list_repositories(self):
        self.calls.append(("list_repositories",))
        return [{"full_name": k, "default_branch": v.get("branch", "main"), "private": v["private"],
                 "description": v.get("description", "")} for k, v in self.repos.items()]

    async def get_repository(self, full_name):
        from factory.product import RepoError
        self.calls.append(("get_repository", full_name))
        if full_name not in self.repos:
            raise RepoError("not_found", f"GitHub has no repository {full_name} that this token can see.")
        v = self.repos[full_name]
        return {"full_name": full_name, "default_branch": v.get("branch", "main"), "clone_url": v["path"],
                "private": v["private"]}

    async def read_file(self, full_name, path, branch):
        import os
        target = os.path.join(self.repos[full_name]["path"], path)
        if not os.path.isfile(target):
            return None
        try:
            return open(target).read()
        except OSError:
            return None
