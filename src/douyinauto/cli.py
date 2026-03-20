from __future__ import annotations

import argparse
import os
from pathlib import Path

from douyinauto.config import AppSettings, load_settings
from douyinauto.downloaders.apify import ApifyDownloaderAdapter
from douyinauto.downloaders.savetik_browser import SaveTikBrowserDownloader
from douyinauto.logging_utils import create_logger
from douyinauto.pipeline import AutomationPipeline
from douyinauto.providers.douyin import DouyinSearchProvider
from douyinauto.publishers.instagram_browser import InstagramBrowserPublisher
from douyinauto.state import ProcessedStateStore
from douyinauto.utils import ensure_directory, utc_timestamp


def main() -> int:
    parser = argparse.ArgumentParser(description="Douyin automation skeleton")
    parser.add_argument(
        "--root",
        default=".",
        help="Project root containing input/, output/, state/, and logs/",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("session-init", help="Open persistent browser for manual Douyin login")
    subparsers.add_parser(
        "instagram-session-init",
        help="Open persistent browser for manual Instagram login",
    )
    subparsers.add_parser("dry-run", help="Search and render artifacts without downloading")
    subparsers.add_parser("run", help="Run the live download flow")
    args = parser.parse_args()

    root_dir = Path(args.root).resolve()
    settings = load_settings(root_dir / "input" / "settings.txt")
    run_id = utc_timestamp()
    logger = create_logger(root_dir / "logs", run_id)
    _ensure_runtime_dirs(root_dir, settings)

    provider = DouyinSearchProvider(
        profile_dir=root_dir / settings.browser_profile_dir,
        headless=settings.headless,
        post_verify_wait_seconds=settings.douyin_post_verify_wait_seconds,
        logger=logger,
    )
    publisher = (
        InstagramBrowserPublisher(
            profile_dir=root_dir / settings.instagram_profile_dir,
            headless=settings.headless,
            timeout_seconds=settings.instagram_publish_timeout_seconds,
            duplicate_scan_count=settings.instagram_duplicate_scan_count,
            logger=logger,
        )
        if settings.instagram_publish_enabled
        else _DisabledPublisher(logger)
    )

    if args.command == "session-init":
        provider.session_init()
        return 0
    if args.command == "instagram-session-init":
        if not settings.instagram_publish_enabled:
            logger.error("instagram_publish_enabled=false in input/settings.txt")
            return 2
        publisher.session_init()
        return 0

    state_store = ProcessedStateStore(root_dir / "state", root_dir / "logs")

    if args.command == "run":
        if settings.downloader_backend == "apify":
            token = os.environ.get("APIFY_TOKEN")
            if not token:
                logger.error("APIFY_TOKEN is required when downloader_backend=apify")
                return 2
            downloader = ApifyDownloaderAdapter(
                token=token,
                actor=settings.apify_actor,
                timeout_seconds=settings.download_timeout_seconds,
                videos_dir=root_dir / "output" / "videos",
                metadata_dir=root_dir / "output" / "metadata",
                logger=logger,
            )
        elif settings.downloader_backend == "savetik_browser":
            downloader = SaveTikBrowserDownloader(
                profile_dir=root_dir / settings.browser_profile_dir,
                headless=settings.headless,
                timeout_seconds=settings.download_timeout_seconds,
                retry_attempts=settings.savetik_retry_attempts,
                retry_wait_seconds=settings.savetik_retry_wait_seconds,
                videos_dir=root_dir / "output" / "videos",
                metadata_dir=root_dir / "output" / "metadata",
                logger=logger,
            )
        else:
            logger.error(
                "Unsupported downloader_backend=%s. Use apify or savetik_browser.",
                settings.downloader_backend,
            )
            return 2
    else:
        downloader = _DryRunDownloaderPlaceholder()

    pipeline = AutomationPipeline(
        root_dir=root_dir,
        search_provider=provider,
        downloader=downloader,
        publisher=publisher,
        state_store=state_store,
        logger=logger,
        top_n=settings.top_n,
        candidate_pool_multiplier=settings.candidate_pool_multiplier,
        max_video_duration_seconds=settings.max_video_duration_seconds,
        delete_video_after_publish=settings.delete_video_after_instagram_publish,
    )
    pipeline.run(dry_run=args.command == "dry-run", run_id=run_id)
    logger.info("Completed command: %s", args.command)
    return 0


def _ensure_runtime_dirs(root_dir: Path, settings: AppSettings) -> None:
    ensure_directory(root_dir / "input")
    ensure_directory(root_dir / "output" / "videos")
    ensure_directory(root_dir / "output" / "metadata")
    ensure_directory(root_dir / "output" / "rendered")
    ensure_directory(root_dir / "state")
    ensure_directory(root_dir / settings.browser_profile_dir)
    ensure_directory(root_dir / settings.instagram_profile_dir)
    ensure_directory(root_dir / "logs")


class _DryRunDownloaderPlaceholder:
    def download(self, candidate):
        raise RuntimeError(f"Dry run should not call downloader for {candidate.url}")


class _DisabledPublisher:
    def __init__(self, logger) -> None:
        self.logger = logger

    def publish(self, asset, *, caption_text: str, title_text: str | None):
        self.logger.info(
            "Instagram publishing disabled for %s. No upload performed.",
            asset.source_id,
        )
        from douyinauto.models import PublishResult

        return PublishResult(status="disabled", message="Instagram publishing disabled")
