from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from douyinauto.models import DownloadedAsset, VideoCandidate
from douyinauto.utils import candidate_source_id, ensure_directory


class SaveTikBrowserDownloader:
    class RetryableSearchError(RuntimeError):
        pass

    ANTI_BOT_MARKERS = (
        "just a moment",
        "enable javascript and cookies to continue",
        "verify you are human",
        "captcha",
    )

    DOWNLOAD_TEXT_MARKERS = (
        "download hd",
        "download mp4",
        "download video",
        "video",
        "download",
        "server 01",
        "server 1",
        "without watermark",
        "no watermark",
    )

    NEGATIVE_TEXT_MARKERS = (
        "mp3",
        "audio",
        "ringtone",
        "home",
        "instruction",
        "instructions",
        "see instructions",
        "guide",
        "how to",
        "tutorial",
        "iphone",
        "android",
        "here",
        "facebook",
        "instagram",
        "youtube",
    )

    SEARCH_ERROR_MARKERS = (
        "no data found",
        "invalid data",
        "an error occurred",
        "you have performed the action too quickly",
        "invalid link",
        "please slow down",
    )

    RETRYABLE_SEARCH_ERROR_MARKERS = (
        "video not found",
        "maybe the video is private or blocked",
        "video is private",
        "private video",
        "video unavailable",
        "temporarily unavailable",
        "please try again later",
    )

    BLOCKED_URL_KEYWORDS = (
        "doubleclick",
        "googlesyndication",
        "googletagmanager",
        "google-analytics",
        "adservice",
        "adskeeper",
        "popads",
        "propellerads",
        "taboola",
        "outbrain",
        "trafficstars",
        "exoclick",
        "onclick",
        "popunder",
        "banner",
        "ads.",
        "/ads",
    )

    def __init__(
        self,
        *,
        profile_dir: Path,
        headless: bool,
        timeout_seconds: int,
        retry_attempts: int,
        retry_wait_seconds: int,
        videos_dir: Path,
        metadata_dir: Path,
        logger,
    ) -> None:
        self.profile_dir = ensure_directory(profile_dir)
        self.headless = headless
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = max(1, retry_attempts)
        self.retry_wait_seconds = max(1, retry_wait_seconds)
        self.videos_dir = ensure_directory(videos_dir)
        self.metadata_dir = ensure_directory(metadata_dir)
        self.logger = logger

    def download(self, candidate: VideoCandidate) -> DownloadedAsset:
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e .[dev]` and "
                "`python -m playwright install chromium`."
            ) from exc

        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=self.headless,
                viewport={"width": 1440, "height": 900},
                locale="en-US",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/123.0.0.0 Safari/537.36"
                ),
                accept_downloads=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            self._install_adblock(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.set_default_timeout(self.timeout_seconds * 1000)
                page.goto("https://savetik.co/en2", wait_until="domcontentloaded")
                self._wait_for_antibot_clear(page)
                self._submit_source_url(page, candidate.url)
                self._wait_for_antibot_clear(page)
                file_path = self._trigger_download(
                    page,
                    candidate,
                    PlaywrightTimeoutError,
                    PlaywrightError,
                )
                metadata_path = self._write_metadata(page, candidate, file_path)
                return DownloadedAsset(
                    source_id=candidate_source_id(candidate),
                    source_url=candidate.url,
                    file_path=file_path,
                    metadata_path=metadata_path,
                    provider_metadata={
                        "backend": "savetik_browser",
                        "final_page_url": page.url,
                    },
                )
            finally:
                context.close()

    @classmethod
    def has_antibot_marker(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.ANTI_BOT_MARKERS)

    @classmethod
    def looks_like_search_error(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.SEARCH_ERROR_MARKERS) or any(
            marker in lowered for marker in cls.RETRYABLE_SEARCH_ERROR_MARKERS
        )

    @classmethod
    def looks_like_retryable_search_error(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.RETRYABLE_SEARCH_ERROR_MARKERS)

    @classmethod
    def score_download_option(cls, text: str, href: str) -> int:
        score = 0
        lowered_text = text.lower()
        lowered_href = href.lower()
        parsed_host = urlparse(lowered_href).netloc
        parsed_path = urlparse(lowered_href).path
        for marker in cls.DOWNLOAD_TEXT_MARKERS:
            if marker in lowered_text:
                score += 10
        if ".mp4" in lowered_href:
            score += 20
        if "dl.snapcdn.app" in parsed_host:
            score += 80
        if "token=" in lowered_href:
            score += 40
        if any(marker in lowered_text for marker in ("hd", "no watermark", "without watermark")):
            score += 25
        if any(marker in lowered_href for marker in ("mp4", "video", "download")):
            score += 15
        if "download" in lowered_href:
            score += 10
        if any(domain in lowered_href for domain in ("savetik", "tiktok", "douyin", "cdn")):
            score += 2
        if "/en2" in lowered_href or lowered_href.rstrip("/") == "https://savetik.co":
            score -= 50
        if parsed_host.endswith("savetik.co") and parsed_path.startswith("/en/"):
            score -= 30
        if any(marker in lowered_text for marker in cls.NEGATIVE_TEXT_MARKERS):
            score -= 100
        if any(
            marker in lowered_href
            for marker in (
                "mp3",
                "audio",
                "home",
                "facebook",
                "instagram",
                "youtube",
                "iphone",
                "android",
                "instruction",
                "guide",
                "tutorial",
            )
        ):
            score -= 80
        return score

    @classmethod
    def should_block_request(cls, url: str, resource_type: str) -> bool:
        lowered_url = url.lower()
        if any(keyword in lowered_url for keyword in cls.BLOCKED_URL_KEYWORDS):
            return True
        if resource_type in {"image", "font", "stylesheet"} and any(
            keyword in lowered_url for keyword in ("ad", "banner", "popup")
        ):
            return True
        return False

    def _submit_source_url(self, page, url: str) -> None:
        last_error: str | None = None
        for attempt in range(1, self.retry_attempts + 1):
            if attempt > 1:
                self.logger.warning(
                    "Retrying SaveTik search in %s seconds (attempt %s/%s) after: %s",
                    self.retry_wait_seconds,
                    attempt,
                    self.retry_attempts,
                    last_error or "previous search did not complete",
                )
                page.wait_for_timeout(self.retry_wait_seconds * 1000)
                page.goto("https://savetik.co/en2", wait_until="domcontentloaded")
                self._wait_for_antibot_clear(page)
            try:
                self._submit_source_url_once(page, url)
                self._wait_for_search_result(page, url)
                return
            except self.RetryableSearchError as exc:
                last_error = str(exc)
                if attempt >= self.retry_attempts:
                    self._write_debug_snapshot(page, "savetik-search-retry-exhausted")
                    raise RuntimeError(
                        f"SaveTik search failed after {attempt} attempts: {last_error}"
                    ) from exc
                self.logger.warning(
                    "SaveTik transient search failure on attempt %s/%s: %s",
                    attempt,
                    self.retry_attempts,
                    last_error,
                )

    def _submit_source_url_once(self, page, url: str) -> None:
        input_selectors = [
            "#s_input",
            "input[type='text']",
            "input[name='url']",
            "input[name='q']",
            "textarea",
        ]
        input_locator = None
        for selector in input_selectors:
            locator = page.locator(selector)
            if locator.count() > 0:
                input_locator = locator.first
                break
        if input_locator is None:
            self._write_debug_snapshot(page, "savetik-input-missing")
            raise RuntimeError("Could not find SaveTik input field")

        input_locator.click()
        input_locator.fill("")
        input_locator.type(url, delay=20)
        method = self._invoke_site_submit(page, url)
        self.logger.info("Triggered SaveTik submit via %s", method)

    def _invoke_site_submit(self, page, url: str) -> str:
        try:
            page.wait_for_function(
                "() => typeof window.ksearchvideo === 'function'",
                timeout=15_000,
            )
        except Exception:
            pass

        return str(
            page.evaluate(
                """
                (sourceUrl) => {
                  const selectors = [
                    '#s_input',
                    "input[name='q']",
                    "input[name='url']",
                    "input[type='text']",
                    'textarea',
                  ];
                  const input = selectors
                    .map((selector) => document.querySelector(selector))
                    .find(Boolean);
                  if (!input) {
                    return 'missing-input';
                  }

                  input.focus();
                  input.value = sourceUrl;
                  input.dispatchEvent(new Event('input', { bubbles: true }));
                  input.dispatchEvent(new Event('change', { bubbles: true }));
                  input.dispatchEvent(new KeyboardEvent('keyup', {
                    bubbles: true,
                    key: 'Enter',
                    code: 'Enter',
                    keyCode: 13,
                    which: 13,
                  }));

                  if (typeof window.ksearchvideo === 'function') {
                    window.ksearchvideo();
                    return 'site-js';
                  }

                  const button = Array.from(document.querySelectorAll('button, input[type="submit"]'))
                    .find((node) => {
                      const text = (node.innerText || node.textContent || node.value || '').trim().toLowerCase();
                      return text.includes('download');
                    });
                  if (button) {
                    button.click();
                    return 'button-click';
                  }

                  input.dispatchEvent(new KeyboardEvent('keypress', {
                    bubbles: true,
                    key: 'Enter',
                    code: 'Enter',
                    keyCode: 13,
                    which: 13,
                  }));
                  return 'enter-key';
                }
                """,
                url,
            )
        )

    def _wait_for_search_result(self, page, url: str) -> None:
        deadline = time.time() + min(self.timeout_seconds, 45)
        saw_loading = False
        retried = False

        while time.time() < deadline:
            self._wait_for_antibot_clear(page)
            state = page.evaluate(
                """
                () => {
                  const loader = document.querySelector('#loader-wrapper');
                  const result = document.querySelector('#search-result');
                  const error = result ? result.querySelector('.error') : null;
                  const html = result ? (result.innerHTML || '').trim() : '';
                  const form = document.querySelector('#search-form');
                  const isVisible = (node) => {
                    if (!node) return false;
                    const style = window.getComputedStyle(node);
                    return style.display !== 'none' && style.visibility !== 'hidden' && !!node.getClientRects().length;
                  };
                  return {
                    loaderVisible: isVisible(loader),
                    resultHtmlLength: html.length,
                    linkCount: result ? result.querySelectorAll('a[href]').length : 0,
                    buttonCount: result ? result.querySelectorAll('button').length : 0,
                    errorText: error ? (error.innerText || error.textContent || '').trim() : '',
                    resultText: result ? (result.innerText || result.textContent || '').trim() : '',
                    formVisible: isVisible(form),
                  };
                }
                """
            )

            if bool(state.get("loaderVisible")):
                saw_loading = True

            error_text = str(state.get("errorText") or "").strip()
            result_text = str(state.get("resultText") or "").strip()
            combined_text = "\n".join(part for part in (error_text, result_text) if part)
            if combined_text and self.looks_like_retryable_search_error(combined_text):
                raise self.RetryableSearchError(combined_text)
            if error_text and self.looks_like_search_error(error_text):
                raise RuntimeError(f"SaveTik returned search error: {error_text}")

            if int(state.get("linkCount") or 0) > 0 or int(state.get("buttonCount") or 0) > 0:
                return

            if saw_loading and not bool(state.get("loaderVisible")) and int(state.get("resultHtmlLength") or 0) > 0:
                return

            if (
                not retried
                and not saw_loading
                and bool(state.get("formVisible"))
                and int(state.get("resultHtmlLength") or 0) == 0
            ):
                retried = True
                self.logger.info("Retrying SaveTik submit because search result did not start rendering")
                self._invoke_site_submit(page, url)

            page.wait_for_timeout(1500)

        raise self.RetryableSearchError("SaveTik search result did not render before timeout")

    def _trigger_download(
        self,
        page,
        candidate: VideoCandidate,
        timeout_error_cls,
        playwright_error_cls,
    ) -> Path:
        deadline = time.time() + self.timeout_seconds
        source_id = candidate_source_id(candidate)
        visited_hrefs: set[str] = set()

        while time.time() < deadline:
            self._close_extra_pages(page)
            options = page.evaluate(
                """
                () => Array.from(document.querySelectorAll('a[href], button')).map((el, index) => ({
                  index,
                  tag: el.tagName.toLowerCase(),
                  text: (el.innerText || el.textContent || '').trim(),
                  href: el.tagName.toLowerCase() === 'a' ? (el.href || '') : '',
                  visible: !!el.getClientRects().length,
                }))
                """
            )
            ranked = []
            for option in options:
                if not option.get("visible"):
                    continue
                text = str(option.get("text") or "")
                href = str(option.get("href") or "")
                score = self.score_download_option(text, href)
                if score >= 20:
                    ranked.append((score, option))

            if ranked:
                ranked.sort(key=lambda item: item[0], reverse=True)
                best = ranked[0][1]
                locator = page.locator("a[href], button").nth(int(best["index"]))
                self.logger.info(
                    "SaveTik selected download option text=%r href=%s",
                    str(best.get("text") or "")[:120],
                    str(best.get("href") or ""),
                )
                before_pages = set(page.context.pages)
                try:
                    with page.expect_download(timeout=15_000) as download_info:
                        locator.click()
                    download = download_info.value
                    extension = Path(download.suggested_filename or "video.mp4").suffix or ".mp4"
                    destination = self.videos_dir / f"{source_id}{extension}"
                    download.save_as(str(destination))
                    self.logger.info("Downloaded SaveTik file to %s", destination)
                    return destination
                except timeout_error_cls:
                    self._close_new_pages(page, before_pages)
                    if best.get("href"):
                        href = str(best["href"])
                        if href.startswith("http") and href not in visited_hrefs:
                            visited_hrefs.add(href)
                            return self._download_via_browser_navigation(
                                page,
                                href,
                                source_id,
                                visited_hrefs=visited_hrefs,
                                depth=0,
                                playwright_error_cls=playwright_error_cls,
                            )
                except Exception:
                    self._close_new_pages(page, before_pages)
                    pass

            self._wait_for_antibot_clear(page)
            page.wait_for_timeout(2000)

        self._write_debug_snapshot(page, source_id)
        raise RuntimeError("SaveTik browser download link was not found before timeout")

    def _download_via_browser_navigation(
        self,
        page,
        href: str,
        source_id: str,
        *,
        visited_hrefs: set[str],
        depth: int,
        playwright_error_cls,
    ) -> Path:
        if depth > 4:
            raise RuntimeError("SaveTik navigation depth exceeded while following download links")
        if href in visited_hrefs and depth > 0:
            raise RuntimeError(f"SaveTik navigation loop detected for {href}")
        visited_hrefs.add(href)
        temp_page = page.context.new_page()
        temp_page.set_default_timeout(self.timeout_seconds * 1000)
        try:
            download = None
            response = None
            with temp_page.expect_download(timeout=15_000) as download_info:
                try:
                    response = temp_page.goto(
                        href,
                        wait_until="commit",
                        referer=page.url,
                        timeout=self.timeout_seconds * 1000,
                    )
                except playwright_error_cls as exc:
                    if "Download is starting" not in str(exc):
                        raise
            try:
                download = download_info.value
            except Exception:
                download = None

            if download is not None:
                suggested = download.suggested_filename or "video.mp4"
                suffix = Path(suggested).suffix or Path(urlparse(href).path).suffix or ".mp4"
                destination = self.videos_dir / f"{source_id}{suffix}"
                download.save_as(str(destination))
                self.logger.info("Downloaded SaveTik file to %s", destination)
                return destination

            if response is None:
                raise RuntimeError("SaveTik browser navigation produced no response")
            if not response.ok:
                self._write_debug_snapshot(temp_page, f"savetik-download-{source_id}")
                raise RuntimeError(
                    f"SaveTik browser navigation returned non-OK response: "
                    f"{response.status} for {href}"
                )

            content_type = (response.header_value("content-type") or "").lower()
            if not any(marker in content_type for marker in ("video", "octet-stream", "application/force-download")):
                temp_page.wait_for_timeout(3000)
                candidate_links = temp_page.evaluate(
                    """
                    () => Array.from(document.querySelectorAll('a[href]')).map((el) => ({
                      text: (el.innerText || el.textContent || '').trim(),
                      href: el.href || '',
                    }))
                    """
                )
                ranked_links = []
                for link in candidate_links:
                    next_href = str(link.get("href") or "")
                    if not next_href.startswith("http"):
                        continue
                    score = self.score_download_option(str(link.get("text") or ""), next_href)
                    if score > 0 and next_href not in visited_hrefs:
                        ranked_links.append((score, next_href))
                if ranked_links:
                    ranked_links.sort(key=lambda item: item[0], reverse=True)
                    next_href = ranked_links[0][1]
                    self.logger.info("Following nested SaveTik link: %s", next_href)
                    return self._download_via_browser_navigation(
                        temp_page,
                        next_href,
                        source_id,
                        visited_hrefs=visited_hrefs,
                        depth=depth + 1,
                        playwright_error_cls=playwright_error_cls,
                    )
                self._write_debug_snapshot(temp_page, f"savetik-nonmedia-{source_id}")
                raise RuntimeError(
                    f"SaveTik navigation returned non-media content-type: {content_type or 'unknown'}"
                )

            suffix = Path(urlparse(response.url).path).suffix or Path(urlparse(href).path).suffix or ".mp4"
            destination = self.videos_dir / f"{source_id}{suffix}"
            destination.write_bytes(response.body())
            self.logger.info("Downloaded SaveTik file to %s", destination)
            return destination
        finally:
            temp_page.close()

    def _close_extra_pages(self, page) -> None:
        self._close_new_pages(page, {page})

    def _close_new_pages(self, page, keep_pages: set) -> None:
        for other in list(page.context.pages):
            if other in keep_pages:
                continue
            try:
                url = other.url or ""
            except Exception:
                url = ""
            try:
                if url.startswith("chrome-error://"):
                    other.close()
                    continue
                if "savetik.co" not in url and url != "about:blank":
                    self.logger.info("Closing popup/ad page: %s", url)
                    other.close()
            except Exception:
                continue

    def _wait_for_antibot_clear(self, page) -> None:
        body_text = page.locator("body").inner_text(timeout=5_000) if page.locator("body").count() else ""
        if not self.has_antibot_marker(body_text):
            return

        if self.headless:
            raise RuntimeError(
                "SaveTik anti-bot verification detected. Set headless=false and solve it manually."
            )

        self.logger.warning(
            "SaveTik anti-bot verification detected. Solve it in the browser window. "
            "Waiting up to %s seconds.",
            self.timeout_seconds,
        )
        try:
            page.bring_to_front()
        except Exception:
            pass

        deadline = time.time() + self.timeout_seconds
        while time.time() < deadline:
            page.wait_for_timeout(2000)
            try:
                body_text = page.locator("body").inner_text(timeout=5_000)
            except Exception:
                body_text = ""
            if not self.has_antibot_marker(body_text):
                self.logger.info("SaveTik anti-bot verification cleared")
                return

        self._write_debug_snapshot(page, "savetik-antibot-timeout")
        raise RuntimeError("SaveTik anti-bot verification did not clear before timeout")

    def _install_adblock(self, context) -> None:
        def _route_handler(route) -> None:
            request = route.request
            if self.should_block_request(request.url, request.resource_type):
                try:
                    self.logger.info("Blocking ad/tracker request: %s", request.url)
                except Exception:
                    pass
                route.abort()
                return
            route.continue_()

        context.route("**/*", _route_handler)
        context.add_init_script(
            """
            () => {
              const selectors = [
                'iframe',
                '[id*="ad"]',
                '[class*="ad-"]',
                '[class*="ads"]',
                '[class*="banner"]',
                '[class*="popup"]',
                '[data-ad]',
                '[data-ads]'
              ];
              const clean = () => {
                for (const selector of selectors) {
                  for (const node of document.querySelectorAll(selector)) {
                    if (!node) continue;
                    if (node.matches('input, textarea, button, form')) continue;
                    node.remove();
                  }
                }
              };
              clean();
              new MutationObserver(clean).observe(document.documentElement, {
                childList: true,
                subtree: true
              });
              const originalOpen = window.open ? window.open.bind(window) : null;
              window.open = function(url, target, features) {
                if (typeof url === 'string' && (url.includes('savetik.co') || url.includes('snapcdn.app'))) {
                  if (originalOpen) {
                    return originalOpen(url, target, features);
                  }
                }
                return null;
              };
            }
            """
        )

    def _write_metadata(self, page, candidate: VideoCandidate, file_path: Path) -> Path:
        metadata_path = self.metadata_dir / f"{candidate_source_id(candidate)}.json"
        metadata = {
            "backend": "savetik_browser",
            "source_url": candidate.url,
            "downloaded_file": str(file_path),
            "final_page_url": page.url,
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }
        metadata_path.write_text(
            json.dumps(metadata, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return metadata_path

    def _write_debug_snapshot(self, page, label: str) -> None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_label = re.sub(r"[^a-zA-Z0-9._-]+", "-", label).strip("-") or "savetik"
        html_path = self.profile_dir / f"debug-{safe_label}-{timestamp}.html"
        png_path = self.profile_dir / f"debug-{safe_label}-{timestamp}.png"
        try:
            html_path.write_text(page.content(), encoding="utf-8")
            page.screenshot(path=str(png_path), full_page=True)
            self.logger.warning(
                "Saved SaveTik debug snapshot to %s and %s",
                html_path,
                png_path,
            )
        except Exception as exc:
            self.logger.warning("Failed to save SaveTik debug snapshot: %s", exc)
