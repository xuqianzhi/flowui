import asyncio
import time

import httpx

from canvas_api.keep_awake import keep_awake

from .conftest import wait_for_job
from .test_api import generate, new_node, new_project


def test_asks_for_itself_only_while_busy():
    asked, busy = [], [False, True, True, False]

    async def run():
        done = asyncio.Event()

        def is_busy():
            if not busy:
                done.set()
                return False
            return busy.pop(0)

        def answer(request):
            asked.append(str(request.url))
            # A failed request doesn't stop the next one.
            return httpx.Response(503 if len(asked) == 1 else 200)

        task = asyncio.create_task(
            keep_awake("https://app.test/api/health", is_busy, 0, httpx.MockTransport(answer))
        )
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()

    asyncio.run(run())
    assert asked == ["https://app.test/api/health"] * 2


def test_worker_is_busy_until_its_job_is_done(client, fake_image):
    worker = client.app.state.worker
    assert not worker.busy
    fake_image.gate.clear()
    node = new_node(client, new_project(client), prompt="a fox")
    job = generate(client, node["id"]).json()
    assert worker.busy
    fake_image.gate.set()
    wait_for_job(client, job["id"])
    deadline = time.monotonic() + 5
    while worker.busy and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not worker.busy
