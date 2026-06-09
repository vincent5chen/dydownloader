"""
X-Bogus / A-Bogus signature generation for Douyin API requests.

Uses reverse-engineered JS signing files via py_mini_racer (embedded V8).
Falls back to Node.js subprocess if py_mini_racer is not available.

Reference: https://github.com/yingzi4f/a_bogus
"""

import logging
import os
import random
import re
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_JS_DIR = Path(__file__).resolve().parent
_A_BOGUS_JS = _JS_DIR / "a_bogus.js"
_X_BOGUS_JS = _JS_DIR / "x_bogus.js"

# ── JS runtime ─────────────────────────────────────────────────────────

_ctx_a_bogus = None
_ctx_x_bogus = None
_use_node_fallback = False


def _get_or_create_ctx(js_path: Path):
    """Create a py_mini_racer context for a JS file, with Node fallback."""
    global _use_node_fallback

    if not _use_node_fallback:
        try:
            from py_mini_racer import MiniRacer
            ctx = MiniRacer()
            code = js_path.read_text(encoding="utf-8")
            ctx.eval(code)
            return ctx
        except ImportError:
            logger.info("py_mini_racer not available, using Node.js fallback")
            _use_node_fallback = True
        except Exception as e:
            logger.warning("py_mini_racer init failed: %s, using Node.js fallback", e)
            _use_node_fallback = True

    return None  # signal to use Node fallback


def _call_js_node(js_path: Path, function_name: str, *args) -> str:
    """Call a JS function via Node.js subprocess."""
    # Build a script that loads the JS file and calls the function
    args_json = []
    for a in args:
        args_json.append(a)

    script = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('{js_path}', 'utf-8');
