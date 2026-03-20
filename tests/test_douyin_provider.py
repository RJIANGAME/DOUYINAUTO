from datetime import datetime, timezone
from pathlib import Path

from douyinauto.providers.douyin import DouyinSearchProvider


def test_parse_duration_seconds_handles_common_formats() -> None:
    assert DouyinSearchProvider._parse_duration_seconds("2:59", []) == 179
    assert DouyinSearchProvider._parse_duration_seconds("1:02:03", []) == 3723


def test_parse_like_count_handles_chinese_and_short_units() -> None:
    assert DouyinSearchProvider._parse_like_count("1.2万赞", []) == 12_000
    assert DouyinSearchProvider._parse_like_count("3.5k likes", []) == 3_500


def test_parse_published_at_handles_relative_labels() -> None:
    reference_time = datetime(2026, 3, 20, 12, 0, tzinfo=timezone.utc).isoformat()

    published_at = DouyinSearchProvider._parse_published_at("3小时前", [], reference_time)

    assert published_at is not None
    assert datetime.fromisoformat(published_at) == datetime(
        2026, 3, 20, 9, 0, tzinfo=timezone.utc
    )


def test_build_candidates_strips_duration_likes_and_publish_lines() -> None:
    provider = DouyinSearchProvider(
        profile_dir=Path("."),
        headless=False,
        logger=_SilentLogger(),
    )

    candidates = provider._build_candidates(
        [
            {
                "href": "https://www.douyin.com/video/7497177401044192563",
                "title": "00:10\n5.5万\n每次等热点过去了才想起来发… 一只妖妹敢不敢再2G网一点😭 #原神 #神里绫华 #cos\n@一只妖妹\n10月前",
                "author": "",
                "lines": [],
                "durationText": "",
                "publishText": "",
                "likeText": "",
            }
        ],
        "cosplay",
        5,
    )

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.title == "每次等热点过去了才想起来发… 一只妖妹敢不敢再2G网一点😭 #原神 #神里绫华 #cos"
    assert candidate.author == "一只妖妹"
    assert candidate.duration_seconds == 10
    assert candidate.like_count == 55_000
    assert candidate.published_label == "10月前"


def test_build_candidates_skips_generic_he_ji_title_when_real_title_exists() -> None:
    provider = DouyinSearchProvider(
        profile_dir=Path("."),
        headless=False,
        logger=_SilentLogger(),
    )

    candidates = provider._build_candidates(
        [
            {
                "href": "https://www.douyin.com/video/1234567890",
                "title": "合集",
                "author": "",
                "lines": ["合集", "真正的标题 #cosplay", "@作者A", "2天前"],
                "durationText": "",
                "publishText": "",
                "likeText": "",
            }
        ],
        "cosplay",
        5,
    )

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.title == "真正的标题 #cosplay"
    assert candidate.author == "作者A"


class _SilentLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None
