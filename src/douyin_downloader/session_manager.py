"""
Playwright browser lifecycle management and cookie persistence.

Uses Chromium + playwright_stealth for maximum anti-detection.
"""

import asyncio
import json
import logging
import random
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from playwright_stealth import Stealth

from .anti_block.fingerprint import (
    get_context_options,
    get_launch_args,
    STEALTH_SCRIPT,
)
from .anti_block.proxy_manager import ProxyManager
from .anti_block.user_agents import get_session_ua
from .config import Settings

logger = logging.getLogger(__name__)


class SessionManager:
    """
    Manages Playwright browser lifecycle with cookie persistence.

    Uses Chromium + playwright_stealth by default for best anti-detection.
    """

    COOKIE_FILE = "state.json"

    def __init__(self, config: Settings):
        self._config = config
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._cookies_path = Path(config.anti_block.cookies_dir) / self.COOKIE_FILE
        self._started = False
        self._stealth = Stealth(
            navigator_webdriver=True,
            navigator_languages=True,
            navigator_plugins=True,
            navigator_vendor=True,
            webgl_vendor=True,
            chrome_app=True,
            chrome_runtime=True,
            iframe_content_window=True,
            media_codecs=True,
            hairline=True,
            navigator_permissions=True,
        )
        # ── Proxy manager ─────────────────────────────────────────────
        self._proxy_manager: Optional[ProxyManager] = None
        if config.anti_block.proxy_file:
            try:
                self._proxy_manager = ProxyManager.from_file(
                    config.anti_block.proxy_file,
                    strategy=config.anti_block.proxy_strategy,
                    cooldown_seconds=config.anti_block.proxy_cooldown,
                )
                logger.info(
                    "Loaded %d proxies from %s (strategy=%s)",
                    self._proxy_manager.proxy_count,
                    config.anti_block.proxy_file,
                    config.anti_block.proxy_strategy,
                )
            except FileNotFoundError:
                logger.warning(
                    "Proxy file not found: %s — running without proxy",
                    config.anti_block.proxy_file,
                )
            except Exception as e:
                logger.warning("Failed to load proxy file: %s", e)

    @property
    def context(self) -> BrowserContext:
        if not self._context:
            raise RuntimeError("SessionManager not started. Call start() first.")
        return self._context

    async def start(self) -> BrowserContext:
        if self._started:
            return self._context

        engine = self._config.browser.engine
        logger.info(f"Launching {engine} (headless={self._config.browser.headless})...")

        self._playwright = await async_playwright().start()
        launch_args = get_launch_args(engine)

        if engine == "firefox":
            browser_type = self._playwright.firefox
        elif engine == "webkit":
            browser_type = self._playwright.webkit
        else:
            browser_type = self._playwright.chromium

        # Use headless=new mode for better stealth (much harder to detect)
        headless = self._config.browser.headless
        if engine != "firefox" and headless:
            launch_args.append("--headless=new")

        self._browser = await browser_type.launch(
            headless=headless,
            args=launch_args if launch_args else None,
        )

        user_agent = get_session_ua("desktop")
        ctx_options = get_context_options(user_agent=user_agent)
        ctx_options["storage_state"] = self._load_cookies()

        # ── Apply proxy if configured ──────────────────────────────
        if self._proxy_manager and self._proxy_manager.available_count > 0:
            proxy = self._proxy_manager.get_playwright_proxy()
            if proxy:
                ctx_options["proxy"] = proxy
                logger.info("Using proxy: %s", proxy.get("server", "unknown"))

        self._context = await self._browser.new_context(**ctx_options)

        # Inject our own stealth script first
        if self._config.anti_block.stealth_mode:
            await self._context.add_init_script(STEALTH_SCRIPT)

        self._started = True
        logger.info(f"Browser started (cookies: {self._has_cookies()})")

        if self._config.anti_block.warmup:
            await self._warmup()

        return self._context

    async def stop(self):
        if self._context:
            await self.save_cookies()
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._started = False
        logger.info("Browser stopped.")

    async def __aenter__(self):
        return await self.start()

    async def __aexit__(self, *args):
        await self.stop()

    async def get_page(self) -> Page:
        """Get a fresh page with stealth applied."""
        if not self._context:
            await self.start()
        page = await self._context.new_page()

        # Apply playwright_stealth to this page
        try:
            await self._stealth.apply_stealth_async(page)
        except Exception as e:
            logger.debug(f"stealth apply note: {e}")

        page.set_default_timeout(self._config.browser.timeout_ms)
        page.set_default_navigation_timeout(
            self._config.browser.navigation_timeout_ms
        )
        return page

    async def save_cookies(self):
        if not self._context:
            return
        try:
            self._cookies_path.parent.mkdir(parents=True, exist_ok=True)
            storage = await self._context.storage_state()
            self._cookies_path.write_text(json.dumps(storage, ensure_ascii=False))
            logger.debug(f"Cookies saved to {self._cookies_path}")
        except Exception as e:
            logger.warning(f"Failed to save cookies: {e}")

    def _load_cookies(self) -> Optional[dict]:
        if self._cookies_path.exists():
            try:
                return json.loads(self._cookies_path.read_text())
            except Exception as e:
                logger.warning(f"Failed to load cookies: {e}")
        return None

    def _has_cookies(self) -> bool:
        return self._cookies_path.exists()

    async def _warmup(self):
        """Visit Douyin homepage with human-like behavior to establish session."""
        logger.info("Warming up: visiting Douyin homepage...")
        page = await self.get_page()
        try:
            await page.goto(
                "https://www.douyin.com/",
                wait_until="domcontentloaded",
            )
            # Simulate human: wait, then scroll slowly
            await asyncio.sleep(2)
            for i in range(3):
                scroll_by = random.randint(200, 500)
                await page.evaluate(f"window.scrollBy(0, {scroll_by})")
                await asyncio.sleep(random.uniform(0.8, 1.5))
            # Move mouse randomly
            for _ in range(3):
                x, y = random.randint(100, 800), random.randint(100, 600)
                await page.mouse.move(x, y)
                await asyncio.sleep(random.uniform(0.3, 0.8))
            await asyncio.sleep(self._config.anti_block.warmup_delay)
            logger.info("Warmup complete.")
        except Exception as e:
            logger.warning(f"Warmup issue (non-fatal): {e}")
        finally:
            await page.close()

    async def start_visible_login(self) -> dict:
        """
        Launch a visible (non-headless) browser window for the user to log in
        to Douyin directly. The user can scan QR code or enter credentials.

        Returns immediately with status. Login completion is checked via
        check_login_complete() polling.
        """
        logger.info("Starting visible login browser...")

        # Close existing login browser if any
        if hasattr(self, "_login_browser") and self._login_browser:
            try:
                await self._login_browser.close()
            except Exception:
                pass

        try:
            # Launch a separate non-headless browser just for login
            engine = self._config.browser.engine
            if engine == "firefox":
                browser_type = self._playwright.firefox
            elif engine == "webkit":
                browser_type = self._playwright.webkit
            else:
                browser_type = self._playwright.chromium

            self._login_browser = await browser_type.launch(
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )

            login_context = await self._login_browser.new_context(
                viewport={"width": 1280, "height": 900},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                # Use existing cookies so the user might already be logged in
                storage_state=self._load_cookies(),
            )

            self._login_page = await login_context.new_page()
            await Stealth().apply_stealth_async(self._login_page)

            await self._login_page.goto(
                "https://www.douyin.com/",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            await asyncio.sleep(2)

            # Click login button to show QR code
            try:
                btn = self._login_page.locator('text=登录').first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    await asyncio.sleep(2)
            except Exception:
                pass

            logger.info("Visible login browser opened. Waiting for user to log in...")
            self._login_context = login_context
            return {"success": True, "message": "登录窗口已打开，请在浏览器窗口中扫码或登录"}

        except Exception as e:
            logger.error(f"Failed to start visible login: {e}")
            return {"success": False, "message": str(e)}

    async def check_login_complete(self) -> dict:
        """
        Check if the user has completed login in the visible browser.

        Priority: check cookies first (works even if browser was closed),
        then try page-based detection as secondary check.
        """
        if not hasattr(self, "_login_context"):
            return {"logged_in": False, "message": "没有进行中的登录"}

        try:
            # ── Check 1: Auth cookies (works even if user closed the window) ──
            try:
                cookies = await self._login_context.cookies()
            except Exception:
                cookies = []

            for c in cookies:
                name = c.get("name", "")
                val = c.get("value", "")
                # Douyin auth cookies
                if name in (
                    "sessionid", "sessionid_ss",
                    "passport_csrf_token", "passport_csrf_token_default",
                    "sso_uid_tt", "s_v_web_id",
                ) and len(val) > 20:
                    logger.info(f"Login detected via cookie: {name}")
                    await self._finalize_login()
                    return {"logged_in": True, "message": "登录成功!"}

            # Also check for any douyin.com cookies with reasonable session values
            for c in cookies:
                if c.get("domain", "").endswith("douyin.com") and len(c.get("value", "")) > 30:
                    if c.get("name", "").startswith(("session", "passport", "token")):
                        logger.info(f"Login detected via domain cookie: {c.get('name')}")
                        await self._finalize_login()
                        return {"logged_in": True, "message": "登录成功!"}

            # ── Check 2: Page-based detection (only if page is still alive) ──
            if hasattr(self, "_login_page") and self._login_page:
                page = self._login_page
                try:
                    has_user_content = await page.evaluate(
                        "() => !!(document.querySelector("
                        "'[data-e2e=\"user-avatar\"],'"
                        " + '[class*=\"user-avatar\"],'"
                        " + '[class*=\"avatar-wrap\"],'"
                        " + '[class*=\"user-info\"]'))"
                    )
                    if has_user_content:
                        logger.info("Login detected via page content")
                        await self._finalize_login()
                        return {"logged_in": True, "message": "登录成功!"}
                except Exception:
                    # Page may be closed/navigated — that's OK, cookies are the
                    # primary check
                    pass

            return {"logged_in": False, "message": "等待登录中..."}

        except Exception as e:
            logger.error(f"Error checking login: {e}")
            # If all checks fail but login_context exists, keep waiting
            return {"logged_in": False, "message": "等待登录中..."}

    async def _finalize_login(self):
        """Save cookies from login session, sync to main context, and clean up."""
        logger.info("Finalizing login...")
        try:
            if hasattr(self, "_login_context") and self._login_context:
                # Get cookies from login browser
                login_cookies = await self._login_context.cookies()
                storage = await self._login_context.storage_state()

                # Sync cookies into the MAIN headless browser context
                if self._context:
                    await self._context.add_cookies(login_cookies)
                    logger.info(
                        f"Synced {len(login_cookies)} cookies to main context"
                    )

                # Save to disk for future sessions
                self._cookies_path.parent.mkdir(parents=True, exist_ok=True)
                self._cookies_path.write_text(
                    json.dumps(storage, ensure_ascii=False)
                )
                logger.info("Login cookies saved to disk")

                # Close login browser
                try:
                    await self._login_page.close()
                except Exception:
                    pass
                self._login_page = None

                try:
                    await self._login_browser.close()
                except Exception:
                    pass
                self._login_browser = None
                self._login_context = None
        except Exception as e:
            logger.error(f"Error finalizing login: {e}")

    async def rotate_proxy(self) -> bool:
        """
        Rotate to a new proxy by recreating the browser context.

        Returns True if a new proxy was applied, False if no proxy available.
        """
        if not self._proxy_manager or self._proxy_manager.available_count == 0:
            logger.debug("No proxy available for rotation")
            return False

        proxy = self._proxy_manager.get_playwright_proxy()
        if not proxy:
            return False

        logger.info("Rotating proxy to: %s", proxy.get("server", "unknown"))

        # Save cookies before closing old context
        await self.save_cookies()
        cookies = self._load_cookies()

        # Close old context
        if self._context:
            await self._context.close()

        # Create new context with new proxy
        user_agent = get_session_ua("desktop")
        ctx_options = get_context_options(user_agent=user_agent)
        ctx_options["storage_state"] = cookies
        ctx_options["proxy"] = proxy

        self._context = await self._browser.new_context(**ctx_options)

        if self._config.anti_block.stealth_mode:
            await self._context.add_init_script(STEALTH_SCRIPT)

        logger.info("Proxy rotation complete")
        return True

    async def resolve_short_link(self, short_url: str) -> str:
        """Resolve a v.douyin.com short link to its full URL."""
        logger.info(f"Resolving: {short_url}")
        page = await self.get_page()
        try:
            await page.goto(short_url, wait_until="commit")
            await asyncio.sleep(0.5)
            resolved = page.url
            if resolved == short_url or "v.douyin.com" in resolved:
                try:
                    await page.wait_for_url(
                        lambda u: "v.douyin.com" not in u,
                        timeout=5000,
                    )
                    resolved = page.url
                except Exception:
                    pass
            logger.info(f"Resolved: {short_url} → {resolved}")
            return resolved
        except Exception as e:
            raise RuntimeError(
                f"Failed to resolve short link {short_url}: {e}"
            ) from e
        finally:
            await page.close()
