from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from douyinauto.models import VideoCandidate


def ensure_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def extract_douyin_video_id(url: str) -> str | None:
    match = re.search(r"/video/(\d+)", url)
    if match:
        return match.group(1)
    return None


def url_fingerprint(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def candidate_source_id(candidate: VideoCandidate) -> str:
    return candidate.douyin_video_id or url_fingerprint(candidate.url)


def sanitize_extension(url: str, content_type: str | None = None) -> str:
    if content_type:
        normalized = content_type.lower()
        if "mp4" in normalized:
            return ".mp4"
        if "quicktime" in normalized:
            return ".mov"
        if "mpegurl" in normalized or "m3u8" in normalized:
            return ".m3u8"
    suffix = Path(urlparse(url).path).suffix
    if suffix:
        return suffix[:8]
    return ".mp4"
