from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class VideoCandidate:
    platform: str
    keyword: str
    douyin_video_id: str | None
    url: str
    author: str
    title: str
    discovered_at: str
    like_count: int | None = None
    duration_seconds: int | None = None
    published_at: str | None = None
    published_label: str | None = None


@dataclass(slots=True)
class DownloadedAsset:
    source_id: str
    source_url: str
    file_path: Path
    metadata_path: Path
    rendered_caption_path: Path | None = None
    rendered_title_path: Path | None = None
    provider_metadata: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PublishResult:
    status: str
    message: str
