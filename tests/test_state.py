import json
from pathlib import Path

from douyinauto.models import DownloadedAsset, VideoCandidate
from douyinauto.state import ProcessedStateStore


def _candidate() -> VideoCandidate:
    return VideoCandidate(
        platform="douyin",
        keyword="cat",
        douyin_video_id="123",
        url="https://www.douyin.com/video/123",
        author="alice",
        title="hello",
        discovered_at="2026-01-01T00:00:00+00:00",
    )


def test_state_store_persists_processed_candidates(tmp_path: Path) -> None:
    state = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    asset = DownloadedAsset(
        source_id="123",
        source_url="https://www.douyin.com/video/123",
        file_path=tmp_path / "output" / "videos" / "123.mp4",
        metadata_path=tmp_path / "output" / "metadata" / "123.json",
    )

    assert state.is_processed(_candidate()) is False
    state.mark_processed(_candidate(), asset)

    reloaded = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    assert reloaded.is_processed(_candidate()) is True


def test_write_manifest_creates_json_file(tmp_path: Path) -> None:
    state = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    manifest = {"run_id": "abc", "items": [{"status": "ok"}]}
    manifest_path = state.write_manifest("abc", manifest)

    assert json.loads(manifest_path.read_text(encoding="utf-8")) == manifest


def test_state_store_loads_utf8_bom_file(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "processed_videos.json").write_text("{}", encoding="utf-8-sig")

    state = ProcessedStateStore(state_dir, tmp_path / "logs")

    assert state.is_processed(_candidate()) is False
