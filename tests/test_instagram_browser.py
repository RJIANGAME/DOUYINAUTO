from douyinauto.models import DownloadedAsset
from pathlib import Path

from douyinauto.publishers.instagram_browser import InstagramBrowserPublisher


def test_instagram_login_detection() -> None:
    assert InstagramBrowserPublisher.is_login_screen("Log in to Instagram")
    assert InstagramBrowserPublisher.is_login_screen(
        "Phone number, username, or email Password"
    )
    assert not InstagramBrowserPublisher.is_login_screen("Create a new post")


def test_instagram_publisher_initializes_profile_dir(tmp_path: Path) -> None:
    publisher = InstagramBrowserPublisher(
        profile_dir=tmp_path / "ig-profile",
        headless=False,
        timeout_seconds=120,
        duplicate_scan_count=12,
        logger=_SilentLogger(),
    )

    assert publisher.profile_dir.exists()


def test_instagram_caption_signature_normalizes_whitespace() -> None:
    signature = InstagramBrowserPublisher.caption_signature(
        "Hello   world\n\nfrom   caption  "
    )

    assert signature == "hello world from caption"


def test_instagram_upload_error_detection() -> None:
    assert InstagramBrowserPublisher.looks_like_upload_error(
        "Upload failed. Only images can be posted."
    )
    assert not InstagramBrowserPublisher.looks_like_upload_error(
        "Your reel has been shared"
    )


def test_instagram_share_success_detection() -> None:
    assert InstagramBrowserPublisher.looks_like_share_success(
        "Your reel has been shared"
    )
    assert not InstagramBrowserPublisher.looks_like_share_success(
        "Write a caption..."
    )


def test_instagram_video_file_detection() -> None:
    assert InstagramBrowserPublisher.is_video_file(Path("video.mp4"))
    assert not InstagramBrowserPublisher.is_video_file(Path("image.jpg"))


def test_instagram_publish_uses_rendered_caption_file_when_present(tmp_path: Path) -> None:
    publisher = InstagramBrowserPublisher(
        profile_dir=tmp_path / "ig-profile",
        headless=False,
        timeout_seconds=120,
        duplicate_scan_count=12,
        logger=_SilentLogger(),
    )
    caption_path = tmp_path / "output" / "rendered" / "123.caption.txt"
    caption_path.parent.mkdir(parents=True, exist_ok=True)
    caption_path.write_text("caption from template file", encoding="utf-8")
    asset = DownloadedAsset(
        source_id="123",
        source_url="https://www.douyin.com/video/123",
        file_path=tmp_path / "output" / "videos" / "123.mp4",
        metadata_path=tmp_path / "output" / "metadata" / "123.json",
        rendered_caption_path=caption_path,
    )

    resolved = publisher._resolve_caption_text(asset, "different runtime caption")

    assert resolved == "caption from template file"


def test_instagram_publish_falls_back_when_rendered_caption_file_missing(tmp_path: Path) -> None:
    publisher = InstagramBrowserPublisher(
        profile_dir=tmp_path / "ig-profile",
        headless=False,
        timeout_seconds=120,
        duplicate_scan_count=12,
        logger=_SilentLogger(),
    )
    asset = DownloadedAsset(
        source_id="123",
        source_url="https://www.douyin.com/video/123",
        file_path=tmp_path / "output" / "videos" / "123.mp4",
        metadata_path=tmp_path / "output" / "metadata" / "123.json",
        rendered_caption_path=tmp_path / "output" / "rendered" / "missing.caption.txt",
    )

    resolved = publisher._resolve_caption_text(asset, "runtime caption")

    assert resolved == "runtime caption"


class _SilentLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None
