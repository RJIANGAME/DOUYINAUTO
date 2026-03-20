from pathlib import Path

from douyinauto.config import load_keywords, load_settings


def test_load_settings_parses_known_keys(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.txt"
    settings_path.write_text(
        "\n".join(
            [
                "top_n=7",
                "headless=true",
                "browser_profile_dir=state/custom-profile",
                "douyin_post_verify_wait_seconds=15",
                "candidate_pool_multiplier=7",
                "downloader_backend=savetik_browser",
                "apify_actor=tester/actor",
                "download_timeout_seconds=55",
                "savetik_retry_attempts=4",
                "savetik_retry_wait_seconds=22",
                "max_video_duration_seconds=150",
                "instagram_publish_enabled=true",
                "instagram_profile_dir=state/ig-profile",
                "instagram_publish_timeout_seconds=180",
                "instagram_duplicate_scan_count=9",
                "delete_video_after_instagram_publish=false",
            ]
        ),
        encoding="utf-8",
    )

    settings = load_settings(settings_path)

    assert settings.top_n == 7
    assert settings.headless is True
    assert settings.browser_profile_dir == "state/custom-profile"
    assert settings.douyin_post_verify_wait_seconds == 15
    assert settings.candidate_pool_multiplier == 7
    assert settings.downloader_backend == "savetik_browser"
    assert settings.apify_actor == "tester/actor"
    assert settings.download_timeout_seconds == 55
    assert settings.savetik_retry_attempts == 4
    assert settings.savetik_retry_wait_seconds == 22
    assert settings.max_video_duration_seconds == 150
    assert settings.instagram_publish_enabled is True
    assert settings.instagram_profile_dir == "state/ig-profile"
    assert settings.instagram_publish_timeout_seconds == 180
    assert settings.instagram_duplicate_scan_count == 9
    assert settings.delete_video_after_instagram_publish is False


def test_load_keywords_ignores_blanks_comments_and_duplicates(tmp_path: Path) -> None:
    keywords_path = tmp_path / "keywords.txt"
    keywords_path.write_text(
        "\n".join(["", "# comment", "cat", "dog", "cat", "  ", "bird"]),
        encoding="utf-8",
    )

    keywords = load_keywords(keywords_path)

    assert keywords == ["cat", "dog", "bird"]