const sandbox = {{ console, setTimeout, clearTimeout, setInterval, clearInterval }};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const result = sandbox.{function_name}({', '.join(repr(a) for a in args_json)});
console.log(result);
"""
    try:
        result = subprocess.run(
            ["node", "-e", script],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        else:
            logger.error("Node.js signing failed: stderr=%s", result.stderr[:200])
            return ""
    except Exception as e:
        logger.error("Node.js signing error: %s", e)
        return ""


def _init_a_bogus_ctx():
    global _ctx_a_bogus
    if _ctx_a_bogus is None:
        _ctx_a_bogus = _get_or_create_ctx(_A_BOGUS_JS)
    return _ctx_a_bogus


def _init_x_bogus_ctx():
    global _ctx_x_bogus
    if _ctx_x_bogus is None:
        _ctx_x_bogus = _get_or_create_ctx(_X_BOGUS_JS)
    return _ctx_x_bogus


# ── Public API ──────────────────────────────────────────────────────────

def generate_a_bogus(url_or_query: str, user_agent: str) -> str:
    """
    Generate an a-bogus signature for a Douyin API request.

    Args:
        url_or_query: Full URL or just the query string.
        user_agent: Browser User-Agent string.

    Returns:
        The a_bogus signature string (to be appended as &a_bogus=...).
    """
    if "?" in url_or_query:
        query = urllib.parse.urlparse(url_or_query).query
    else:
        query = url_or_query

    if not query:
        return ""

    ctx = _init_a_bogus_ctx()
    if ctx is not None:
        try:
            return ctx.call("generate_a_bogus", query, user_agent)
        except Exception as e:
            logger.warning("py_mini_racer a_bogus failed: %s, trying Node fallback", e)

    return _call_js_node(_A_BOGUS_JS, "generate_a_bogus", query, user_agent)


def generate_x_bogus(url_or_query: str, user_agent: str) -> str:
    """
    Generate an x-bogus signature (legacy algorithm).

    Args:
        url_or_query: Full URL or just the query string.
        user_agent: Browser User-Agent string.

    Returns:
        The x_bogus signature string.
    """
    if "?" in url_or_query:
        query = urllib.parse.urlparse(url_or_query).query
    else:
        query = url_or_query

    if not query:
        return ""

    ctx = _init_x_bogus_ctx()
    if ctx is not None:
        try:
            return ctx.call("sign", query, user_agent)
        except Exception as e:
            logger.warning("py_mini_racer x_bogus failed: %s, trying Node fallback", e)

    return _call_js_node(_X_BOGUS_JS, "sign", query, user_agent)


def generate_ms_token(length: int = 107) -> str:
    """Generate a random msToken string."""
    base = "ABCDEFGHIGKLMNOPQRSTUVWXYZabcdefghigklmnopqrstuvwxyz0123456789="
    return "".join(random.choice(base) for _ in range(length))


def get_ttwid_webid(user_agent: str, timeout: int = 10) -> tuple[str, str]:
    """
    Fetch ttwid and webid from Douyin's homepage cookies + RENDER_DATA.

    Args:
        user_agent: Browser User-Agent string.
        timeout: HTTP request timeout in seconds.

    Returns:
        Tuple of (ttwid_str, webid_str). Either may be empty on failure.
    """
    import requests as req

    headers = {
        "User-Agent": user_agent,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,image/apng,*/*;"
            "q=0.8,application/signed-exchange;v=b3;q=0.7"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    try:
        resp = req.get(
            "https://www.douyin.com/",
            headers=headers,
            verify=False,
            timeout=timeout,
        )
        cookies = resp.cookies.get_dict()
        ttwid = cookies.get("ttwid", "")

        # Extract webid from RENDER_DATA
        match = re.search(
            r'<script[^>]*id="RENDER_DATA"[^>]*type="application/json"[^>]*>'
            r'(.*?)</script>',
            resp.text,
        )
        webid = ""
        if match:
            import json
            data_text = req.utils.unquote(match.group(1))
            try:
                render_json = json.loads(data_text, strict=False)
                webid = (
                    render_json.get("app", {})
                    .get("odin", {})
                    .get("user_unique_id", "")
                )
            except (json.JSONDecodeError, KeyError):
                pass

        return ttwid, webid

    except Exception as e:
        logger.warning("Failed to get ttwid/webid: %s", e)
        return "", ""


def sign_url(
    url: str,
    user_agent: str,
    prefer: str = "a_bogus",
) -> str:
    """
    Sign a Douyin API URL by appending a_bogus or x_bogus parameter.

    Args:
        url: The full API URL with query parameters.
        user_agent: Browser User-Agent string.
        prefer: Which algorithm to try first ('a_bogus' or 'x_bogus').

    Returns:
        The signed URL with &a_bogus=... or &x_bogus=... appended.
    """
    if prefer == "a_bogus":
        sig = generate_a_bogus(url, user_agent)
        if sig:
            return f"{url}&a_bogus={sig}"

        # Fallback to x_bogus
        logger.debug("a_bogus failed, falling back to x_bogus")
        sig = generate_x_bogus(url, user_agent)
        if sig:
            return f"{url}&x_bogus={sig}"

    else:
        sig = generate_x_bogus(url, user_agent)
        if sig:
            return f"{url}&x_bogus={sig}"

        # Fallback to a_bogus
        sig = generate_a_bogus(url, user_agent)
        if sig:
            return f"{url}&a_bogus={sig}"

    logger.error("Both a_bogus and x_bogus signing failed")
    return url


def build_signed_iteminfo_url(video_id: str, user_agent: str) -> str:
    """
    Build and sign the video iteminfo API URL.

    Args:
        video_id: Douyin video ID.
        user_agent: Browser User-Agent string.

    Returns:
        Fully signed API URL ready for GET request.
    """
    params = {
        "aid": "6383",
        "device_platform": "webapp",
        "channel": "channel_pc_web",
        "item_ids": video_id,
        "cookie_enabled": "true",
        "screen_width": "1920",
        "screen_height": "1080",
        "browser_language": "zh-CN",
        "browser_platform": "Win32",
        "browser_name": "Chrome",
        "browser_version": "123.0.0.0",
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": "123.0.0.0",
        "os_name": "Windows",
        "os_version": "10",
        "cpu_core_num": "8",
        "device_memory": "8",
        "platform": "PC",
        "downlink": "10",
        "effective_type": "4g",
        "round_trip_time": "50",
        "pc_client_type": "1",
        "version_code": "170400",
        "version_name": "17.4.0",
        "update_version_code": "170400",
    }

    base_url = "https://www.douyin.com/aweme/v1/web/aweme/detail/"
    query = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    full_url = f"{base_url}?{query}"

    return sign_url(full_url, user_agent, prefer="a_bogus")
