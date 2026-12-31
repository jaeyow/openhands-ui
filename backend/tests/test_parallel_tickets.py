"""Independent tickets can run at the same time, each in its own clone (ticket 24)."""
import os
import time

from tests.conftest import sh
from tests.test_gate_review import events
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, product_url, push_remote, github, review, runs_of, stages,
    verify, wait_for,
)

TWO = """### Ticket 1: One
Blocked by: none
Kind: code
Risk: none
What to build: First.
Acceptance criteria:
- works

### Ticket 2: Two
Blocked by: none
Kind: code
Risk: none
What to build: Second.
Acceptance criteria:
- works

### Ticket 3: Three
Blocked by: 1, 2
Kind: code
Risk: none
What to build: Third, needs both.
Acceptance criteria:
- works
"""


def write_and_finish(engine, run_id, filename, content):
    ws = engine.runs[run_id]["workspace"]
    with open(os.path.join(ws, filename), "w") as f:
        f.write(content)
    sh("git", "add", ".", cwd=ws)
    sh("git", "commit", "-qm", f"add {filename}", cwd=ws)
    engine.finish(run_id, "DONE: " + filename)


def allow(live, n):
    live.app.state.runner._settings.max_parallel_tickets = n


def feature_repo(live, fid):
    return os.path.join(live.app.state.runner._settings.workspaces_dir, f"feature-{fid}", "repo")


def test_by_default_only_one_ticket_runs_at_a_time(live, engine):
    approved_feature(live, engine, TWO)
    next_run(engine, "developer")
    time.sleep(0.4)
    assert len(runs_of(engine, "developer")) == 1


def test_two_independent_tickets_run_together_and_a_blocked_one_waits(live, engine):
    allow(live, 2)
    fid = approved_feature(live, engine, TWO)
    d1 = next_run(engine, "developer")
    d2 = next_run(engine, "developer", [d1])
    assert engine.runs[d1]["workspace"] != engine.runs[d2]["workspace"]
    time.sleep(0.4)
    assert len(runs_of(engine, "developer")) == 2                         # ticket 3 waits for 1 and 2
    write_and_finish(engine, d1, "a.txt", "a")
    write_and_finish(engine, d2, "b.txt", "b")
    r1 = review(engine)
    review(engine, already=[r1])
    v1 = verify(engine)
    verify(engine, already=[v1])
    d3 = next_run(engine, "developer", [d1, d2])                           # now ticket 3 starts, and sees both files
    assert "Third" in engine.runs[d3]["prompt"]
    repo = feature_repo(live, fid)
    assert {"a.txt", "b.txt"} <= set(sh("git", "ls-files", cwd=repo).split())


def test_tickets_that_change_the_same_file_differently_stop_the_second_with_a_message(live, engine):
    allow(live, 2)
    fid = approved_feature(live, engine, TWO)
    d1 = next_run(engine, "developer")
    d2 = next_run(engine, "developer", [d1])
    write_and_finish(engine, d1, "same.txt", "mine")
    write_and_finish(engine, d2, "same.txt", "theirs")
    r1 = review(engine)
    review(engine, already=[r1])
    v1 = verify(engine)
    verify(engine, already=[v1])
    f = wait_for(lambda: (x := live.get(f"/api/features/{fid}").json())["status"] == "waiting_on_me" and x, "conflict")
    assert "conflict" in f["attention"]["message"].lower() and "same.txt" in f["attention"]["message"]
    assert stages(live, fid)[:2].count("completed") == 1                    # the first one is safely in


def test_pause_pauses_every_running_ticket(live, engine):
    allow(live, 2)
    fid = approved_feature(live, engine, TWO)
    d1 = next_run(engine, "developer")
    d2 = next_run(engine, "developer", [d1])
    assert live.post(f"/api/features/{fid}/pause").status_code == 200
    paused = {c[1] for c in engine.calls if c[0] == "pause"}
    assert {d1, d2} <= paused


def test_stopping_one_ticket_holds_the_other_running_agents(live, engine):
    allow(live, 2)
    fid = approved_feature(live, engine, TWO)
    d1 = next_run(engine, "developer")
    d2 = next_run(engine, "developer", [d1])
    assert live.post(f"/api/features/{fid}/tickets/1/cancel").status_code == 200
    assert ("interrupt", d2) in engine.calls                              # nothing is left spending money unsupervised


def test_retrying_one_ticket_leaves_the_previews_of_the_others_running(live, engine):
    allow(live, 2)
    fid = approved_feature(live, engine, TWO)
    d1 = next_run(engine, "developer")
    d2 = next_run(engine, "developer", [d1])
    write_and_finish(engine, d1, "a.txt", "a")
    write_and_finish(engine, d2, "b.txt", "b")
    r1 = review(engine)
    review(engine, already=[r1])
    running = lambda: sum(1 for b in engine.background.values() if b["running"])
    wait_for(lambda: running() == 2, "both previews up")
    stops = lambda: [c for c in engine.calls if c[0] == "stop_background"]
    assert live.post(f"/api/features/{fid}/tickets/1/cancel").status_code == 200
    assert len(stops()) == 1                                                # only ticket 1's own preview
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    assert len(stops()) == 1                                                # the retry did not tear down ticket 2's
