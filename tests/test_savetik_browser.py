from pathlib import Path

from douyinauto.downloaders.savetik_browser import SaveTikBrowserDownloader


def test_savetik_antibot_marker_detection() -> None:
    assert SaveTikBrowserDownloader.has_antibot_marker("Just a moment...")
    assert SaveTikBrowserDownloader.has_antibot_marker(
        "Enable JavaScript and cookies to continue"
    )
    assert not SaveTikBrowserDownloader.has_antibot_marker("Download TikTok videos")


def test_savetik_search_error_detection() -> None:
    assert SaveTikBrowserDownloader.looks_like_search_error(
        "No data found. Please try again."
    )
    assert SaveTikBrowserDownloader.looks_like_search_error(
        "You have performed the action too quickly. Please slow down!"
    )
    assert SaveTikBrowserDownloader.looks_like_search_error(
        "Video not found. Maybe the video is private or blocked."
    )
    assert not SaveTikBrowserDownloader.looks_like_search_error("Download MP4 HD")


def test_savetik_retryable_search_error_detection() -> None:
    assert SaveTikBrowserDownloader.looks_like_retryable_search_error(
        "Video not found. Maybe the video is private or blocked."
    )
    assert not SaveTikBrowserDownloader.looks_like_retryable_search_error(
        "No data found. Please try again."
    )


def test_savetik_download_option_scoring_prefers_mp4_download_links(tmp_path: Path) -> None:
    downloader = SaveTikBrowserDownloader(
        profile_dir=tmp_path / "profile",
        headless=False,
        timeout_seconds=10,
        retry_attempts=3,
        retry_wait_seconds=15,
        videos_dir=tmp_path / "videos",
        metadata_dir=tmp_path / "metadata",
        logger=_SilentLogger(),
    )

    high_score = downloader.score_download_option(
        "Download MP4",
        "https://cdn.example.com/video.mp4?download=1",
    )
    low_score = downloader.score_download_option(
        "Home",
        "https://savetik.co/en2",
    )

    assert high_score > low_score


def test_savetik_scoring_penalizes_mp3_and_home_links(tmp_path: Path) -> None:
    downloader = SaveTikBrowserDownloader(
        profile_dir=tmp_path / "profile",
        headless=False,
        timeout_seconds=10,
        retry_attempts=3,
        retry_wait_seconds=15,
        videos_dir=tmp_path / "videos",
        metadata_dir=tmp_path / "metadata",
        logger=_SilentLogger(),
    )

    mp3_score = downloader.score_download_option(
        "Download TikTok MP3",
        "https://savetik.co/en/tiktok-mp3-downloader",
    )
    video_score = downloader.score_download_option(
        "Download HD MP4",
        "https://cdn.example.com/video.mp4?download=1",
    )
    loop_score = downloader.score_download_option(
        "Back to downloader",
        "https://savetik.co/en2",
    )

    assert video_score > mp3_score
    assert loop_score < 0


def test_savetik_scoring_penalizes_instruction_links_and_prefers_snapcdn(tmp_path: Path) -> None:
    downloader = SaveTikBrowserDownloader(
        profile_dir=tmp_path / "profile",
        headless=False,
        timeout_seconds=10,
        retry_attempts=3,
        retry_wait_seconds=15,
        videos_dir=tmp_path / "videos",
        metadata_dir=tmp_path / "metadata",
        logger=_SilentLogger(),
    )

    instruction_score = downloader.score_download_option(
        "see instructions here",
        "https://savetik.co/en/tiktok-downloader-on-iphone",
    )
    snapcdn_score = downloader.score_download_option(
        "Download MP4 HD",
        "https://dl.snapcdn.app/get?token=abc123",
    )

    assert instruction_score < 0
    assert snapcdn_score > 100


def test_savetik_blocks_common_ad_requests(tmp_path: Path) -> None:
    downloader = SaveTikBrowserDownloader(
        profile_dir=tmp_path / "profile",
        headless=False,
        timeout_seconds=10,
        retry_attempts=3,
        retry_wait_seconds=15,
        videos_dir=tmp_path / "videos",
        metadata_dir=tmp_path / "metadata",
        logger=_SilentLogger(),
    )

    assert downloader.should_block_request(
        "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js",
        "script",
    )
    assert downloader.should_block_request(
        "https://cdn.example.com/banner-popup.css",
        "stylesheet",
    )
    assert not downloader.should_block_request(
        "https://dl.snapcdn.app/get?token=abc123",
        "document",
    )


class _SilentLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None
