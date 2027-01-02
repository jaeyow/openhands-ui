"""The product's dependencies are installed (in the sandbox) before the gate and before any Preview."""
from tests.test_gate_review import ONE_TICKET, events, start
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    runs_of, stages, verify, wait_for,
)


def test_no_install_command_means_no_install_step(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "a.py")
    wait_for(lambda: stages(live, fid) == ["reviewing"], "reviewing")
    assert not any("install" in c for _, c in engine.commands)


def test_the_install_runs_first_in_the_sandbox_workspace_then_build_then_test(live, engine, live_settings):
    live.patch("/api/products/1", json={"install_command": "npm install --no-audit"})
    fid, dev = start(live, engine)
    play_developer(engine, dev, "a.py")
    wait_for(lambda: stages(live, fid) == ["reviewing"], "reviewing")
    ws = engine.runs[dev]["workspace"]
    cmds = [c for cwd, c in engine.commands if cwd == ws]
    assert [c.split("; ", 1)[1] for c in cmds[:3]] == ["npm install --no-audit", "npm run build", "npm test"]
    assert [e["data"]["step"] for e in events(live, fid, "ticket.gate")][:3] == ["install", "build", "test"]


def test_a_failed_install_is_a_failed_gate_round_with_the_output_for_the_developer(live, engine, live_settings):
    live.patch("/api/products/1", json={"install_command": "npm install"})
    engine.script_command("npm install", 1, "npm ERR! 404 package 'no-such-pkg' not found")
    fid, dev = start(live, engine)
    play_developer(engine, dev, "a.py")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    assert "no-such-pkg" in engine.runs[dev]["events"][-1].summary
    assert [e["data"]["step"] for e in events(live, fid, "ticket.gate")] == ["install"]   # build and test are not run


def test_previews_install_first_so_the_feature_repository_can_run(live, engine, live_settings):
    live.patch("/api/products/1", json={"install_command": "npm install"})
    fid, dev = start(live, engine)
    play_developer(engine, dev, "a.py")
    review(engine)
    wait_for(lambda: engine.background, "preview started")
    ws = engine.runs[dev]["workspace"]
    wait_for(lambda: [cwd for cwd, c in engine.commands if c.endswith("npm install")].count(ws) >= 2, "installed again for the preview")
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    verify(engine, already=list(runs_of(engine, "verifier")))           # the whole-feature check, in the feature repository
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "pr_review", "pr review")
    repo = live.app.state.runner._feature_repo(fid)
    assert any(cwd == repo and c.endswith("npm install") for cwd, c in engine.commands)
