"""Verifying: a server Preview, a separate Verifier, and Proof. Real git and worker; faked agents and sandbox."""
import os

from tests.test_gate_review import ONE_TICKET, events, start
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, review, runs_of,
    stages, verify, wait_for,
)


def to_verifying(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py", "add greet")
    review(engine)
    wait_for(lambda: stages(live, fid) == ["verifying"], "verifying")
    return fid, dev


def proof(live, fid, seq=1):
    return live.get(f"/api/features/{fid}/tickets/{seq}/proof").json()


def test_a_preview_starts_in_the_sandbox_on_a_port_and_the_verifier_gets_its_address(live, engine):
    fid, dev = to_verifying(live, engine)
    ver = next_run(engine, "verifier")
    bg = next(iter(engine.background.values()))
    ws = engine.runs[dev]["workspace"]
    assert bg["cwd"] == ws and bg["command"].startswith("PORT=38") and bg["command"].endswith("npm run dev")
    port = int(bg["command"].split()[0].split("=")[1])
    assert 3800 <= port < 3850
    prompt = engine.runs[ver]["prompt"]
    assert f"http://localhost:{port}/" in prompt and 'greet("x") returns "Hello, x!"' in prompt
    assert "You did not write this code" in prompt and "Do NOT modify" in prompt
    assert engine.runs[ver]["profile"].value == "claude-code" and ver != dev
    assert proof(live, fid)["preview"]["url"] == f"http://localhost:{port}"  # the Owner's link
    assert stages(live, fid) == ["verifying"]  # not completed until the Verifier passes it


def test_a_passing_verification_saves_proof_stops_the_preview_and_completes(live, engine):
    fid, dev = to_verifying(live, engine)
    verify(engine, shots=("home.png", "after-click.png"), notes="all good")
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    p = proof(live, fid)
    kinds = sorted((i["kind"], i["name"]) for i in p["items"])
    assert kinds == [("log", "preview.log"), ("report", "report.md"), ("screenshot", "after-click.png"),
                     ("screenshot", "home.png"), ("test_output", "tests.txt")]
    assert p["verdict"]["verdict"] == "pass" and p["preview"]["status"] == "stopped"
    assert not any(b["running"] for b in engine.background.values())  # the Preview is shut down
    png = live.get(next(i["url"] for i in p["items"] if i["name"] == "home.png"))
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    tests = live.get(next(i["url"] for i in p["items"] if i["name"] == "tests.txt")).text
    assert "$ npm run build" in tests and "$ npm test" in tests and "exit code 0" in tests
    assert "server listening" in live.get(next(i["url"] for i in p["items"] if i["name"] == "preview.log")).text


def test_a_failed_verification_goes_back_to_the_developer_and_the_preview_is_stopped(live, engine):
    fid, dev = to_verifying(live, engine)
    v1 = verify(engine, "fail", "- the page shows Hello, undefined!")
    wait_for(lambda: stages(live, fid) == ["in_progress"], "back to the developer")
    told = engine.runs[dev]["events"][-1].summary
    assert "Hello, undefined" in told and "Verifier tried the running product" in told
    assert events(live, fid, "ticket.round_failed")[0]["data"]["source"] == "verify"
    assert not any(b["running"] for b in engine.background.values())
    play_developer(engine, dev, "fix.py", "fix name")
    review(engine, already=list(runs_of(engine, "reviewer")))
    v2 = verify(engine, already=[v1])
    assert v2 != v1  # a fresh Verifier
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert [e["data"]["verdict"] for e in events(live, fid, "ticket.verified")] == ["fail", "pass"]


def test_a_preview_that_never_responds_fails_the_round_with_its_log(live, engine, live_settings):
    live_settings.preview_startup_timeout_seconds = 0
    engine.script_command("curl", 0, "000")
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py")
    review(engine)
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    assert events(live, fid, "ticket.round_failed")[0]["data"]["source"] == "preview"
    assert "did not respond" in engine.runs[dev]["events"][-1].summary
    assert "server listening" in engine.runs[dev]["events"][-1].summary  # the product's own output
    assert not runs_of(engine, "verifier")  # no Verifier is wasted on a product that will not start
    assert not any(b["running"] for b in engine.background.values())


def test_an_unclear_verdict_gets_a_fresh_verifier_and_twice_stops_and_cleans_up(live, engine):
    fid, dev = to_verifying(live, engine)
    v1 = next_run(engine, "verifier")
    engine.finish(v1, "Looks fine to me.")
    v2 = next_run(engine, "verifier", [v1])
    engine.finish(v2, '<factory-action name="verify_verdict" verdict="fail"></factory-action>')  # fail with no notes
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert "clear verdict twice" in live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"]
    assert not any(b["running"] for b in engine.background.values())


def test_a_verifier_that_changes_the_code_is_reverted(live, engine):
    fid, dev = to_verifying(live, engine)
    ver = next_run(engine, "verifier")
    ws = engine.runs[ver]["workspace"]
    open(os.path.join(ws, "sneaky.txt"), "w").write("x")
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert not os.path.exists(os.path.join(ws, "sneaky.txt"))
    assert events(live, fid, "reviewer.modified_files")


def test_proof_files_cannot_be_read_outside_the_workspaces(live, engine, tmp_path):
    fid, dev = to_verifying(live, engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    secret = tmp_path / "secret.txt"
    secret.write_text("do not leak")
    store = live.app.state.store
    ticket = store.list_tickets(fid)[0]
    pid = store.add_proof(fid, ticket["id"], "report", "evil.txt", str(secret))
    assert live.get(f"/api/proof/{pid}/file").status_code == 404
    assert live.get("/api/proof/9999/file").status_code == 404


def test_secrets_in_text_proof_are_redacted(live, engine):
    fid, dev = to_verifying(live, engine)
    ver = next_run(engine, "verifier")
    import re
    pdir = re.search(r"Save evidence in (\S+)/ :", engine.runs[ver]["prompt"]).group(1)
    open(os.path.join(pdir, "report.md"), "w").write("token ghp_abcdefghijklmnopqrstuvwxyz0123456789 leaked")
    engine.finish(ver, '<factory-action name="verify_verdict" verdict="pass">ok</factory-action>')
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    item = next(i for i in proof(live, fid)["items"] if i["name"] == "report.md")
    text = live.get(item["url"]).text
    assert "ghp_" not in text and "[REDACTED]" in text


def test_proof_for_an_unknown_ticket_is_404_and_for_a_new_ticket_is_empty(live, engine):
    fid = approved_feature(live, engine, ONE_TICKET)
    assert live.get(f"/api/features/{fid}/tickets/9/proof").status_code == 404
    p = live.get(f"/api/features/{fid}/tickets/1/proof").json()
    assert p["items"] == [] and p["preview"] is None and p["verdict"] is None
