"""One factory, two Products: each Feature is built in its own repository with its own commands (ticket 26)."""
import os

from tests.conftest import sh
from tests.test_runner import (GOOD, SPEC, block, dev_runs, live, live_settings, github, product_url,  # noqa: F401
                               push_remote, wait_for)


def make_repo(root, name, marker):
    """A small git repository standing in for one Product's GitHub repository."""
    work = root / name
    sh("git", "init", "-q", "-b", "main", str(work))
    (work / marker).write_text(name + "\n")
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "add", ".", cwd=work)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=work)
    return str(work)


def start_feature(live, engine, product_id, idea):
    """Start a Feature on a Product and take it to its first Developer run, as the owner would."""
    before = set(engine.runs)
    fid = live.post("/api/features", json={"idea": idea, "product_id": product_id}).json()["id"]
    orchestrator = wait_for(lambda: next((r for r in engine.runs if r not in before), None), "orchestrator run")
    engine.finish(orchestrator, f'ok\n<factory-action name="propose_spec" title="{idea}">\n{SPEC}\n</factory-action>')
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "spec_review", "spec proposed")
    live.post(f"/api/features/{fid}/spec/approve")
    engine.finish(orchestrator, block(GOOD))
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "tickets_review", "tickets proposed")
    assert live.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    return fid


def test_each_feature_is_built_in_its_own_products_repository(live, engine, tmp_path):
    live.put("/api/settings/parallel", json={"max_running_tickets": 2})  # room for one ticket from each Product
    first = live.get("/api/products").json()[0]
    other_repo = make_repo(tmp_path, "other-product", "OTHER.md")
    second = live.post("/api/products", json={
        "repo": "jaeyow/other", "clone_url": other_repo, "push_url": str(tmp_path / "other-remote.git"),
        "build_command": "make other-build", "test_command": "make other-test", "run_command": "make other-run",
        "pull_requests": "none"}).json()
    sh("git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "other-remote.git"))

    fid_a = start_feature(live, engine, first["id"], "feature on the first product")
    run_a = wait_for(lambda: next(iter(dev_runs(engine)), None), "developer run for the first Product")
    fid_b = start_feature(live, engine, second["id"], "feature on the second product")
    run_b = wait_for(lambda: next((k for k in dev_runs(engine) if k != run_a), None), "developer run for the second")

    ws_a, ws_b = engine.runs[run_a]["workspace"], engine.runs[run_b]["workspace"]
    assert os.path.exists(os.path.join(ws_a, "README.md")) and not os.path.exists(os.path.join(ws_a, "OTHER.md"))
    assert os.path.exists(os.path.join(ws_b, "OTHER.md")) and not os.path.exists(os.path.join(ws_b, "README.md"))
    assert "jaeyow/factory-sandbox" in engine.runs[run_a]["prompt"] and "npm test" in engine.runs[run_a]["prompt"]
    assert "jaeyow/other" in engine.runs[run_b]["prompt"] and "make other-test" in engine.runs[run_b]["prompt"]
    assert "npm" not in engine.runs[run_b]["prompt"].split("## Rules")[1]
    assert live.get(f"/api/features/{fid_a}").json()["product_id"] == first["id"]
    assert live.get(f"/api/features/{fid_b}").json()["product_id"] == second["id"]
