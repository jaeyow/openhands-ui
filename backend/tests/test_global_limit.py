"""One limit on running tickets for the whole factory, shared fairly between Products (ADR 0007, ticket 29)."""
import time

from tests.test_runner import (approved_feature, live, live_settings, next_run, product_url, push_remote, github,  # noqa: F401
                               runs_of, wait_for)
from tests.test_parallel_tickets import TWO
from tests.test_two_products import make_repo, start_feature


def feature_with(store, product_id, independent):
    """A building Feature with this many independent To do tickets."""
    fid = store.create_feature(f"f{product_id}", product_id)["id"]
    store.set_step(fid, "building", "active")
    for i in range(independent):
        store.add_ticket(fid, f"t{i}", "body", ["works"], [], "code", "none", "small", "clear")
    return fid


def allowance(client, limit):
    runner = client.app.state.runner
    client.put("/api/settings/parallel", json={"max_running_tickets": limit})
    store = client.app.state.store
    return runner._start_allowance(store.features_building())


def test_the_limit_is_four_by_default_and_the_owner_can_change_it(settings, engine):
    from fastapi.testclient import TestClient
    from factory.app import create_app
    settings.max_parallel_tickets = 4
    c = TestClient(create_app(settings, engine))
    assert c.get("/api/settings/parallel").json() == {"max_running_tickets": 4}
    assert c.put("/api/settings/parallel", json={"max_running_tickets": 2}).json() == {"max_running_tickets": 2}
    assert c.get("/api/settings/parallel").json() == {"max_running_tickets": 2}
    assert c.put("/api/settings/parallel", json={"max_running_tickets": 0}).status_code == 422


def test_four_slots_are_split_two_and_two_between_a_big_and_a_small_backlog(client):
    store = client.app.state.store
    second = client.post("/api/products", json={"repo": "jaeyow/second"}).json()["id"]
    big = feature_with(store, 1, 6)
    small = feature_with(store, second, 2)
    assert allowance(client, 4) == {big: 2, small: 2}


def test_a_product_on_its_own_may_use_every_slot(client):
    store = client.app.state.store
    only = feature_with(store, 1, 6)
    assert allowance(client, 4) == {only: 4}


def test_running_tickets_count_against_the_one_limit(client):
    store = client.app.state.store
    second = client.post("/api/products", json={"repo": "jaeyow/second"}).json()["id"]
    a = feature_with(store, 1, 3)
    b = feature_with(store, second, 3)
    running = store.list_tickets(a)[0]
    store.set_ticket_stage(running["id"], "in_progress")                 # one is already under way
    got = allowance(client, 4)
    assert sum(got.values()) == 3 and got.get(a, 0) == 1 and got.get(b, 0) == 2
    assert allowance(client, 1) == {}                                    # the limit is already used


def test_a_feature_waiting_for_a_slot_is_not_stopped_as_blocked(live, engine):
    """Limit of 1 and two Features: the second waits quietly for the first instead of stopping with 'blocked'."""
    second = live.post("/api/products", json={"repo": "jaeyow/second"}).json()["id"]
    a = start_feature(live, engine, 1, "first feature")
    next_run(engine, "developer")
    b = start_feature(live, engine, second, "second feature")
    time.sleep(0.5)
    assert len(runs_of(engine, "developer")) == 1
    later = live.get(f"/api/features/{b}").json()
    assert later["step"] == "building" and later["status"] == "active" and later["attention"] is None
