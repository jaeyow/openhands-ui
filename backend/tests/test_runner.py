"""The Ticket runner, with real git repositories and the real background worker; only the agent is faked."""
import asyncio
import os
import re
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from factory import git
from factory.app import create_app
from factory.config import Settings
from tests.fake_engine import FakeEngine
from tests.test_tickets import GOOD, SPEC, block


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def product_url(tmp_path):
    """A local 'GitHub': a repository with one commit on main."""
    work = tmp_path / "seed"
    sh("git", "init", "-q", "-b", "main", str(work))
    (work / "README.md").write_text("product\n")
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "add", ".", cwd=work)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=work)
    return str(work)


@pytest.fixture
def live_settings(tmp_path, product_url) -> Settings:
    return Settings(
        product_repo="jaeyow/factory-sandbox", product_clone_url=product_url,
        build_command="npm run build", test_command="npm test", run_command="npm run dev",
        agent_server_url="http://agent:8000", database_path=str(tmp_path / "f.db"),
        workspaces_dir=str(tmp_path / "ws"), engine_poll_seconds=0.02,
    )


@pytest.fixture
def live(live_settings, engine):
    """A running factory: lifespan on, so the background worker is active."""
    with TestClient(create_app(live_settings, engine)) as c:
        yield c


def wait_for(fn, what="condition", timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


def runs_of(engine, role):
    marker = {"developer": "You are the Developer", "reviewer": "You are the Reviewer",
              "verifier": "You are the Verifier"}[role]
    return {k: v for k, v in engine.runs.items() if v["prompt"].startswith(marker)}


def dev_runs(engine):
    return runs_of(engine, "developer")


def next_run(engine, role, already=()):
    return wait_for(lambda: next((k for k in runs_of(engine, role) if k not in already), None), f"a {role} run")


def review(engine, verdict="approve", comments="looks right", already=()):
    run = next_run(engine, "reviewer", already)
    text = (f'<factory-action name="review_verdict" verdict="{verdict}">{comments}</factory-action>')
    engine.finish(run, f"Reviewed.\n{text}")
    return run


def stages(live, fid):
    return [t["stage"] for t in live.get(f"/api/features/{fid}/tickets").json()]


def approved_feature(live, engine, tickets=GOOD):
    fid = live.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    wait_for(lambda: engine.runs.get("run-1"), "orchestrator run")
    engine.finish("run-1", f'ok\n<factory-action name="propose_spec" title="Dark mode">\n{SPEC}\n</factory-action>')
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "spec_review", "spec proposed")
    live.post(f"/api/features/{fid}/spec/approve")
    engine.finish("run-1", block(tickets))
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "tickets_review", "tickets proposed")
    assert live.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    return fid


def verify(engine, verdict="pass", notes="all criteria met", shots=("home.png",), already=()):
    """Do what a Verifier agent does: save evidence in the proof folder, then give a verdict."""
    run = next_run(engine, "verifier", already)
    proof_dir = re.search(r"Save evidence in (\S+)/ :", engine.runs[run]["prompt"]).group(1)
    for name in shots:
        with open(os.path.join(proof_dir, name), "wb") as f:
            f.write(b"\x89PNG fake screenshot " + name.encode())
    with open(os.path.join(proof_dir, "report.md"), "w") as f:
        f.write("- criterion 1: PASS\n")
    engine.finish(run, f'Verified.\n<factory-action name="verify_verdict" verdict="{verdict}">{notes}</factory-action>')
    return run


def play_developer(engine, run_id, filename, message="add file", commit=True):
    """Do what a Developer agent does: write and commit in its workspace, then finish."""
    ws = engine.runs[run_id]["workspace"]
    if commit:
        with open(os.path.join(ws, filename), "w") as f:
            f.write(filename)
        sh("git", "add", ".", cwd=ws)
        sh("git", "commit", "-qm", message, cwd=ws)
    engine.finish(run_id, "DONE: " + message)


