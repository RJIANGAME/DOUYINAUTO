from __future__ import annotations

import json
from pathlib import Path

from douyinauto.models import DownloadedAsset, PublishResult, VideoCandidate
from douyinauto.utils import ensure_directory, url_fingerprint


class ProcessedStateStore:
    def __init__(self, state_dir: Path, log_dir: Path) -> None:
        self.state_dir = state_dir
        self.log_dir = log_dir
        ensure_directory(self.state_dir)
        ensure_directory(self.log_dir)
        self.path = self.state_dir / "processed_videos.json"
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")
        self._data = self._load()

    def is_processed(self, candidate: VideoCandidate) -> bool:
        key = self._candidate_key(candidate)
        return key in self._data

    def mark_processed(
        self,
        candidate: VideoCandidate,
        asset: DownloadedAsset,
        publish_result: PublishResult | None = None,
        asset_deleted: bool = False,
    ) -> None:
        key = self._candidate_key(candidate)
        record = {
            "url": candidate.url,
            "title": candidate.title,
            "author": candidate.author,
            "asset_path": str(asset.file_path),
            "metadata_path": str(asset.metadata_path),
        }
        if publish_result is not None:
            record["publish_status"] = publish_result.status
            record["publish_message"] = publish_result.message
        if asset_deleted:
            record["asset_deleted_after_publish"] = True
        self._data[key] = record
        self._persist()

    def write_manifest(self, run_id: str, manifest: dict[str, object]) -> Path:
        manifest_path = self.log_dir / f"{run_id}.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return manifest_path

    def _candidate_key(self, candidate: VideoCandidate) -> str:
        return candidate.douyin_video_id or url_fingerprint(candidate.url)

    def _load(self) -> dict[str, object]:
        raw = self.path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return {}
        return json.loads(raw)

    def _persist(self) -> None:
        self.path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
