"""Publishing a finished project as a demo, and reading it signed out."""

from __future__ import annotations

from canvas_api.publish_demo import publish, snapshot

from .conftest import PNG, open_store
from .helpers import upload
from .test_api import error_code, new_node, new_project

SIGNED_OUT = {"Authorization": ""}


def finished_project(client) -> str:
    project = new_project(client, description="A mug.")
    text = new_node(client, project, kind="text", prompt="", name="Plan")["id"]
    client.post(f"/api/nodes/{text}/takes", json={"text": "first"})
    client.post(f"/api/nodes/{text}/takes", json={"text": "the plan"})
    material = upload(client, project, "Photo.png", PNG).json()
    client.post(f"/api/materials/{material['id']}/place", json={"position": {"x": 0, "y": 0}})
    return project


def test_a_published_demo_is_read_signed_out(client, settings):
    project = finished_project(client)
    store = open_store(settings)
    assert client.get("/api/demos/mug", headers=SIGNED_OUT).status_code == 404
    publish(store, store, store.files, snapshot(store, project), "mug")

    response = client.get("/api/demos/mug", headers=SIGNED_OUT)
    assert response.status_code == 200, response.text
    demo = response.json()
    assert demo["project"]["description"] == "A mug."
    assert demo["project"]["id"] == "prj_demo" and demo["active_jobs"] == []
    # Only each node's chosen take, and nothing naming who made it.
    assert sorted(o["text"] or "file" for o in demo["outputs"]) == ["file", "the plan"]
    assert "@" not in response.text
    # Its own copy of the file: it stays when the project is deleted.
    [asset] = [o["asset"] for o in demo["outputs"] if o["asset"]]
    assert client.get(asset["url"], headers=SIGNED_OUT).content == PNG
    client.delete(f"/api/projects/{project}")
    assert client.get(asset["url"], headers=SIGNED_OUT).content == PNG
    forged = asset["url"].split("&s=")[0] + "&s=nope"
    assert error_code(client.get(forged, headers=SIGNED_OUT)) == "not_found"


def test_publishing_again_replaces_the_demo_and_its_files(client, settings):
    project = finished_project(client)
    store = open_store(settings)
    publish(store, store, store.files, snapshot(store, project), "mug")
    before = client.get("/api/demos/mug").json()
    publish(store, store, store.files, snapshot(store, project), "mug")
    after = client.get("/api/demos/mug").json()
    old = next(o["asset"] for o in before["outputs"] if o["asset"])
    new = next(o["asset"] for o in after["outputs"] if o["asset"])
    assert new["id"] != old["id"]
    assert client.get(old["url"]).status_code == 404
    assert len(list((settings.data_dir / "demo").iterdir())) == 1
