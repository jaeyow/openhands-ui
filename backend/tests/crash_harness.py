"""Crash-injection harness: kill the factory at a chosen engine call, restart it on the same state, and let
independent 'agents' (a thread, like real agents) carry on. The factory must finish with nothing lost or repeated."""
import os
import re
import subprocess
import threading
import time

from fastapi.testclient import TestClient

from factory.app import create_app
from factory.engine import Profile
from factory import git as factory_git
from tests.fake_engine import FakeEngine
from tests.fake_github import FakeGitHub
from tests.test_tickets import SPEC, block
from tests.test_routing import TWO


class Crash(BaseException):
    """The process dies. A BaseException so no 'except Exception' in the factory can swallow it."""


class Plan:
    """Where to crash, shared by every wrapped dependency so call numbers are counted per method name."""

    def __init__(self, points):
        self.points, self.counts = list(points), {}
        self.crashed = threading.Event()

    def hit(self, name: str, when: str, n: int) -> bool:
        point = next((p for p in self.points if p[0] == name and p[1] == when and p[2] == n), None)
        if point:
            self.points.remove(point)
            self.crashed.set()
            return True
        return False


class CrashingProxy:
    """Wraps a fake; at the chosen call it raises Crash just before or just after the real call."""

    def __init__(self, inner, plan: Plan):
        self.inner, self.plan = inner, plan

    def __getattr__(self, name):
        attr = getattr(self.inner, name)
        if not callable(attr) or name.startswith("_"):
            return attr

        async def call(*args, **kwargs):
            n = self.plan.counts[name] = self.plan.counts.get(name, 0) + 1
            if self.plan.hit(name, "before", n):
                raise Crash(f"before {name} #{n}")
            result = await attr(*args, **kwargs)
            if self.plan.hit(name, "after", n):
                raise Crash(f"after {name} #{n}")
            return result

        return call


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Agents(threading.Thread):
    """Independent simulated agents: they act on whatever runs exist, whether or not the factory is up."""

    def __init__(self, engine: FakeEngine, tickets: str):
        super().__init__(daemon=True)
        self.engine, self.tickets, self.stop, self.done = engine, tickets, threading.Event(), set()
        self.orch_answered = 0
        self.answered: dict[str, int] = {}
        self.fake = engine

    def run(self):
        while not self.stop.is_set():
            try:
                self.step()
            except Exception:
                pass
            time.sleep(0.01)

    def step(self):
        for rid, r in list(self.engine.runs.items()):
            prompt = r["prompt"]
            if prompt.startswith("You are the Orchestrator"):
                self.orchestrator(rid, r)
            elif prompt.startswith("You are the Developer"):
                self.developer(rid, r)
            elif rid in self.done or r["status"].value != "running":
                continue
            elif prompt.startswith("You are the Reviewer"):
                self.engine.finish(rid, '<factory-action name="review_verdict" verdict="approve">fine</factory-action>')
                self.done.add(rid)
            elif prompt.startswith("You are the Verifier"):
                pdir = re.search(r"Save evidence in (\S+)/ :", prompt).group(1)
                os.makedirs(pdir, exist_ok=True)
                open(os.path.join(pdir, "shot.png"), "wb").write(b"\x89PNG")
                self.engine.finish(rid, '<factory-action name="verify_verdict" verdict="pass">ok</factory-action>')
                self.done.add(rid)

    def developer(self, rid, r):
        """One commit per message received (the prompt, then any feedback), like an agent doing what it is told."""
        users = [e for e in r["events"] if e.summary.startswith("user:")]
        n = self.answered.get(rid, 0)
        if r["status"].value != "running" or len(users) <= n:
            return
        ws = r["workspace"]
        if not os.path.isdir(os.path.join(ws, ".git")):
            return
        name = os.path.basename(ws)
        with open(os.path.join(ws, f"{name}-{n + 1}.txt"), "w") as f:
            f.write(name)
        sh("git", "add", ".", cwd=ws)
        sh("git", "commit", "-qm", f"work for {name}", cwd=ws)
        if n >= 1:
            self.fake.command_script.clear()  # the feedback fixed it: the gate passes from now on
        self.answered[rid] = n + 1
        self.engine.finish(rid, "DONE")

    def orchestrator(self, rid, r):
        users = [e for e in r["events"] if e.summary.startswith("user:")]
        agents = [e for e in r["events"] if e.summary.startswith("agent:")]
        if len(users) > len(agents) and r["status"].value == "running":
            if len(agents) == 0:
                self.engine.finish(rid, f'ok\n<factory-action name="propose_spec" title="T">\n{SPEC}\n</factory-action>')
            else:
                self.engine.finish(rid, block(self.tickets))


def wait_for(fn, what, timeout=15.0, on_tick=None):
    end = time.time() + timeout
    while time.time() < end:
        if on_tick:
            on_tick()
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


class Harness:
    def __init__(self, settings, plan, tickets=TWO):
        self.settings = settings
        self.fake = FakeEngine()
        self.plan = Plan(plan)
        self.engine = CrashingProxy(self.fake, self.plan)
        self.fake_github = FakeGitHub()
        self.github = CrashingProxy(self.fake_github, self.plan)
        self.agents = Agents(self.fake, tickets)
        self.cm = self.client = None
        self.restarts = 0

    def start(self):
        self._patch_push()
        self.cm = TestClient(create_app(self.settings, self.engine, self.github))
        self.client = self.cm.__enter__()
        if not self.agents.is_alive():
            self.agents.start()
        return self

    def _patch_push(self):
        """`git push` is a real subprocess; give it the same crash points (named "push")."""
        if hasattr(self, "_real_push"):
            return
        real, plan = factory_git.push_branch, self.plan
        self._real_push = real

        async def push(*a, **kw):
            n = plan.counts["push"] = plan.counts.get("push", 0) + 1
            if plan.hit("push", "before", n):
                raise Crash(f"before push #{n}")
            await real(*a, **kw)
            if plan.hit("push", "after", n):
                raise Crash(f"after push #{n}")

        factory_git.push_branch = push

    def restart_if_crashed(self):
        if self.plan.crashed.is_set():
            self.plan.crashed.clear()
            try:
                self.cm.__exit__(None, None, None)
            except BaseException:
                pass
            self.restarts += 1
            self.start()  # a fresh process on the same database, workspaces and agent server

    def call(self, method, path, **kw):
        """An API call that may hit the crash itself; then the 'process' is restarted and None returned."""
        try:
            return getattr(self.client, method)(path, **kw)
        except BaseException:
            if not self.plan.crashed.is_set():
                raise  # a real failure, not our injected crash
            self.restart_if_crashed()  # the process "died" inside the request
            return None

    def wait(self, fn, what, timeout=20.0):
        return wait_for(fn, what, timeout, on_tick=self.restart_if_crashed)

    def close(self):
        if hasattr(self, "_real_push"):
            factory_git.push_branch = self._real_push
        self.agents.stop.set()
        try:
            self.cm.__exit__(None, None, None)
        except BaseException:
            pass
