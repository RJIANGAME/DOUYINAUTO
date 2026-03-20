import logging
from pathlib import Path

from douyinauto.models import DownloadedAsset, PublishResult, VideoCandidate
from douyinauto.pipeline import AutomationPipeline
from douyinauto.state import ProcessedStateStore


class FakeSearchProvider:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def search(self, keyword: str, limit: int):
        return [
            VideoCandidate(
                platform="douyin",
                keyword=keyword,
                douyin_video_id="111",
                url="https://www.douyin.com/video/111",
                author="alice",
                title=f"title for {keyword}",
                discovered_at="2026-01-01T00:00:00+00:00",
            )
        ]


class FakeDownloader:
    def __init__(self, root: Path) -> None:
        self.root = root

    def download(self, candidate: VideoCandidate) -> DownloadedAsset:
        metadata_path = self.root / "output" / "metadata" / "111.json"
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        metadata_path.write_text("{}", encoding="utf-8")
        video_path = self.root / "output" / "videos" / "111.mp4"
        video_path.parent.mkdir(parents=True, exist_ok=True)
        video_path.write_bytes(b"video")
        return DownloadedAsset(
            source_id="111",
            source_url=candidate.url,
            file_path=video_path,
            metadata_path=metadata_path,
            provider_metadata={"provider": "fake"},
        )


class FakePublisher:
    def publish(self, asset, *, caption_text: str, title_text: str | None):
        return PublishResult(status="stubbed", message="ok")


class FakePublishedPublisher:
    def publish(self, asset, *, caption_text: str, title_text: str | None):
        return PublishResult(status="published", message="posted")


def test_pipeline_dry_run_writes_rendered_and_metadata_files(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "keywords.txt").write_text("cats", encoding="utf-8")
    (input_dir / "caption_template.txt").write_text(
        "[title] by [author] from [keyword]",
        encoding="utf-8",
    )
    (input_dir / "title_template.txt").write_text("[title]", encoding="utf-8")

    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=ProcessedStateStore(tmp_path / "state", tmp_path / "logs"),
        logger=logging.getLogger("pipeline-test"),
        top_n=5,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )

    manifest = pipeline.run(dry_run=True, run_id="run1")

    assert manifest["items"][0]["status"] == "prepared"
    assert (tmp_path / "output" / "rendered" / "111.caption.txt").exists()
    assert (tmp_path / "output" / "metadata" / "111.json").exists()


def test_pipeline_live_run_marks_duplicate_on_second_execution(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "keywords.txt").write_text("cats", encoding="utf-8")
    (input_dir / "caption_template.txt").write_text("[title]", encoding="utf-8")
    (input_dir / "title_template.txt").write_text("[title]", encoding="utf-8")

    state_store = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=state_store,
        logger=logging.getLogger("pipeline-test-live"),
        top_n=5,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )

    first = pipeline.run(dry_run=False, run_id="run1")
    second = pipeline.run(dry_run=False, run_id="run2")

    assert first["items"][0]["status"] == "downloaded"
    assert second["items"][0]["status"] == "skipped_duplicate"


def test_dry_run_does_not_mark_candidate_as_processed(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "keywords.txt").write_text("cats", encoding="utf-8")
    (input_dir / "caption_template.txt").write_text("[title]", encoding="utf-8")
    (input_dir / "title_template.txt").write_text("[title]", encoding="utf-8")

    state_store = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=state_store,
        logger=logging.getLogger("pipeline-test-dry-run"),
        top_n=5,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )

    pipeline.run(dry_run=True, run_id="run1")
    live = pipeline.run(dry_run=False, run_id="run2")

    assert live["items"][0]["status"] == "downloaded"


