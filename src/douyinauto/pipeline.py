from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from douyinauto.config import load_keywords, load_optional_template
from douyinauto.models import DownloadedAsset, VideoCandidate
from douyinauto.templates import render_template
from douyinauto.utils import candidate_source_id, ensure_directory


class AutomationPipeline:
    def __init__(
        self,
        *,
        root_dir: Path,
        search_provider,
        downloader,
        publisher,
        state_store,
        logger,
        top_n: int,
        candidate_pool_multiplier: int = 5,
        max_video_duration_seconds: int = 180,
        delete_video_after_publish: bool = True,
    ) -> None:
        self.root_dir = root_dir
        self.search_provider = search_provider
        self.downloader = downloader
        self.publisher = publisher
        self.state_store = state_store
        self.logger = logger
        self.top_n = top_n
        self.candidate_pool_multiplier = candidate_pool_multiplier
        self.max_video_duration_seconds = max_video_duration_seconds
        self.delete_video_after_publish = delete_video_after_publish
        self.input_dir = root_dir / "input"
        self.output_dir = root_dir / "output"
        self.metadata_dir = self.output_dir / "metadata"
        self.rendered_dir = self.output_dir / "rendered"
        ensure_directory(self.metadata_dir)
        ensure_directory(self.rendered_dir)

    def run(self, *, dry_run: bool, run_id: str) -> dict[str, object]:
        keywords = load_keywords(self.input_dir / "keywords.txt")
        if not keywords:
            raise RuntimeError("No keywords found in input/keywords.txt")

        caption_template = load_optional_template(self.input_dir / "caption_template.txt") or ""
        title_template = load_optional_template(self.input_dir / "title_template.txt")

        manifest: dict[str, object] = {
            "run_id": run_id,
            "dry_run": dry_run,
            "keywords": keywords,
            "top_n": self.top_n,
            "selection_mode": "random_unprocessed",
            "items": [],
        }
        discovered_candidates: list[VideoCandidate] = []
        reserved_source_ids: set[str] = set()
        with self.search_provider:
            for keyword in keywords:
                self.logger.info("Searching Douyin for keyword: %s", keyword)
                pool_limit = max(self.top_n * self.candidate_pool_multiplier, self.top_n)
                candidates = self.search_provider.search(keyword, limit=pool_limit)
                selected_candidates, duplicate_candidates, over_duration_candidates = self._select_candidates_for_keyword(
                    candidates,
                    reserved_source_ids=reserved_source_ids,
                )
                for duplicate_candidate in duplicate_candidates:
                    manifest["items"].append(
                        {
                            "source_id": candidate_source_id(duplicate_candidate),
                            "keyword": duplicate_candidate.keyword,
                            "url": duplicate_candidate.url,
                            "title": duplicate_candidate.title,
                            "author": duplicate_candidate.author,
                            "status": "skipped_duplicate",
                        }
                    )
                    self.logger.info("Skipping duplicate video: %s", duplicate_candidate.url)
                for duration_candidate in over_duration_candidates:
                    manifest["items"].append(
                        {
                            "source_id": candidate_source_id(duration_candidate),
                            "keyword": duration_candidate.keyword,
                            "url": duration_candidate.url,
                            "title": duration_candidate.title,
                            "author": duration_candidate.author,
                            "status": "skipped_too_long",
                            "duration_seconds": duration_candidate.duration_seconds,
                        }
                    )
                    self.logger.info(
                        "Skipping over-duration video (%ss > %ss): %s",
                        duration_candidate.duration_seconds,
                        self.max_video_duration_seconds,
                        duration_candidate.url,
                    )
                discovered_candidates.extend(selected_candidates)

        for candidate in discovered_candidates:
            source_id = candidate_source_id(candidate)
            item_record = {
                "source_id": source_id,
                "keyword": candidate.keyword,
                "url": candidate.url,
                "title": candidate.title,
                "author": candidate.author,
                "status": "discovered",
            }
            if self.state_store.is_processed(candidate):
                item_record["status"] = "skipped_duplicate"
                manifest["items"].append(item_record)
                self.logger.info("Skipping duplicate video: %s", candidate.url)
                continue

            rendered_caption = render_template(
                caption_template,
                {
                    "author": candidate.author,
                    "title": candidate.title,
                    "keyword": candidate.keyword,
                    "url": candidate.url,
                },
                logger=self.logger,
            )
            rendered_title = (
                render_template(
                    title_template,
                    {
                        "author": candidate.author,
                        "title": candidate.title,
                        "keyword": candidate.keyword,
                        "url": candidate.url,
                    },
                    logger=self.logger,
                )
                if title_template is not None
                else None
            )

            if dry_run:
                asset = self._write_discovery_artifacts(
                    candidate, rendered_caption, rendered_title
                )
            else:
                asset = self.downloader.download(candidate)
                asset = self._attach_rendered_outputs(
                    asset, candidate, rendered_caption, rendered_title
                )
                publish_result = self.publisher.publish(
                    asset,
                    caption_text=rendered_caption,
                    title_text=rendered_title,
                )
                item_record["publish_status"] = publish_result.status
                item_record["publish_message"] = publish_result.message
                file_deleted = self._maybe_delete_downloaded_video(asset, publish_result)
                if file_deleted:
                    item_record["file_deleted_after_publish"] = True
                self.state_store.mark_processed(
                    candidate,
                    asset,
                    publish_result=publish_result,
                    asset_deleted=file_deleted,
                )
            item_record["status"] = "downloaded" if not dry_run else "prepared"
            manifest["items"].append(item_record)

        manifest_path = self.state_store.write_manifest(run_id, manifest)
        self.logger.info("Wrote run manifest: %s", manifest_path)
        return manifest

    def _write_discovery_artifacts(
        self,
        candidate: VideoCandidate,
        rendered_caption: str,
        rendered_title: str | None,
    ) -> DownloadedAsset:
        source_id = candidate_source_id(candidate)
        caption_path = self.rendered_dir / f"{source_id}.caption.txt"
        caption_path.write_text(rendered_caption, encoding="utf-8")
        title_path = None
        if rendered_title is not None:
            title_path = self.rendered_dir / f"{source_id}.title.txt"
            title_path.write_text(rendered_title, encoding="utf-8")

        metadata_path = self.metadata_dir / f"{source_id}.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "candidate": asdict(candidate),
                    "mode": "dry-run",
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return DownloadedAsset(
            source_id=source_id,
            source_url=candidate.url,
            file_path=Path(""),
            metadata_path=metadata_path,
            rendered_caption_path=caption_path,
            rendered_title_path=title_path,
            provider_metadata={},
        )

    def _attach_rendered_outputs(
        self,
        asset: DownloadedAsset,
        candidate: VideoCandidate,
        rendered_caption: str,
        rendered_title: str | None,
    ) -> DownloadedAsset:
        caption_path = self.rendered_dir / f"{asset.source_id}.caption.txt"
        caption_path.write_text(rendered_caption, encoding="utf-8")

        title_path = None
        if rendered_title is not None:
            title_path = self.rendered_dir / f"{asset.source_id}.title.txt"
            title_path.write_text(rendered_title, encoding="utf-8")

        combined_metadata = {
            "candidate": asdict(candidate),
            "asset": {
                "source_id": asset.source_id,
                "source_url": asset.source_url,
                "file_path": str(asset.file_path),
                "rendered_caption_path": str(caption_path),
                "rendered_title_path": str(title_path) if title_path else None,
            },
            "provider_metadata": asset.provider_metadata,
        }
        asset.metadata_path.write_text(
            json.dumps(combined_metadata, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return replace(
            asset,
            rendered_caption_path=caption_path,
            rendered_title_path=title_path,
        )

    def _select_candidates_for_keyword(
        self,
        candidates: list[VideoCandidate],
        *,
        reserved_source_ids: set[str],
    ) -> tuple[list[VideoCandidate], list[VideoCandidate], list[VideoCandidate]]:
        fresh_candidates: list[VideoCandidate] = []
        duplicate_candidates: list[VideoCandidate] = []
        over_duration_candidates: list[VideoCandidate] = []
        for candidate in candidates:
            source_id = candidate_source_id(candidate)
            if source_id in reserved_source_ids or self.state_store.is_processed(candidate):
                duplicate_candidates.append(candidate)
                continue
            if (
                candidate.duration_seconds is not None
                and candidate.duration_seconds > self.max_video_duration_seconds
            ):
                over_duration_candidates.append(candidate)
                continue
            fresh_candidates.append(candidate)

        selected = self._weighted_select_candidates(fresh_candidates, self.top_n)
        reserved_source_ids.update(candidate_source_id(candidate) for candidate in selected)
        self.logger.info(
            "Selected %s random unprocessed candidates from pool of %s (%s skipped as duplicates, %s skipped as over-duration)",
            len(selected),
            len(candidates),
            len(duplicate_candidates),
            len(over_duration_candidates),
        )
        return selected, duplicate_candidates, over_duration_candidates

    def _weighted_select_candidates(
        self,
        fresh_candidates: list[VideoCandidate],
        count: int,
    ) -> list[VideoCandidate]:
        remaining = list(fresh_candidates)
        selected: list[VideoCandidate] = []
        while remaining and len(selected) < count:
            weights = [self._candidate_selection_weight(candidate) for candidate in remaining]
            total_weight = sum(weights)
            if total_weight <= 0:
                index = random.randrange(len(remaining))
            else:
                cursor = random.uniform(0, total_weight)
                index = 0
                for idx, weight in enumerate(weights):
                    cursor -= weight
                    if cursor <= 0:
                        index = idx
                        break
            selected.append(remaining.pop(index))
        return selected

    def _candidate_selection_weight(self, candidate: VideoCandidate) -> float:
        weight = 1.0

        if candidate.duration_seconds is not None:
            if candidate.duration_seconds <= 180:
                weight += 7.0
            elif candidate.duration_seconds <= 300:
                weight += 3.5
            elif candidate.duration_seconds <= 600:
                weight += 1.0
            else:
                weight = max(0.4, weight - 0.5)

        if candidate.like_count is not None and candidate.like_count > 0:
            weight += min(math.log10(candidate.like_count + 1) * 2.5, 8.0)

        published_at = self._parse_candidate_datetime(candidate.published_at)
        discovered_at = self._parse_candidate_datetime(candidate.discovered_at)
        if published_at is not None and discovered_at is not None:
            age_hours = max((discovered_at - published_at).total_seconds() / 3600, 0)
            if age_hours <= 24:
                weight += 8.0
            elif age_hours <= 24 * 7:
                weight += 5.5
            elif age_hours <= 24 * 30:
                weight += 3.0
            elif age_hours <= 24 * 90:
                weight += 1.5

        return max(weight, 0.1)

    @staticmethod
    def _parse_candidate_datetime(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _maybe_delete_downloaded_video(
        self,
        asset: DownloadedAsset,
        publish_result,
    ) -> bool:
        if not self.delete_video_after_publish:
            return False
        if publish_result.status not in {"published", "already_posted"}:
            return False
        if not asset.file_path or not asset.file_path.exists():
            return False

        asset.file_path.unlink()
        self.logger.info(
            "Deleted local video after Instagram publish result %s: %s",
            publish_result.status,
            asset.file_path,
        )
        return True