def next_dev_run(engine, already):
    return wait_for(lambda: next((k for k in dev_runs(engine) if k not in already), None), "a developer run")


def test_tickets_run_one_at_a_time_in_order_each_building_on_the_last(live, engine):
    fid = approved_feature(live, engine)
    seen, workspaces, reviewed = [], [], []
    for seq in (1, 2, 3):
        run = next_dev_run(engine, seen)
        seen.append(run)
        # exactly one ticket is in progress and the later ones wait
        now = stages(live, fid)
        assert now == ["completed"] * (seq - 1) + ["in_progress"] + ["todo"] * (3 - seq)
        ws = engine.runs[run]["workspace"]
        workspaces.append(ws)
        assert ws.endswith(f"ticket-{seq}")
        for earlier in range(1, seq):  # the clone already holds the earlier tickets' work
            assert os.path.exists(os.path.join(ws, f"file{earlier}.txt"))
        play_developer(engine, run, f"file{seq}.txt", f"ticket {seq}")
        wait_for(lambda: stages(live, fid)[seq - 1] == "reviewing", f"ticket {seq} reviewing")
        review(engine, already=reviewed)
        reviewed.append(next(iter(k for k in runs_of(engine, "reviewer") if k not in reviewed)))
        wait_for(lambda: stages(live, fid)[seq - 1] == "verifying", f"ticket {seq} verifying")
        verify(engine, already=list(runs_of(engine, "verifier")))
        wait_for(lambda: stages(live, fid)[seq - 1] == "completed", f"ticket {seq} completed")
    assert stages(live, fid) == ["completed"] * 3
    assert len(set(workspaces)) == 3  # a fresh clone per ticket
    f = wait_for(lambda: (x := live.get(f"/api/features/{fid}").json())["step"] == "built" and x, "feature built")
    assert f["status"] == "active"
    kinds = [e["kind"] for e in live.get(f"/api/features/{fid}/events").json()]
    assert kinds.count("ticket.started") == 3 and kinds.count("ticket.completed") == 3
    runs = [r for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "developer"]
    # routing: ticket 1 (code, unsure) and ticket 2 (code, risk: data) -> Claude Code; ticket 3 (writing) -> omp
    assert [r["profile"] for r in runs] == ["claude-code", "claude-code", "omp"]
    assert all(r["status"] == "finished" for r in runs)
    assert "unsure" in runs[0]["route_reason"] and "risky change (data)" in runs[1]["route_reason"]
    log = sh("git", "log", "--format=%s", cwd=os.path.join(live.app.state.runner._feature_dir(fid), "repo"))
    assert log.splitlines()[:3] == ["ticket 3", "ticket 2", "ticket 1"]


def test_the_build_needs_no_client_once_the_tickets_are_approved(live, engine):
    """Browser closed: after approval nothing calls the API, only the server's own worker acts."""
    fid = approved_feature(live, engine)
    store = live.app.state.store
    seen = []
    for seq in (1, 2, 3):
        run = next_dev_run(engine, seen)
        seen.append(run)
        play_developer(engine, run, f"f{seq}.txt", f"t{seq}")
        review(engine, already=list(runs_of(engine, "reviewer")))
        verify(engine, already=list(runs_of(engine, "verifier")))
        wait_for(lambda: store.list_tickets(fid)[seq - 1]["stage"] == "completed", f"ticket {seq}")
    assert store.get_feature(fid)["step"] in ("building", "built")


def test_the_ticket_prompt_carries_the_work_the_commands_and_the_no_push_rule(live, engine):
    approved_feature(live, engine)
    run = next_dev_run(engine, [])
    prompt = next(c[3] for c in engine.calls if c[0] == "start" and c[2].endswith("ticket-1") and "Developer" in c[3])
    assert "Walking skeleton" in prompt and "The page loads" in prompt and "npm test" in prompt
    assert "Do NOT push" in prompt and "## Problem Statement" in prompt
    assert next(c for c in engine.calls if c[0] == "start" and "Developer" in c[3])[1].value == "claude-code"


