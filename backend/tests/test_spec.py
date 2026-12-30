from factory.actions import parse_reply

SPEC = "## Problem Statement\nDark mode.\n## Solution\nA toggle.\n## User Stories\n1. As an Owner, I want dark mode."


def reply_with_spec(text="I have drafted the Spec.", title="Dark mode", body=SPEC):
    return f'{text}\n<factory-action name="propose_spec" title="{title}">\n{body}\n</factory-action>'


def start(client, engine):
    f = client.post("/api/features", json={"idea": "dark mode"}).json()
    return f["id"]


def propose(client, engine, fid, reply=None, run="run-1"):
    engine.finish(run, reply or reply_with_spec())
    return client.get(f"/api/features/{fid}/chat").json()


def feature(client, fid):
    return client.get(f"/api/features/{fid}").json()


def test_parse_reply_separates_text_from_actions():
    visible, actions = parse_reply(reply_with_spec("Here you go."))
    assert visible == "Here you go."
    assert len(actions) == 1 and actions[0].name == "propose_spec"
    assert actions[0].attrs["title"] == "Dark mode" and actions[0].body.startswith("## Problem Statement")


def test_parse_reply_never_leaks_a_half_written_block():
    visible, actions = parse_reply('Almost done\n<factory-action name="propose_spec" title="x">\n## Problem')
    assert actions == [] and visible == "Almost done"


def test_a_proposed_spec_waits_for_the_owner_and_needs_you_shows(client, engine):
    fid = start(client, engine)
    assert client.get("/api/needs-you").json() == []
    chat = propose(client, engine, fid)
    f = feature(client, fid)
    assert f["status"] == "waiting_on_me" and f["step"] == "spec_review"
    spec = client.get(f"/api/features/{fid}/spec").json()
    assert spec["version"] == 1 and spec["status"] == "pending" and spec["markdown"].startswith("## Problem")
    assert client.get("/api/needs-you").json() == [
        {"feature_id": fid, "title": "dark mode", "kind": "spec", "step": "spec_review",
         "summary": "", "attention": None}]
    # the chat shows the sentence, never the Spec body
    assert chat["messages"][-1]["text"] == "I have drafted the Spec."
    assert "## Problem" not in str(chat)
    assert "spec.proposed" in [e["kind"] for e in client.get(f"/api/features/{fid}/events").json()]


def test_nothing_can_be_approved_before_a_spec_is_proposed(client, engine):
    fid = start(client, engine)
    assert client.get(f"/api/features/{fid}/spec").status_code == 404
    assert client.post(f"/api/features/{fid}/spec/approve").status_code == 409
    assert client.post(f"/api/features/{fid}/spec/send-back", json={"reason": "x"}).status_code == 409
    assert feature(client, fid)["step"] == "interview"


def test_approval_moves_the_feature_on_and_is_recorded(client, engine):
    fid = start(client, engine)
    propose(client, engine, fid)
    r = client.post(f"/api/features/{fid}/spec/approve")
    assert r.status_code == 200
    f = feature(client, fid)
    assert f["step"] == "tickets_drafting" and f["status"] == "active"
    assert client.get(f"/api/features/{fid}/spec").json()["status"] == "approved"
    assert client.get("/api/needs-you").json() == []
    row = client.app.state.store.db.one("SELECT kind, decision FROM approvals")
    assert (row["kind"], row["decision"]) == ("spec", "approved")
    assert client.post(f"/api/features/{fid}/spec/approve").status_code == 409  # cannot approve twice


def test_sending_back_with_a_reason_makes_the_orchestrator_revise(client, engine):
    fid = start(client, engine)
    propose(client, engine, fid)
    assert client.post(f"/api/features/{fid}/spec/send-back", json={"reason": ""}).status_code == 422
    r = client.post(f"/api/features/{fid}/spec/send-back", json={"reason": "Also cover the login page"})
    assert r.status_code == 200
    f = feature(client, fid)
    assert f["step"] == "interview" and f["status"] == "active"
    assert client.get(f"/api/features/{fid}/spec").json()["status"] == "sent_back"
    # the same Orchestrator run was told why
    told = [e.summary for e in engine.runs["run-1"]["events"]][-1]
    assert "Also cover the login page" in told and "propose it again" in told
    # the chat shows the Owner's reason, and the reason is in the approvals record
    chat = client.get(f"/api/features/{fid}/chat").json()
    assert chat["messages"][-1]["text"] == "Sent the Spec back: Also cover the login page"
    row = client.app.state.store.db.one("SELECT decision, reason FROM approvals")
    assert (row["decision"], row["reason"]) == ("sent_back", "Also cover the login page")
    # the revised Spec arrives as version 2 and waits again
    propose(client, engine, fid, reply_with_spec("Revised.", body=SPEC + "\n## Out of Scope\nNone."))
    spec = client.get(f"/api/features/{fid}/spec").json()
    assert spec["version"] == 2 and spec["status"] == "pending" and "Out of Scope" in spec["markdown"]
    assert feature(client, fid)["status"] == "waiting_on_me"


def test_a_spec_proposed_at_the_wrong_step_is_rejected(client, engine):
    fid = start(client, engine)
    propose(client, engine, fid)
    client.post(f"/api/features/{fid}/spec/approve")
    engine.finish("run-1", "Understood, drafting tickets.")
    client.get(f"/api/features/{fid}/chat")
    client.post(f"/api/features/{fid}/messages", json={"text": "one more thing"})
    propose(client, engine, fid, reply_with_spec("Another!", body="## Problem Statement\nSneaky"))
    assert client.get(f"/api/features/{fid}/spec").json()["version"] == 1
    kinds = [e["kind"] for e in client.get(f"/api/features/{fid}/events").json()]
    assert "action.rejected" in kinds
    assert feature(client, fid)["step"] == "tickets_drafting"


def test_an_unterminated_spec_block_creates_nothing(client, engine):
    fid = start(client, engine)
    propose(client, engine, fid, 'Here:\n<factory-action name="propose_spec" title="x">\n## Problem Statement\ncut off')
    assert client.get(f"/api/features/{fid}/spec").status_code == 404
    assert feature(client, fid)["step"] == "interview"


def test_sending_back_while_the_orchestrator_is_replying_is_refused_and_changes_nothing(client, engine):
    fid = start(client, engine)
    propose(client, engine, fid)
    client.post(f"/api/features/{fid}/messages", json={"text": "wait, one more thing"})  # turn now pending
    r = client.post(f"/api/features/{fid}/spec/send-back", json={"reason": "Add X"})
    assert r.status_code == 409 and "replying" in r.json()["detail"]
    assert feature(client, fid)["step"] == "spec_review"
    assert client.get(f"/api/features/{fid}/spec").json()["status"] == "pending"
    assert client.app.state.store.db.one("SELECT COUNT(*) c FROM approvals")["c"] == 0
    engine.finish("run-1", "Noted.")  # once it has replied, the Owner can send it back
    client.get(f"/api/features/{fid}/chat")
    assert client.post(f"/api/features/{fid}/spec/send-back", json={"reason": "Add X"}).status_code == 200