def test_select_candidates_for_keyword_excludes_processed_items(tmp_path: Path) -> None:
    state_store = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    processed_candidate = VideoCandidate(
        platform="douyin",
        keyword="cats",
        douyin_video_id="processed",
        url="https://www.douyin.com/video/processed",
        author="alice",
        title="processed",
        discovered_at="2026-01-01T00:00:00+00:00",
    )
    state_store.mark_processed(
        processed_candidate,
        DownloadedAsset(
            source_id="processed",
            source_url=processed_candidate.url,
            file_path=tmp_path / "output" / "videos" / "processed.mp4",
            metadata_path=tmp_path / "output" / "metadata" / "processed.json",
        ),
    )
    fresh_candidates = [
        VideoCandidate(
            platform="douyin",
            keyword="cats",
            douyin_video_id=str(index),
            url=f"https://www.douyin.com/video/{index}",
            author="alice",
            title=f"title-{index}",
            discovered_at="2026-01-01T00:00:00+00:00",
        )
        for index in range(3)
    ]
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=state_store,
        logger=logging.getLogger("pipeline-test-select"),
        top_n=2,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )

    selected, duplicates, over_duration = pipeline._select_candidates_for_keyword(
        [processed_candidate, *fresh_candidates],
        reserved_source_ids=set(),
    )

    assert len(selected) == 2
    assert all(candidate.douyin_video_id != "processed" for candidate in selected)
    assert len(duplicates) == 1
    assert len(over_duration) == 0


def test_pipeline_deletes_local_video_after_successful_publish(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "keywords.txt").write_text("cats", encoding="utf-8")
    (input_dir / "caption_template.txt").write_text("[title]", encoding="utf-8")
    (input_dir / "title_template.txt").write_text("[title]", encoding="utf-8")

    state_store = ProcessedStateStore(tmp_path / "state", tmp_path / "logs")
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublishedPublisher(),
        state_store=state_store,
        logger=logging.getLogger("pipeline-test-delete"),
        top_n=1,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )

    manifest = pipeline.run(dry_run=False, run_id="run1")

    assert manifest["items"][0]["publish_status"] == "published"
    assert manifest["items"][0]["file_deleted_after_publish"] is True
    assert not (tmp_path / "output" / "videos" / "111.mp4").exists()


def test_candidate_selection_weight_prefers_newer_shorter_and_more_liked(tmp_path: Path) -> None:
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=ProcessedStateStore(tmp_path / "state", tmp_path / "logs"),
        logger=logging.getLogger("pipeline-test-weights"),
        top_n=1,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )
    strong_candidate = VideoCandidate(
        platform="douyin",
        keyword="cats",
        douyin_video_id="strong",
        url="https://www.douyin.com/video/strong",
        author="alice",
        title="strong",
        discovered_at="2026-03-20T12:00:00+00:00",
        like_count=120_000,
        duration_seconds=95,
        published_at="2026-03-20T08:00:00+00:00",
        published_label="4小时前",
    )
    weak_candidate = VideoCandidate(
        platform="douyin",
        keyword="cats",
        douyin_video_id="weak",
        url="https://www.douyin.com/video/weak",
        author="alice",
        title="weak",
        discovered_at="2026-03-20T12:00:00+00:00",
        like_count=120,
        duration_seconds=520,
        published_at="2025-12-20T12:00:00+00:00",
        published_label="3个月前",
    )

    assert pipeline._candidate_selection_weight(strong_candidate) > pipeline._candidate_selection_weight(
        weak_candidate
    )


def test_select_candidates_for_keyword_skips_over_duration_items(tmp_path: Path) -> None:
    pipeline = AutomationPipeline(
        root_dir=tmp_path,
        search_provider=FakeSearchProvider(),
        downloader=FakeDownloader(tmp_path),
        publisher=FakePublisher(),
        state_store=ProcessedStateStore(tmp_path / "state", tmp_path / "logs"),
        logger=logging.getLogger("pipeline-test-duration-filter"),
        top_n=2,
        candidate_pool_multiplier=5,
        max_video_duration_seconds=180,
        delete_video_after_publish=True,
    )
    long_candidate = VideoCandidate(
        platform="douyin",
        keyword="cats",
        douyin_video_id="long",
        url="https://www.douyin.com/video/long",
        author="alice",
        title="long",
        discovered_at="2026-03-20T12:00:00+00:00",
        duration_seconds=488,
    )
    short_candidate = VideoCandidate(
        platform="douyin",
        keyword="cats",
        douyin_video_id="short",
        url="https://www.douyin.com/video/short",
        author="alice",
        title="short",
        discovered_at="2026-03-20T12:00:00+00:00",
        duration_seconds=45,
    )

    selected, duplicates, over_duration = pipeline._select_candidates_for_keyword(
        [long_candidate, short_candidate],
        reserved_source_ids=set(),
    )

    assert [candidate.douyin_video_id for candidate in selected] == ["short"]
    assert duplicates == []
    assert [candidate.douyin_video_id for candidate in over_duration] == ["long"]
