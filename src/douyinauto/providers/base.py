from __future__ import annotations

from typing import Protocol

from douyinauto.models import VideoCandidate


class SearchProvider(Protocol):
    def search(self, keyword: str, limit: int) -> list[VideoCandidate]:
        ...
