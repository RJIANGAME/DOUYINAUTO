from __future__ import annotations

from typing import Protocol

from douyinauto.models import DownloadedAsset, VideoCandidate


class DownloaderAdapter(Protocol):
    def download(self, candidate: VideoCandidate) -> DownloadedAsset:
        ...
