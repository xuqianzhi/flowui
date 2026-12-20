"""Web links for providers, and the rules that keep local work off the live bucket."""

from __future__ import annotations

from dataclasses import replace

import pytest

from canvas_api.files import LocalFiles


class Bucket:
    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}

    def write(self, key: str, data: bytes, mime: str) -> None:
        self.files[key] = (data, mime)

    def download_url(self, key: str) -> str:
        return f"https://bucket.example/{key}"


def test_a_local_file_is_copied_to_the_test_bucket_only_for_a_web_link(tmp_path):
    bucket = Bucket()
    files = LocalFiles(tmp_path, bucket)
    files.write("assets/a.mp4", b"video", "video/mp4")
    assert files.download_url("assets/a.mp4") is None  # the app serves it from disk
    assert bucket.files == {}
    assert files.web_link("assets/a.mp4") == "https://bucket.example/assets/a.mp4"
    assert bucket.files == {"assets/a.mp4": (b"video", "video/mp4")}
    assert LocalFiles(tmp_path).web_link("assets/a.mp4") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"link_bucket": "flowui-studio.firebasestorage.app"},
        {"link_bucket": "dev", "storage": "gcs", "bucket": "live"},
    ],
)
def test_the_live_bucket_is_refused(settings, changes):
    replace(settings, link_bucket="flowui-studio-dev").check()
    with pytest.raises(RuntimeError, match="CANVAS_LINK_BUCKET"):
        replace(settings, **changes).check()
