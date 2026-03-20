from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType
from urllib.parse import quote

from douyinauto.models import VideoCandidate
from douyinauto.utils import ensure_directory, extract_douyin_video_id


class DouyinSearchProvider:
    GENERIC_TITLE_MARKERS = {
        "合集",
        "视频合集",
        "作品合集",
        "精选",
        "推荐",
    }

    ANTI_BOT_MARKERS = (
        "安全验证",
        "请完成下列验证后继续",
        "验证码",
        "异常访问",
        "请进行真人验证",
        "请完成安全验证",
        "请完成验证",
        "请拖动滑块",
        "滑块",
        "向右滑动",
        "按住滑块",
        "验证通过后继续",
        "访问受限",
        "风险",
        "verify",
        "captcha",
        "security verification",
        "complete verification",
    )

    def __init__(
        self,
        *,
        profile_dir: Path,
        headless: bool,
        logger,
        post_verify_wait_seconds: int = 15,
        max_search_attempts: int = 2,
    ) -> None:
        self.profile_dir = profile_dir
        self.headless = headless
        self.logger = logger
        self.post_verify_wait_seconds = post_verify_wait_seconds
        self.max_search_attempts = max_search_attempts
        self._playwright = None
        self._context = None

    def __enter__(self) -> "DouyinSearchProvider":
        self.open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def open(self) -> None:
        if self._context is not None:
            return
        ensure_directory(self.profile_dir)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e .[dev]` and "
                "`python -m playwright install chromium`."
            ) from exc
        self._playwright = sync_playwright().start()
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=self.headless,
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/123.0.0.0 Safari/537.36"
            ),
            args=["--disable-blink-features=AutomationControlled"],
        )

    def close(self) -> None:
        if self._context is not None:
            self._context.close()
            self._context = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def session_init(self) -> None:
        ensure_directory(self.profile_dir)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e .[dev]` and "
                "`python -m playwright install chromium`."
            ) from exc

        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=False,
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/123.0.0.0 Safari/537.36"
                ),
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
            self.logger.info(
                "Browser session opened with persistent profile at %s", self.profile_dir
            )
            self.logger.info(
                "Log into Douyin manually. When finished, close the browser window to save the session."
            )
            closed = {"value": False}
            context.on("close", lambda: closed.__setitem__("value", True))
            while not closed["value"]:
                time.sleep(1)

    def search(self, keyword: str, limit: int) -> list[VideoCandidate]:
        self.open()
        page = self._context.pages[0] if self._context.pages else self._context.new_page()
        page.set_default_timeout(30_000)
        search_url = f"https://www.douyin.com/search/{quote(keyword)}?type=video"
        candidates: list[VideoCandidate] = []

        for attempt in range(1, self.max_search_attempts + 1):
            challenge_seen = self._prepare_search_page(page, search_url, keyword)
            raw_items = self._extract_raw_items(page, max(limit * 3, limit))
            candidates = self._build_candidates(raw_items, keyword, limit)
            if candidates:
                self.logger.info(
                    "Found %s video candidates for keyword %s", len(candidates), keyword
                )
                return candidates

            state = self._inspect_page(page)
            if self.should_retry_same_keyword(
                challenge_seen=challenge_seen,
                candidates_found=len(candidates),
                attempt=attempt,
                max_attempts=self.max_search_attempts,
                blocked=self._looks_blocked(state),
            ):
                self.logger.warning(
                    "Retrying keyword %s after anti-bot verification/empty result "
                    "(attempt %s/%s).",
                    keyword,
                    attempt + 1,
                    self.max_search_attempts,
                )
                continue
            break

        self.logger.info(
            "Found %s video candidates for keyword %s", len(candidates), keyword
        )
        return candidates

    @classmethod
    def has_antibot_marker(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker.lower() in lowered for marker in cls.ANTI_BOT_MARKERS)

    @staticmethod
    def should_retry_same_keyword(
        *,
        challenge_seen: bool,
        candidates_found: int,
        attempt: int,
        max_attempts: int,
        blocked: bool,
    ) -> bool:
        if attempt >= max_attempts:
            return False
        if candidates_found > 0:
            return False
        return challenge_seen or blocked

    def _prepare_search_page(self, page, search_url: str, keyword: str) -> bool:
        challenge_seen = False
        page.goto(search_url, wait_until="domcontentloaded")
        challenge_seen = self._wait_for_antibot_clear(page, keyword) or challenge_seen
        page.wait_for_timeout(3000)
        for _ in range(3):
            page.mouse.wheel(0, 1400)
            page.wait_for_timeout(900)
            challenge_seen = self._wait_for_antibot_clear(page, keyword) or challenge_seen
        return challenge_seen

    def _extract_raw_items(self, page, max_count: int) -> list[dict[str, object]]:
        return page.evaluate(
            r"""
            (maxCount) => {
              const anchors = Array.from(document.querySelectorAll('a[href*="/video/"]'));
              const out = [];
              const seen = new Set();
              for (const anchor of anchors) {
                const href = anchor.href || anchor.getAttribute('href');
                if (!href || seen.has(href)) continue;
                seen.add(href);
                const card = anchor.closest('li, article, [data-e2e], .card, .search-result-item') || anchor.parentElement;
                const lines = (card?.innerText || anchor.innerText || '')
                  .split('\\n')
                  .map((line) => line.trim())
                  .filter(Boolean);
                const anchorTitle = (anchor.getAttribute('title') || '').trim();
                const title =
                  (anchorTitle && !/[\r\n]/.test(anchorTitle) ? anchorTitle : '') ||
                  lines.find((line) => line.length > 6 && !line.startsWith('@')) ||
                  lines[0] ||
                  '';
                const authorLine =
                  lines.find((line) => line.startsWith('@')) ||
                  lines.find((line) => line.length > 0 && line.length < 50 && line !== title) ||
                  '';
                const durationText =
                  lines.find((line) => /^(?:\d{1,2}:)?\d{1,2}:\d{2}$/.test(line)) ||
                  '';
                const publishText =
                  lines.find(
                    (line) =>
                      /(刚刚|昨天|前天|\d+\s*(秒|分钟|小时|天|周|个月|月|年)前|\d+\s*(seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s+ago|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2})/i.test(line)
                  ) || '';
                const likeText =
                  lines.find(
                    (line) =>
                      /(\d[\d.,]*\s*(?:万|亿|w|k|m)?)(?:\s*(赞|点赞|likes?))?$/i.test(line) &&
                      line !== durationText &&
                      line !== publishText &&
                      !line.startsWith('@')
                  ) || '';
                out.push({
                  href,
                  title,
                  author: authorLine.replace(/^@+/, ''),
                  lines,
                  durationText,
                  publishText,
                  likeText,
                });
                if (out.length >= maxCount) break;
              }
              return out;
            }
            """,
            max_count,
        )

    def _build_candidates(
        self,
        raw_items: list[dict[str, object]],
        keyword: str,
        limit: int,
    ) -> list[VideoCandidate]:
        discovered_at = datetime.now(timezone.utc).isoformat()
        candidates: list[VideoCandidate] = []
        seen_urls: set[str] = set()
        for item in raw_items:
            url = item.get("href", "")
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            lines = self._normalize_card_lines(item)
            title = self._extract_title(
                lines,
                fallback_title=str(item.get("title") or ""),
                keyword=keyword,
            )
            author = self._extract_author(
                lines,
                fallback_author=str(item.get("author") or ""),
            )
            duration_text = str(item.get("durationText") or "").strip()
            publish_text = str(item.get("publishText") or "").strip()
            like_text = str(item.get("likeText") or "").strip()
            duration_seconds = self._parse_duration_seconds(duration_text, lines)
            like_count = self._parse_like_count(like_text, lines)
            published_at = self._parse_published_at(publish_text, lines, discovered_at)
            published_label = (
                publish_text
                if self._looks_like_publish_text(publish_text)
                else self._find_publish_label(lines)
            )
            candidates.append(
                VideoCandidate(
                    platform="douyin",
                    keyword=keyword,
                    douyin_video_id=extract_douyin_video_id(url),
                    url=url,
                    author=author,
                    title=title,
                    discovered_at=discovered_at,
                    like_count=like_count,
                    duration_seconds=duration_seconds,
                    published_at=published_at,
                    published_label=published_label,
                )
            )
            if len(candidates) >= limit:
                break
        return candidates

    @classmethod
    def _normalize_card_lines(cls, item: dict[str, object]) -> list[str]:
        raw_values: list[str] = []
        for key in ("title", "author", "durationText", "publishText", "likeText"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                raw_values.append(value)
        for line in item.get("lines") or []:
            text = str(line or "").strip()
            if text:
                raw_values.append(text)

        normalized: list[str] = []
        seen: set[str] = set()
        for value in raw_values:
            for part in str(value).splitlines():
                line = part.strip()
                if not line or line in seen:
                    continue
                seen.add(line)
                normalized.append(line)
        return normalized

    @classmethod
    def _extract_title(
        cls,
        lines: list[str],
        *,
        fallback_title: str,
        keyword: str,
    ) -> str:
        fallback_lines = cls._normalize_card_lines({"title": fallback_title})
        if len(fallback_lines) == 1 and cls._is_content_title_line(fallback_lines[0]):
            return fallback_lines[0]
        for line in lines:
            if cls._is_content_title_line(line):
                return line
        return fallback_lines[0] if fallback_lines else keyword

    @classmethod
    def _extract_author(
        cls,
        lines: list[str],
        *,
        fallback_author: str,
    ) -> str:
        for line in lines:
            if line.startswith("@"):
                return line.lstrip("@").strip() or "unknown"
        fallback_lines = cls._normalize_card_lines({"author": fallback_author})
        for line in fallback_lines:
            if line.startswith("@"):
                return line.lstrip("@").strip() or "unknown"
            if cls._is_plain_author_line(line):
                return line
        return "unknown"

    @classmethod
    def _is_content_title_line(cls, line: str) -> bool:
        text = line.strip()
        if not text:
            return False
        if text.startswith("@"):
            return False
        if cls._looks_like_generic_title(text):
            return False
        if cls._is_duration_text(text):
            return False
        if cls._looks_like_publish_text(text):
            return False
        if cls._looks_like_like_text(text):
            return False
        return True

    @classmethod
    def _looks_like_generic_title(cls, text: str) -> bool:
        normalized = text.strip().lower()
        if not normalized:
            return False
        if normalized in {marker.lower() for marker in cls.GENERIC_TITLE_MARKERS}:
            return True
        if len(normalized) <= 6 and normalized.endswith("合集"):
            return True
        return False

    @staticmethod
    def _is_plain_author_line(line: str) -> bool:
        text = line.strip()
        if not text or "\n" in text or len(text) > 60:
            return False
        return True

    @staticmethod
    def _is_duration_text(text: str) -> bool:
        return bool(re.fullmatch(r"(?:\d{1,2}:)?\d{1,2}:\d{2}", text.strip()))

    @classmethod
    def _looks_like_publish_text(cls, text: str) -> bool:
        return cls._parse_publish_text(text, datetime.now(timezone.utc)) is not None

    @classmethod
    def _looks_like_like_text(cls, text: str) -> bool:
        normalized = text.strip()
        if not normalized:
            return False
        if cls._is_duration_text(normalized):
            return False
        lowered = normalized.lower()
        if any(marker in lowered for marker in ("赞", "点赞", "like", "likes")):
            return cls._parse_like_count(normalized, []) is not None
        return bool(re.fullmatch(r"\d[\d,\.]*\s*(?:亿|万|w|k|m)?", lowered))

    @classmethod
    def _find_publish_label(cls, lines: list[str]) -> str | None:
        for line in lines:
            if cls._looks_like_publish_text(line):
                return line
        return None

    @staticmethod
    def _parse_duration_seconds(primary_text: str, lines: list[str]) -> int | None:
        candidates = [primary_text, *lines]
        for candidate in candidates:
            text = str(candidate or "").strip()
            if not DouyinSearchProvider._is_duration_text(text):
                continue
            parts = [int(part) for part in text.split(":")]
            if len(parts) == 2:
                minutes, seconds = parts
                return minutes * 60 + seconds
            if len(parts) == 3:
                hours, minutes, seconds = parts
                return hours * 3600 + minutes * 60 + seconds
        return None

    @staticmethod
    def _parse_like_count(primary_text: str, lines: list[str]) -> int | None:
        candidates = [primary_text, *lines]
        for candidate in candidates:
            text = str(candidate or "").strip()
            if not text or text.startswith("@") or ":" in text:
                continue
            if re.search(
                r"(刚刚|昨天|前天|\d+\s*(秒|分钟|小时|天|周|个月|月|年)前|\d+\s*(seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s+ago|\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2})",
                text,
                flags=re.IGNORECASE,
            ):
                continue
            text = text.replace("点赞", "").replace("赞", "").replace("likes", "").replace("like", "")
            match = re.search(
                r"(\d[\d,\.]*)\s*(亿|万|w|k|m)?",
                text,
                flags=re.IGNORECASE,
            )
            if not match:
                continue
            number = match.group(1).replace(",", "")
            try:
                value = float(number)
            except ValueError:
                continue
            unit = (match.group(2) or "").lower()
            multiplier = 1
            if unit == "亿":
                multiplier = 100_000_000
            elif unit == "万" or unit == "w":
                multiplier = 10_000
            elif unit == "k":
                multiplier = 1_000
            elif unit == "m":
                multiplier = 1_000_000
            parsed = int(value * multiplier)
            if parsed > 0:
                return parsed
        return None

    @staticmethod
    def _parse_published_at(
        primary_text: str,
        lines: list[str],
        discovered_at: str,
    ) -> str | None:
        now = datetime.fromisoformat(discovered_at)
        for candidate in [primary_text, *lines]:
            text = str(candidate or "").strip()
            if not text:
                continue
            parsed = DouyinSearchProvider._parse_publish_text(text, now)
            if parsed is not None:
                return parsed.isoformat()
        return None

    @staticmethod
    def _parse_publish_text(text: str, reference_time: datetime) -> datetime | None:
        normalized = text.strip().lower()
        if not normalized:
            return None
        if "刚刚" in normalized or "just now" in normalized:
            return reference_time
        if "昨天" in normalized or normalized == "yesterday":
            return reference_time - timedelta(days=1)
        if "前天" in normalized:
            return reference_time - timedelta(days=2)

        relative_patterns = [
            (r"(\d+)\s*秒前", "seconds"),
            (r"(\d+)\s*分钟前", "minutes"),
            (r"(\d+)\s*小时前", "hours"),
            (r"(\d+)\s*天前", "days"),
            (r"(\d+)\s*周前", "weeks"),
            (r"(\d+)\s*个月前", "months"),
            (r"(\d+)\s*月前", "months"),
            (r"(\d+)\s*年前", "years"),
            (r"(\d+)\s*seconds?\s+ago", "seconds"),
            (r"(\d+)\s*minutes?\s+ago", "minutes"),
            (r"(\d+)\s*hours?\s+ago", "hours"),
            (r"(\d+)\s*days?\s+ago", "days"),
            (r"(\d+)\s*weeks?\s+ago", "weeks"),
            (r"(\d+)\s*months?\s+ago", "months"),
            (r"(\d+)\s*years?\s+ago", "years"),
        ]
        for pattern, unit in relative_patterns:
            match = re.search(pattern, normalized, flags=re.IGNORECASE)
            if not match:
                continue
            amount = int(match.group(1))
            if unit == "seconds":
                return reference_time - timedelta(seconds=amount)
            if unit == "minutes":
                return reference_time - timedelta(minutes=amount)
            if unit == "hours":
                return reference_time - timedelta(hours=amount)
            if unit == "days":
                return reference_time - timedelta(days=amount)
            if unit == "weeks":
                return reference_time - timedelta(weeks=amount)
            if unit == "months":
                return reference_time - timedelta(days=amount * 30)
            if unit == "years":
                return reference_time - timedelta(days=amount * 365)

        absolute_match = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", normalized)
        if absolute_match:
            year, month, day = map(int, absolute_match.groups())
            try:
                return reference_time.replace(
                    year=year,
                    month=month,
                    day=day,
                    hour=0,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
            except ValueError:
                return None

        month_day_match = re.search(r"(?<!\d)(\d{1,2})[-/](\d{1,2})(?!\d)", normalized)
        if month_day_match:
            month, day = map(int, month_day_match.groups())
            try:
                candidate = reference_time.replace(
                    month=month,
                    day=day,
                    hour=0,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
            except ValueError:
                return None
            if candidate > reference_time:
                try:
                    candidate = candidate.replace(year=candidate.year - 1)
                except ValueError:
                    return None
            return candidate
        return None

    def _wait_for_antibot_clear(self, page, keyword: str, timeout_seconds: int = 120) -> bool:
        state = self._inspect_page(page)
        if not self._looks_blocked(state):
            return False

        if self.headless:
            raise RuntimeError(
                f"Douyin anti-bot verification detected for keyword '{keyword}'. "
                "Set headless=false and solve the challenge manually."
            )

        self.logger.warning(
            "Douyin anti-bot verification detected for keyword %s. "
            "Solve it in the browser window. Waiting up to %s seconds.",
            keyword,
            timeout_seconds,
        )
        try:
            page.bring_to_front()
        except Exception:
            pass

        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            page.wait_for_timeout(2000)
            state = self._inspect_page(page)
            if not self._looks_blocked(state):
                self.logger.info("Anti-bot verification cleared for keyword %s", keyword)
                if self.post_verify_wait_seconds > 0:
                    self.logger.info(
                        "Waiting %s seconds after verification before retrying keyword %s",
                        self.post_verify_wait_seconds,
                        keyword,
                    )
                    page.wait_for_timeout(self.post_verify_wait_seconds * 1000)
                return True

        self._write_debug_snapshot(page, keyword)
        raise RuntimeError(
            f"Douyin anti-bot verification did not clear in {timeout_seconds} seconds "
            f"for keyword '{keyword}'."
        )

    def _inspect_page(self, page) -> dict[str, object]:
        try:
            return page.evaluate(
                """
                () => {
                  const bodyText = (document.body?.innerText || '').trim();
                  const anchors = Array.from(document.querySelectorAll('a[href*="/video/"]'));
                  const visibleVideoAnchors = anchors.filter((anchor) => {
                    const rects = anchor.getClientRects();
                    return rects.length > 0;
                  }).length;
                  const challengeSelectors = [
                    '[class*="captcha"]',
                    '[id*="captcha"]',
                    '[class*="verify"]',
                    '[id*="verify"]',
                    '[class*="security"]',
                    '[id*="security"]',
                    'iframe[src*="captcha"]',
                    'iframe[src*="verify"]'
                  ];
                  const visibleChallengeNodes = challengeSelectors.reduce((count, selector) => {
                    const matches = Array.from(document.querySelectorAll(selector));
                    return count + matches.filter((node) => node.getClientRects().length > 0).length;
                  }, 0);
                  return {
                    bodyText,
                    visibleVideoAnchors,
                    visibleChallengeNodes,
                    url: window.location.href,
                    title: document.title || '',
                  };
                }
                """
            )
        except Exception:
            return {
                "bodyText": "",
                "visibleVideoAnchors": 0,
                "visibleChallengeNodes": 0,
                "url": "",
                "title": "",
            }

    def _looks_blocked(self, state: dict[str, object]) -> bool:
        body_text = str(state.get("bodyText") or "")
        page_title = str(state.get("title") or "")
        page_url = str(state.get("url") or "").lower()
        visible_video_anchors = int(state.get("visibleVideoAnchors") or 0)
        visible_challenge_nodes = int(state.get("visibleChallengeNodes") or 0)
        if (
            self.has_antibot_marker(body_text)
            or self.has_antibot_marker(page_title)
            or visible_challenge_nodes > 0
            or any(marker in page_url for marker in ("captcha", "verify", "security"))
        ):
            return True
        return visible_video_anchors == 0 and self.has_antibot_marker(body_text)

    def _write_debug_snapshot(self, page, keyword: str) -> None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        slug = self._slugify(keyword)
        html_path = self.profile_dir / f"debug-{slug}-{timestamp}.html"
        png_path = self.profile_dir / f"debug-{slug}-{timestamp}.png"
        try:
            html_path.write_text(page.content(), encoding="utf-8")
            page.screenshot(path=str(png_path), full_page=True)
            self.logger.warning(
                "Saved Douyin debug snapshot to %s and %s",
                html_path,
                png_path,
            )
        except Exception as exc:
            self.logger.warning("Failed to save Douyin debug snapshot: %s", exc)

    def _slugify(self, value: str) -> str:
        cleaned = "".join(char if char.isalnum() else "-" for char in value.lower())
        cleaned = cleaned.strip("-")
        return cleaned or "keyword"
