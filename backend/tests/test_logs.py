"""Failures reach the server log, without anyone's email or phone."""

from __future__ import annotations

import logging

from canvas_api import logs
from canvas_api.routes import client_errors

from .conftest import wait_for_job
from .test_api import new_node, new_project


def test_personal_details_are_removed():
    assert logs.scrub("a.b+c@example.co.uk, +1 (555) 123-4567") == "[email], [phone]"


def test_a_failed_generation_is_logged(client, fake_image, caplog):
    fake_image.fail_with = "content policy"
    node = new_node(client, new_project(client))
    with caplog.at_level(logging.WARNING, logger="canvas_api"):
        job = client.post(f"/api/nodes/{node['id']}/generate").json()
        wait_for_job(client, job["id"])
    assert f"generation failed: job={job['id']}" in caplog.text
    assert "content policy" in caplog.text
    assert "a fox" not in caplog.text  # never the prompt


def test_browser_errors_are_logged_without_sign_in_and_capped(client, caplog, monkeypatch):
    monkeypatch.setattr(client_errors, "PER_MINUTE", 2)
    client_errors._recent.clear()
    body = {"message": "boom\nERROR fake line", "page": "/#/billing"}
    with caplog.at_level(logging.ERROR, logger="canvas_api"):
        for _ in range(3):
            sent = client.post("/api/client-errors", json=body, headers={"Authorization": ""})
            assert sent.status_code == 204
    lines = [r.getMessage() for r in caplog.records if "browser error" in r.getMessage()]
    assert len(lines) == 2
    assert "boom | ERROR fake line" in lines[0] and "\n" not in lines[0]
    assert client.post("/api/client-errors", json={"message": "x" * 600}).status_code == 422
