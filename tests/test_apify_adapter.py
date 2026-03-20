import io
import json
from pathlib import Path

import douyinauto.downloaders.apify as apify_module
from douyinauto.downloaders.apify import ApifyDownloaderAdapter
from douyinauto.models import VideoCandidate


class FakeHeaders:
    def get_content_type(self) -> str:
        return "video/mp4"


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self.headers = FakeHeaders()
        self._stream = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None


def test_apify_downloader_downloads_media_from_dataset_items(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_urlopen(request, timeout=0):
        target = request.full_url if hasattr(request, "full_url") else request
        calls.append(target)
        if "run-sync-get-dataset-items" in target:
            assert request.headers["Authorization"] == "Bearer token"
            assert json.loads(request.data.decode("utf-8")) == {
                "links": ["https://www.douyin.com/video/999"]
            }
            payload = [
                {
                    "video": {
                        "no_watermark_url": "https://cdn.example.com/video.mp4",
                    }
                }
            ]
            return FakeResponse(json.dumps(payload).encode("utf-8"))
        return FakeResponse(b"video-bytes")

    monkeypatch.setattr(apify_module, "urlopen", fake_urlopen)

    adapter = ApifyDownloaderAdapter(
        token="token",
        actor="easyapi/douyin-video-downloader",
        timeout_seconds=30,
        videos_dir=tmp_path / "videos",
        metadata_dir=tmp_path / "metadata",
        logger=_SilentLogger(),
    )
    candidate = VideoCandidate(
        platform="douyin",
        keyword="cat",
        douyin_video_id="999",
        url="https://www.douyin.com/video/999",
        author="alice",
        title="clip",
        discovered_at="2026-01-01T00:00:00+00:00",
    )

    asset = adapter.download(candidate)

    assert asset.file_path.exists()
    assert asset.file_path.read_bytes() == b"video-bytes"
    assert json.loads(asset.metadata_path.read_text(encoding="utf-8"))["selected_media_url"] == (
        "https://cdn.example.com/video.mp4"
    )
    assert any("run-sync-get-dataset-items" in call for call in calls)
    assert any("/acts/easyapi~douyin-video-downloader/" in call for call in calls)


class _SilentLogger:
    def info(self, *args, **kwargs):
        return None
