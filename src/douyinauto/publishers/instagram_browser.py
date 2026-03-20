from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

from douyinauto.models import DownloadedAsset, PublishResult
from douyinauto.utils import ensure_directory


class InstagramBrowserPublisher:
    LOGIN_MARKERS = (
        "log in",
        "phone number, username, or email",
        "password",
    )
    CREATE_DIALOG_MARKERS = (
        "create new post",
        "drag photos and videos here",
        "select from computer",
        "crop",
        "next",
        "share",
    )
    SUCCESS_MARKERS = (
        "your post has been shared",
        "your reel has been shared",
        "post shared",
        "reel shared",
    )
    UPLOAD_ERROR_MARKERS = (
        "upload failed",
        "only images can be posted",
        "something went wrong",
        "video uploads are not available",
        "this video cannot be posted",
        "this file could not be uploaded",
    )
    VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".avi"}
    RESERVED_PROFILE_SEGMENTS = {
        "accounts",
        "about",
        "developer",
        "direct",
        "explore",
        "legal",
        "p",
        "press",
        "reel",
        "reels",
        "stories",
        "tv",
    }

    def __init__(
        self,
        *,
        profile_dir: Path,
        headless: bool,
        timeout_seconds: int,
        duplicate_scan_count: int,
        logger,
    ) -> None:
        self.profile_dir = ensure_directory(profile_dir)
        self.headless = headless
        self.timeout_seconds = timeout_seconds
        self.duplicate_scan_count = duplicate_scan_count
        self.logger = logger

    @classmethod
    def is_login_screen(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.LOGIN_MARKERS)

    @staticmethod
    def normalize_text(text: str) -> str:
        normalized = " ".join(text.split())
        return normalized.strip().lower()

    @classmethod
    def caption_signature(cls, caption_text: str, *, max_length: int = 120) -> str:
        normalized = cls.normalize_text(caption_text)
        return normalized[:max_length]

    @classmethod
    def looks_like_upload_error(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.UPLOAD_ERROR_MARKERS)

    @classmethod
    def looks_like_share_success(cls, text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in cls.SUCCESS_MARKERS)

    @classmethod
    def is_video_file(cls, file_path: Path) -> bool:
        return file_path.suffix.lower() in cls.VIDEO_SUFFIXES

    def session_init(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e .[dev]` and "
                "`python -m playwright install chromium`."
            ) from exc

        with sync_playwright() as playwright:
            context = self._launch_context(playwright, headless=False)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
                self.logger.info(
                    "Instagram session opened with persistent profile at %s",
                    self.profile_dir,
                )
                self.logger.info(
                    "Log into Instagram manually. When finished, close the browser window to save the session."
                )
                closed = {"value": False}
                context.on("close", lambda: closed.__setitem__("value", True))
                while not closed["value"]:
                    time.sleep(1)
            finally:
                try:
                    context.close()
                except Exception:
                    pass

    def publish(
        self,
        asset: DownloadedAsset,
        *,
        caption_text: str,
        title_text: str | None,
    ) -> PublishResult:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e .[dev]` and "
                "`python -m playwright install chromium`."
            ) from exc

        with sync_playwright() as playwright:
            context = self._launch_context(playwright, headless=self.headless)
            try:
                caption_to_publish = self._resolve_caption_text(asset, caption_text)
                page = context.pages[0] if context.pages else context.new_page()
                page.set_default_timeout(self.timeout_seconds * 1000)
                page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
                self._close_external_pages(context, keep_page=page)
                self._wait_for_login(page)
                self._dismiss_common_dialogs(page)

                expects_video = self.is_video_file(asset.file_path)
                self._open_creator(page, expects_video=expects_video)
                self._upload_media(page, asset.file_path, expects_video=expects_video)
                self._dismiss_common_dialogs(page)
                self._ensure_editor_ready(page)
                self._maybe_select_original(page)
                self._advance_editor(page, max_steps=4)
                self._fill_caption(page, caption_to_publish)
                self._share(page)
                self._wait_for_share_complete(page)

                return PublishResult(
                    status="published",
                    message=f"Uploaded {asset.file_path.name} to Instagram web",
                )
            finally:
                context.close()

    def _resolve_caption_text(self, asset: DownloadedAsset, fallback_caption_text: str) -> str:
        caption_path = asset.rendered_caption_path
        if caption_path is None or not caption_path.exists():
            return fallback_caption_text

        rendered_caption = caption_path.read_text(encoding="utf-8")
        if rendered_caption != fallback_caption_text:
            self.logger.warning(
                "Instagram caption_text differed from rendered caption file. "
                "Using %s for upload.",
                caption_path,
            )
        else:
            self.logger.info("Using rendered caption file for Instagram upload: %s", caption_path)
        return rendered_caption

    def _launch_context(self, playwright, *, headless: bool):
        return playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=headless,
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/123.0.0.0 Safari/537.36"
            ),
            args=["--disable-blink-features=AutomationControlled"],
        )

    def _wait_for_login(self, page) -> None:
        body_text = self._body_text(page)
        if not self.is_login_screen(body_text):
            return
        if self.headless:
            raise RuntimeError(
                "Instagram login is required. Set headless=false and run instagram-session-init."
            )

        self.logger.warning(
            "Instagram login or challenge detected. Complete it in the browser window. "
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
            self._dismiss_common_dialogs(page)
            body_text = self._body_text(page)
            if not self.is_login_screen(body_text):
                return
        self._write_debug_snapshot(page, "instagram-login-timeout")
        raise RuntimeError("Instagram login/challenge did not clear before timeout")

    def _open_creator(self, page, *, expects_video: bool) -> None:
        selectors = [
            "svg[aria-label='New post']",
            "button:has-text('Create')",
            "[role='button']:has-text('Create')",
            "[role='link']:has-text('Create')",
            "[role='button']:has-text('New post')",
            "a:has-text('Create')",
        ]
        if self._has_create_surface(page, expects_video=expects_video):
            return
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() == 0:
                continue
            try:
                target = locator.first
                if selector.startswith("svg"):
                    target = locator.first.locator("xpath=ancestor::*[@role='button' or self::button or self::a][1]")
                target.click(timeout=5000)
                page.wait_for_timeout(1000)
                if self._has_create_surface(page, expects_video=expects_video):
                    return
                if self._click_visible_action(page, "Post"):
                    page.wait_for_timeout(1500)
                if self._has_create_surface(page, expects_video=expects_video):
                    return
            except Exception:
                continue
        if self._click_visible_action(page, "Create"):
            page.wait_for_timeout(1000)
            if self._has_create_surface(page, expects_video=expects_video):
                return
        if self._click_visible_action(page, "Post"):
            page.wait_for_timeout(1500)
            if self._has_create_surface(page, expects_video=expects_video):
                return
        self._write_debug_snapshot(page, "instagram-create-missing")
        raise RuntimeError("Could not open Instagram create/upload dialog")

    def _upload_media(self, page, file_path: Path, *, expects_video: bool) -> None:
        input_locator = self._select_upload_input(page, expects_video=expects_video)
        input_locator.set_input_files(str(file_path))
        page.wait_for_timeout(3000)
        upload_error = self._read_upload_error(page)
        if upload_error is not None:
            self._write_debug_snapshot(page, "instagram-upload-failed")
            raise RuntimeError(f"Instagram upload failed: {upload_error}")

    def _maybe_select_original(self, page) -> None:
        crop_opened = False
        if self._open_crop_selector(page):
            crop_opened = True
            self.logger.info("Opened Instagram crop selector")

        if crop_opened and self._open_crop_ratio_picker(page):
            page.wait_for_timeout(700)
            self.logger.info("Opened Instagram crop ratio picker")

        if self._click_crop_ratio_option(page, "Original"):
            page.wait_for_timeout(700)
            self.logger.info("Selected Instagram crop ratio: Original")
            return

        if crop_opened:
            self._write_debug_snapshot(page, "instagram-crop-original-missing")
            raise RuntimeError("Could not select Instagram crop ratio 'Original'")

    def _open_crop_selector(self, page) -> bool:
        for root in self._search_roots(page):
            candidates = [
                root.locator("[aria-label='Select crop']"),
                root.locator("[aria-label='Crop']"),
                root.locator("button:has-text('Select crop')"),
                root.locator("[role='button']:has-text('Select crop')"),
            ]
            for locator in candidates:
                if not locator.count():
                    continue
                target = locator.first
                if self._click_locator(page, target):
                    page.wait_for_timeout(700)
                    return True
        return False

    def _open_crop_ratio_picker(self, page) -> bool:
        for _ in range(2):
            if self._has_crop_ratio_option(page, "Original"):
                return True
            for root in self._search_roots(page):
                if self._click_crop_icon_button(page, root, "Select crop"):
                    page.wait_for_timeout(700)
                    if self._has_crop_ratio_option(page, "Original"):
                        return True
        return self._has_crop_ratio_option(page, "Original")

    def _has_crop_ratio_option(self, page, label: str) -> bool:
        normalized = label.lower()
        for root in self._search_roots(page):
            try:
                found = bool(
                    root.evaluate(
                        """
                        (node, targetLabel) => {
                          const root = node instanceof Document ? node : node;
                          const candidates = Array.from(
                            root.querySelectorAll(
                              'button, [role="button"], [role="menuitemradio"], [role="radio"], label, span, div'
                            )
                          );
                          const isVisible = (el) => {
                            const style = window.getComputedStyle(el);
                            return style.display !== 'none' && style.visibility !== 'hidden' && !!el.getClientRects().length;
                          };
                          return candidates.some((el) => {
                            if (!isVisible(el)) return false;
                            const text = (
                              el.innerText ||
                              el.textContent ||
                              el.getAttribute('aria-label') ||
                              el.getAttribute('title') ||
                              ''
                            ).trim().toLowerCase();
                            return text === targetLabel;
                          });
                        }
                        """,
                        normalized,
                    )
                )
            except Exception:
                found = False
            if found:
                return True
        return False

    def _click_crop_ratio_option(self, page, label: str) -> bool:
        selectors = [
            f"button:has-text('{label}')",
            f"[role='button']:has-text('{label}')",
            f"[role='menuitemradio']:has-text('{label}')",
            f"[role='radio']:has-text('{label}')",
            f"[aria-label='{label}']",
            f"label:has-text('{label}')",
        ]
        for root in self._search_roots(page):
            for selector in selectors:
                locator = root.locator(selector)
                if not locator.count():
                    continue
                if self._click_locator(page, locator.first):
                    return True
            if self._click_visible_action_in_root(root, label):
                return True
        return False

    def _click_crop_icon_button(self, page, root, icon_label: str) -> bool:
        icon_locator = root.locator(f"svg[aria-label='{icon_label}'], svg[title='{icon_label}']")
        if icon_locator.count():
            for index in range(icon_locator.count()):
                icon = icon_locator.nth(index)
                ancestor = icon.locator(
                    "xpath=ancestor::*[self::button or @role='button'][1]"
                )
                if ancestor.count() and self._click_locator(page, ancestor.first):
                    return True
        return False

    def _advance_editor(self, page, *, max_steps: int) -> None:
        for _ in range(max_steps):
            self._dismiss_common_dialogs(page)
            next_button = page.locator("button:has-text('Next'), [role='button']:has-text('Next')")
            if not next_button.count():
                return
            try:
                next_button.first.click(timeout=5000)
                page.wait_for_timeout(2500)
                self._dismiss_common_dialogs(page)
            except Exception:
                return

    def _ensure_editor_ready(self, page) -> None:
        deadline = time.time() + min(self.timeout_seconds, 30)
        while time.time() < deadline:
            upload_error = self._read_upload_error(page)
            if upload_error is not None:
                self._write_debug_snapshot(page, "instagram-upload-failed")
                raise RuntimeError(f"Instagram upload failed: {upload_error}")
            if self._has_caption_surface(page) or self._has_next_button(page) or self._has_share_button(page):
                return
            page.wait_for_timeout(1000)
        self._write_debug_snapshot(page, "instagram-editor-missing")
        raise RuntimeError("Instagram editor did not open after media upload")

    def _fill_caption(self, page, caption_text: str) -> None:
        candidates = [
            "textarea[aria-label='Write a caption...']",
            "textarea",
            "[aria-label='Write a caption...'][contenteditable='true']",
            "div[role='textbox'][contenteditable='true']",
            "[contenteditable='true']",
        ]
        for selector in candidates:
            locator = page.locator(selector)
            if not locator.count():
                continue
            try:
                target = locator.first
                target.click(timeout=3000)
                try:
                    target.fill(caption_text, timeout=3000)
                except Exception:
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.keyboard.insert_text(caption_text)
                return
            except Exception:
                continue
        self._write_debug_snapshot(page, "instagram-caption-missing")
        raise RuntimeError("Could not find Instagram caption field")

    def _share(self, page) -> None:
        search_roots = []
        dialog = page.locator("[role='dialog']")
        if dialog.count():
            search_roots.append(dialog.last)
        search_roots.append(page)

        selectors = [
            "button:has-text('Share')",
            "[role='button']:has-text('Share')",
            "[aria-label='Share']",
        ]

        for root in search_roots:
            for selector in selectors:
                locator = root.locator(selector)
                if not locator.count():
                    continue
                try:
                    locator.first.click(timeout=5000)
                    self.logger.info("Clicked Instagram Share button via %s", selector)
                    return
                except Exception:
                    try:
                        handle = locator.first.element_handle(timeout=2000)
                    except Exception:
                        handle = None
                    if handle is None:
                        continue
                    try:
                        page.evaluate("(el) => el.click()", handle)
                        self.logger.info("Clicked Instagram Share button via JS fallback")
                        return
                    except Exception:
                        continue

        self._write_debug_snapshot(page, "instagram-share-missing")
        raise RuntimeError("Could not find clickable Instagram Share button")

    def _wait_for_share_complete(self, page) -> None:
        deadline = time.time() + self.timeout_seconds
        while time.time() < deadline:
            if page.is_closed():
                raise RuntimeError("Instagram page was closed before upload confirmation")
            page.wait_for_timeout(1000)
            if page.is_closed():
                raise RuntimeError("Instagram page was closed before upload confirmation")
            self._dismiss_common_dialogs(page)
            upload_error = self._read_upload_error(page)
            if upload_error is not None:
                self._write_debug_snapshot(page, "instagram-share-failed")
                raise RuntimeError(f"Instagram share failed: {upload_error}")
            body_text = self._body_text(page).lower()
            if self.looks_like_share_success(body_text):
                return
            if "/p/" in page.url or "/reel/" in page.url:
                return
        self._write_debug_snapshot(page, "instagram-share-timeout")
        raise RuntimeError("Instagram share did not reach a confirmed success state before timeout")

    def _find_existing_post(self, page, caption_text: str) -> str | None:
        signature = self.caption_signature(caption_text)
        if len(signature) < 20:
            return None

        profile_url = self._resolve_profile_url(page)
        if profile_url is None:
            self.logger.warning("Could not resolve Instagram profile URL for duplicate check")
            return None

        page.goto(profile_url, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        self._dismiss_common_dialogs(page)
        recent_links = self._extract_recent_post_links(page, limit=self.duplicate_scan_count)
        self.logger.info(
            "Checking %s recent Instagram posts for duplicate caption match",
            len(recent_links),
        )

        for post_url in recent_links:
            post_page = page.context.new_page()
            post_page.set_default_timeout(self.timeout_seconds * 1000)
            try:
                post_page.goto(post_url, wait_until="domcontentloaded")
                post_page.wait_for_timeout(1500)
                body_text = self.normalize_text(self._body_text(post_page))
                if signature in body_text:
                    return post_url
            except Exception:
                continue
            finally:
                post_page.close()
        return None

    def _resolve_profile_url(self, page) -> str | None:
        candidates = page.evaluate(
            """
            () => Array.from(document.querySelectorAll('a[href]')).map((a) => ({
              href: a.href || '',
              path: a.getAttribute('href') || '',
              text: (a.innerText || a.getAttribute('aria-label') || a.textContent || '').trim(),
              hasImg: !!a.querySelector('img'),
              hasProfileSvg: !!a.querySelector('svg[aria-label="Profile"], svg[aria-label="profile"]')
            }))
            """
        )
        ranked: list[tuple[int, str]] = []
        for candidate in candidates:
            href = str(candidate.get("href") or "")
            path = str(candidate.get("path") or "")
            if not href.startswith("https://www.instagram.com/"):
                continue
            match = re.match(r"^/([^/?#]+)/$", path)
            if not match:
                continue
            segment = match.group(1).lower()
            if segment in self.RESERVED_PROFILE_SEGMENTS:
                continue
            score = 0
            text = str(candidate.get("text") or "").lower()
            if "profile" in text:
                score += 50
            if candidate.get("hasProfileSvg"):
                score += 60
            if candidate.get("hasImg"):
                score += 15
            ranked.append((score, href))

        if not ranked:
            return None
        ranked.sort(key=lambda item: item[0], reverse=True)
        return ranked[0][1]

    def _extract_recent_post_links(self, page, *, limit: int) -> list[str]:
        links = page.evaluate(
            """
            () => Array.from(document.querySelectorAll('a[href]')).map((a) => a.href || '')
            """
        )
        seen: set[str] = set()
        recent: list[str] = []
        for href in links:
            if not isinstance(href, str):
                continue
            if "/p/" not in href and "/reel/" not in href:
                continue
            if href in seen:
                continue
            seen.add(href)
            recent.append(href)
            if len(recent) >= limit:
                break
        return recent

    def _dismiss_common_dialogs(self, page) -> None:
        body_text = self._body_text(page).lower()
        if "discard post?" in body_text:
            stay_buttons = [
                "button:has-text('Cancel')",
                "[role='button']:has-text('Cancel')",
            ]
            for selector in stay_buttons:
                locator = page.locator(selector)
                if locator.count():
                    try:
                        locator.first.click(timeout=1000)
                        page.wait_for_timeout(500)
                        return
                    except Exception:
                        continue

        dismissors = [
            "button:has-text('Not Now')",
            "button:has-text('OK')",
            "[role='button']:has-text('Not Now')",
            "[role='button']:has-text('OK')",
        ]
        for selector in dismissors:
            locator = page.locator(selector)
            if locator.count():
                try:
                    locator.first.click(timeout=1000)
                    page.wait_for_timeout(500)
                except Exception:
                    continue

    def _has_create_surface(self, page, *, expects_video: bool) -> bool:
        state = page.evaluate(
            """
            () => {
              const visibleText = Array.from(document.querySelectorAll('[role="dialog"], body'))
                .map((node) => (node.innerText || node.textContent || '').trim())
                .join('\\n')
                .toLowerCase();
              const inputs = Array.from(document.querySelectorAll('input[type="file"]')).map((el) => ({
                accept: (el.getAttribute('accept') || '').toLowerCase(),
                inDialog: !!el.closest('[role="dialog"]'),
                visible: !!el.getClientRects().length,
              }));
              return { visibleText, inputs };
            }
            """
        )
        visible_text = str(state.get("visibleText") or "")
        if any(marker in visible_text for marker in self.CREATE_DIALOG_MARKERS):
            return True
        for input_meta in state.get("inputs") or []:
            accept = str(input_meta.get("accept") or "")
            if not input_meta.get("inDialog") and accept:
                continue
            if expects_video and "video/" in accept:
                return True
            if not expects_video and ("image/" in accept or not accept):
                return True
            if "image/" in accept and "video/" in accept:
                return True
        return False

    def _click_visible_action(self, page, *texts: str) -> bool:
        return bool(
            page.evaluate(
                """
                (labels) => {
                  const normalized = labels.map((label) => label.toLowerCase());
                  const candidates = Array.from(document.querySelectorAll('a[href], button, [role="button"]'));
                  const isVisible = (node) => {
                    const style = window.getComputedStyle(node);
                    return style.display !== 'none' && style.visibility !== 'hidden' && !!node.getClientRects().length;
                  };
                  for (const node of candidates) {
                    if (!isVisible(node)) continue;
                    const text = (node.innerText || node.textContent || node.getAttribute('aria-label') || '')
                      .trim()
                      .toLowerCase();
                    if (!text) continue;
                    if (normalized.some((label) => text === label || text.startsWith(label + '\\n') || text.startsWith(label + ' '))) {
                      node.click();
                      return true;
                    }
                  }
                  return false;
                }
                """,
                list(texts),
            )
        )

    def _click_visible_action_in_root(self, root, *texts: str) -> bool:
        return bool(
            root.evaluate(
                """
                (node, labels) => {
                  const normalized = labels.map((label) => label.toLowerCase());
                  const candidates = Array.from(
                    node.querySelectorAll('a[href], button, [role="button"], [role="menuitemradio"], [role="radio"], label, span, div')
                  );
                  const isVisible = (el) => {
                    const style = window.getComputedStyle(el);
                    return style.display !== 'none' && style.visibility !== 'hidden' && !!el.getClientRects().length;
                  };
                  for (const el of candidates) {
                    if (!isVisible(el)) continue;
                    const text = (
                      el.innerText ||
                      el.textContent ||
                      el.getAttribute('aria-label') ||
                      el.getAttribute('title') ||
                      ''
                    ).trim().toLowerCase();
                    if (!text) continue;
                    if (normalized.some((label) => text === label || text.startsWith(label + '\\n') || text.startsWith(label + ' '))) {
                      el.click();
                      return true;
                    }
                  }
                  return false;
                }
                """,
                list(texts),
            )
        )

    def _click_locator(self, page, locator) -> bool:
        try:
            locator.click(timeout=3000)
            return True
        except Exception:
            try:
                handle = locator.element_handle(timeout=1500)
            except Exception:
                handle = None
            if handle is None:
                return False
            try:
                page.evaluate("(el) => el.click()", handle)
                return True
            except Exception:
                return False

    def _search_roots(self, page) -> list:
        roots = []
        dialog = page.locator("[role='dialog']")
        if dialog.count():
            roots.append(dialog.last)
        body = page.locator("body")
        if body.count():
            roots.append(body.first)
        return roots

    def _select_upload_input(self, page, *, expects_video: bool):
        candidates = page.evaluate(
            """
            () => Array.from(document.querySelectorAll('input[type="file"]')).map((el, index) => ({
              index,
              accept: (el.getAttribute('accept') || '').toLowerCase(),
              inDialog: !!el.closest('[role="dialog"]'),
              visible: !!el.getClientRects().length,
            }))
            """
        )
        ranked: list[tuple[int, int]] = []
        for candidate in candidates:
            index = int(candidate.get("index") or 0)
            accept = str(candidate.get("accept") or "")
            score = 0
            if candidate.get("inDialog"):
                score += 100
            if candidate.get("visible"):
                score += 20
            if "image/" in accept and "video/" in accept:
                score += 60
            if expects_video and "video/" in accept:
                score += 120
            if not expects_video and "image/" in accept:
                score += 120
            if not accept:
                score += 10
            ranked.append((score, index))

        if not ranked:
            self._write_debug_snapshot(page, "instagram-upload-input-missing")
            raise RuntimeError("Could not find Instagram media upload input")

        ranked.sort(key=lambda item: item[0], reverse=True)
        return page.locator("input[type='file']").nth(ranked[0][1])

    def _read_upload_error(self, page) -> str | None:
        alert_texts = page.evaluate(
            """
            () => Array.from(document.querySelectorAll('[role="alert"], [aria-live="assertive"], [aria-live="polite"]'))
              .map((node) => (node.innerText || node.textContent || '').trim())
              .filter(Boolean)
            """
        )
        for text in alert_texts:
            normalized = self.normalize_text(str(text))
            if self.looks_like_upload_error(normalized):
                return str(text)
        body_text = self.normalize_text(self._body_text(page))
        if self.looks_like_upload_error(body_text):
            return body_text
        return None

    def _has_next_button(self, page) -> bool:
        dialog = page.locator("[role='dialog']")
        if dialog.count():
            if dialog.last.locator("button:has-text('Next'), [role='button']:has-text('Next')").count():
                return True
        return bool(page.locator("button:has-text('Next'), [role='button']:has-text('Next')").count())

    def _has_share_button(self, page) -> bool:
        dialog = page.locator("[role='dialog']")
        if dialog.count():
            if dialog.last.locator("button:has-text('Share'), [role='button']:has-text('Share')").count():
                return True
        return bool(page.locator("button:has-text('Share'), [role='button']:has-text('Share')").count())

    def _has_caption_surface(self, page) -> bool:
        selectors = [
            "textarea[aria-label='Write a caption...']",
            "textarea",
            "[aria-label='Write a caption...'][contenteditable='true']",
            "div[role='textbox'][contenteditable='true']",
            "[contenteditable='true']",
        ]
        return any(page.locator(selector).count() for selector in selectors)

    def _close_external_pages(self, context, *, keep_page) -> None:
        for other in list(context.pages):
            if other == keep_page:
                continue
            try:
                url = other.url or ""
            except Exception:
                url = ""
            if "instagram.com" not in url and url != "about:blank":
                try:
                    other.close()
                except Exception:
                    pass

    def _body_text(self, page) -> str:
        try:
            body = page.locator("body")
            if body.count():
                return body.inner_text(timeout=3000)
        except Exception:
            pass
        return ""

    def _write_debug_snapshot(self, page, label: str) -> None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_label = re.sub(r"[^a-zA-Z0-9._-]+", "-", label).strip("-") or "instagram"
        html_path = self.profile_dir / f"debug-{safe_label}-{timestamp}.html"
        png_path = self.profile_dir / f"debug-{safe_label}-{timestamp}.png"
        try:
            html_path.write_text(page.content(), encoding="utf-8")
            page.screenshot(path=str(png_path), full_page=True)
            self.logger.warning(
                "Saved Instagram debug snapshot to %s and %s",
                html_path,
                png_path,
            )
        except Exception as exc:
            self.logger.warning("Failed to save Instagram debug snapshot: %s", exc)