def test_the_ticket_clone_holds_no_credentials(live_settings, product_url, tmp_path):
    live_settings.github_token = __import__("pydantic").SecretStr("ghp_SECRETSECRETSECRETSECRET12345")

    async def go():
        feature_repo, ticket = str(tmp_path / "r"), str(tmp_path / "t")
        await git.prepare_feature_repo(product_url, "ghp_SECRETSECRETSECRETSECRET12345", feature_repo, "main", "factory/feature-1")
        await git.clone_for_ticket(feature_repo, ticket, "factory/feature-1", "ticket-1")
        return feature_repo, ticket

    feature_repo, ticket = asyncio.run(go())
    for repo in (feature_repo, ticket):
        config = open(os.path.join(repo, ".git", "config")).read()
        assert "SECRET" not in config and "x-access-token" not in config
    assert sh("git", "remote", "get-url", "origin", cwd=ticket) == feature_repo  # local path only


def test_the_token_is_only_added_to_github_https_urls_and_scrubbed_from_errors():
    assert git.authenticated("https://github.com/o/r.git", "tok") == "https://x-access-token:tok@github.com/o/r.git"
    assert git.authenticated("/local/path", "tok") == "/local/path"
    assert git.authenticated("https://github.com/o/r.git", "") == "https://github.com/o/r.git"
    assert "tok123" not in git._scrub("fatal: https://x-access-token:tok123@github.com/o/r.git denied")


def test_a_developer_that_commits_nothing_stops_the_build_and_asks_the_owner(live, engine):
    fid = approved_feature(live, engine)
    run = next_dev_run(engine, [])
    play_developer(engine, run, "x", commit=False)
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert stages(live, fid)[0] == "in_progress"
    chat = live.get(f"/api/features/{fid}/chat").json()["messages"][-1]
    assert chat["kind"] == "chat.error" and "without committing" in chat["text"]
    assert live.get("/api/needs-you").json()[0]["kind"] == "attention"
    # nothing else starts while it is stopped
    time.sleep(0.2)
    assert len(dev_runs(engine)) == 1


def test_retry_starts_the_ticket_again_from_a_fresh_clone(live, engine):
    fid = approved_feature(live, engine)
    run = next_dev_run(engine, [])
    ws = engine.runs[run]["workspace"]
    open(os.path.join(ws, "junk.txt"), "w").write("left over")
    play_developer(engine, run, "x", commit=False)
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    run2 = next_dev_run(engine, [run])
    assert not os.path.exists(os.path.join(engine.runs[run2]["workspace"], "junk.txt"))
    play_developer(engine, run2, "good.txt", "second try")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid)[0] == "completed", "ticket 1 completed")
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 409  # nothing stopped now


def test_an_agent_error_stops_the_build(live, engine):
    fid = approved_feature(live, engine)
    engine.fail(next_dev_run(engine, []))
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert "ended with status error" in live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"]


def test_concurrent_passes_never_start_a_second_run_for_a_ticket(live, engine):
    fid = approved_feature(live, engine)
    runner = live.app.state.runner

    async def many():
        await asyncio.gather(*[runner.tick() for _ in range(10)])

    live.portal.call(many)
    time.sleep(0.2)
    assert len(dev_runs(engine)) == 1
    assert len(live.app.state.store.ticket_runs(live.get(f"/api/features/{fid}/tickets").json()[0]["id"])) == 1


def test_starting_the_same_run_id_twice_is_a_no_op(engine):
    from factory.engine import Profile
    asyncio.run(engine.start_run(Profile.OMP, "/w", "p", run_id="abc"))
    asyncio.run(engine.start_run(Profile.OMP, "/w", "p", run_id="abc"))
    assert list(engine.runs) == ["abc"] and len(engine.calls) == 1
