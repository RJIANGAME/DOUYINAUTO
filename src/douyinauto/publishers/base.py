from __future__ import annotations

from typing import Protocol

from douyinauto.models import DownloadedAsset, PublishResult


class Publisher(Protocol):
    def publish(
        self,
        asset: DownloadedAsset,
        *,
        caption_text: str,
        title_text: str | None,
    ) -> PublishResult:
        ...
