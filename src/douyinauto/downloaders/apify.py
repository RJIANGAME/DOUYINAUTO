from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from douyinauto.models import DownloadedAsset, VideoCandidate
from douyinauto.utils import candidate_source_id, ensure_directory, sanitize_extension


class ApifyDownloaderAdapter:
    def __init__(
        self,
        *,
        token: str,
        actor: str,
        timeout_seconds: int,
        videos_dir: Path,
        metadata_dir: Path,
        logger,
        api_base: str = "https://api.apify.com",
    ) -> None:
        self.token = token
        self.actor = actor
        self.timeout_seconds = timeout_seconds
        self.videos_dir = ensure_directory(videos_dir)
        self.metadata_dir = ensure_directory(metadata_dir)
        self.logger = logger
        self.api_base = api_base.rstrip("/")

    def download(self, candidate: VideoCandidate) -> DownloadedAsset:
        dataset_items = self._run_actor(candidate.url)
        selected_item = self._select_item(dataset_items)
        media_url = self._pick_media_url(selected_item)
        if media_url is None:
            raise RuntimeError(
                f"Apify actor returned no usable media URL for candidate {candidate.url}"
            )

        source_id = candidate_source_id(candidate)
        file_path = self._download_media(media_url, source_id)
        metadata_path = self.metadata_dir / f"{source_id}.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "apify_actor": self.actor,
                    "candidate_url": candidate.url,
                    "dataset_items": dataset_items,
                    "selected_media_url": media_url,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return DownloadedAsset(
            source_id=source_id,
            source_url=candidate.url,
            file_path=file_path,
            metadata_path=metadata_path,
            provider_metadata={
                "apify_actor": self.actor,
                "selected_media_url": media_url,
                "dataset_items_count": len(dataset_items),
            },
        )

    def _run_actor(self, url: str) -> list[dict[str, object]]:
        actor_id = quote(self._normalize_actor_id(self.actor), safe="~")
        endpoint = (
            f"{self.api_base}/v2/acts/{actor_id}/run-sync-get-dataset-items"
            f"?timeout={self.timeout_seconds}&format=json"
        )
        payload = {
            "links": [url],
        }
        request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "douyinauto/0.1.0",
            },
            method="POST",
        )
        self.logger.info("Calling Apify actor %s for %s", self.actor, url)
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = ""
            if exc.code == 403:
                raise RuntimeError(
                    "Apify returned 403 Forbidden. Check that your APIFY_TOKEN is valid, "
                    "your account can run this paid actor, and the actor is accessible to your token. "
                    f"Actor={self._normalize_actor_id(self.actor)}. Response={detail}"
                ) from exc
            raise RuntimeError(
                f"Apify request failed with HTTP {exc.code}: {detail or exc.reason}"
            ) from exc
        parsed = json.loads(body)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
        if isinstance(parsed, dict):
            return [parsed]
        return []

    @staticmethod
    def _normalize_actor_id(actor: str) -> str:
        return actor.replace("/", "~", 1)

    def _select_item(self, items: list[dict[str, object]]) -> dict[str, object]:
        if not items:
            raise RuntimeError("Apify actor returned no dataset items")
        return items[0]

    def _pick_media_url(self, item: dict[str, object]) -> str | None:
        scored_urls: list[tuple[int, str]] = []
        self._collect_urls(item, path="", scored_urls=scored_urls)
        if not scored_urls:
            return None
        scored_urls.sort(key=lambda pair: pair[0], reverse=True)
        return scored_urls[0][1]

    def _collect_urls(
        self,
        value: object,
        *,
        path: str,
        scored_urls: list[tuple[int, str]],
    ) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                next_path = f"{path}.{key}" if path else key
                self._collect_urls(child, path=next_path.lower(), scored_urls=scored_urls)
            return
        if isinstance(value, list):
            for index, child in enumerate(value):
                next_path = f"{path}[{index}]"
                self._collect_urls(child, path=next_path.lower(), scored_urls=scored_urls)
            return
        if not isinstance(value, str) or not value.startswith(("http://", "https://")):
            return

        lowered = value.lower()
        score = 1
        if ".mp4" in lowered:
            score += 30
        if any(marker in path for marker in ("nowm", "no_watermark", "download")):
            score += 25
        if "video" in path or "play" in path:
            score += 20
        if any(domain in lowered for domain in ("douyin", "byte", "aweme", "snssdk")):
            score += 5
        scored_urls.append((score, value))

    def _download_media(self, media_url: str, source_id: str) -> Path:
        request = Request(media_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=self.timeout_seconds) as response:
            content_type = response.headers.get_content_type()
            extension = sanitize_extension(media_url, content_type)
            destination = self.videos_dir / f"{source_id}{extension}"
            with destination.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 64)
                    if not chunk:
                        break
                    handle.write(chunk)
        self.logger.info("Downloaded media to %s", destination)
        return destination
