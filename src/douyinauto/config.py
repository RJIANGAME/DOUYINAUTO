from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class AppSettings:
    top_n: int = 5
    headless: bool = False
    browser_profile_dir: str = "state/browser-profile"
    douyin_post_verify_wait_seconds: int = 15
    candidate_pool_multiplier: int = 5
    downloader_backend: str = "apify"
    apify_actor: str = "easyapi/douyin-video-downloader"
    download_timeout_seconds: int = 120
    savetik_retry_attempts: int = 3
    savetik_retry_wait_seconds: int = 15
    max_video_duration_seconds: int = 180
    instagram_publish_enabled: bool = True
    instagram_profile_dir: str = "state/instagram-profile"
    instagram_publish_timeout_seconds: int = 240
    instagram_duplicate_scan_count: int = 12
    delete_video_after_instagram_publish: bool = True

    @classmethod
    def from_mapping(cls, raw: dict[str, object]) -> "AppSettings":
        return cls(
            top_n=int(raw.get("top_n", cls.top_n)),
            headless=_parse_bool(raw.get("headless", cls.headless)),
            browser_profile_dir=str(raw.get("browser_profile_dir", cls.browser_profile_dir)),
            douyin_post_verify_wait_seconds=int(
                raw.get(
                    "douyin_post_verify_wait_seconds",
                    cls.douyin_post_verify_wait_seconds,
                )
            ),
            candidate_pool_multiplier=int(
                raw.get(
                    "candidate_pool_multiplier",
                    cls.candidate_pool_multiplier,
                )
            ),
            downloader_backend=str(raw.get("downloader_backend", cls.downloader_backend)),
            apify_actor=str(raw.get("apify_actor", cls.apify_actor)),
            download_timeout_seconds=int(
                raw.get("download_timeout_seconds", cls.download_timeout_seconds)
            ),
            savetik_retry_attempts=int(
                raw.get("savetik_retry_attempts", cls.savetik_retry_attempts)
            ),
            savetik_retry_wait_seconds=int(
                raw.get("savetik_retry_wait_seconds", cls.savetik_retry_wait_seconds)
            ),
            max_video_duration_seconds=int(
                raw.get("max_video_duration_seconds", cls.max_video_duration_seconds)
            ),
            instagram_publish_enabled=_parse_bool(
                raw.get("instagram_publish_enabled", cls.instagram_publish_enabled)
            ),
            instagram_profile_dir=str(
                raw.get("instagram_profile_dir", cls.instagram_profile_dir)
            ),
            instagram_publish_timeout_seconds=int(
                raw.get(
                    "instagram_publish_timeout_seconds",
                    cls.instagram_publish_timeout_seconds,
                )
            ),
            instagram_duplicate_scan_count=int(
                raw.get(
                    "instagram_duplicate_scan_count",
                    cls.instagram_duplicate_scan_count,
                )
            ),
            delete_video_after_instagram_publish=_parse_bool(
                raw.get(
                    "delete_video_after_instagram_publish",
                    cls.delete_video_after_instagram_publish,
                )
            ),
        )


def load_settings(path: Path) -> AppSettings:
    raw: dict[str, object] = {}
    if not path.exists():
        return AppSettings()

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ValueError(f"Invalid settings line: {line!r}")
        key, value = stripped.split("=", 1)
        raw[key.strip()] = value.strip()
    return AppSettings.from_mapping(raw)


def load_keywords(path: Path) -> list[str]:
    if not path.exists():
        return []
    seen: set[str] = set()
    keywords: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped not in seen:
            seen.add(stripped)
            keywords.append(stripped)
    return keywords


def load_optional_template(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def _parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    return normalized in {"1", "true", "yes", "on"}
