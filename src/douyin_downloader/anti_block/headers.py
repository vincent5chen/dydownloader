"""
Realistic HTTP header composition for Douyin requests.

Builds request-specific headers that mimic real browser behavior,
including Referer chains, sec-ch-ua hints, and other contextual headers.
"""

from typing import Optional


def base_headers(user_agent: str) -> dict[str, str]:
    """
    Baseline headers every request should carry.

    Args:
        user_agent: User-Agent string to use.
    """
    return {
        "User-Agent": user_agent,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,en-US;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "DNT": "1",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    }


def page_navigation_headers(
    user_agent: str,
    referer: Optional[str] = None,
) -> dict[str, str]:
    """
    Headers for a page navigation request (HTML document).

    Args:
        user_agent: User-Agent string.
        referer: Optional referring page URL.
    """
    headers = base_headers(user_agent)
    headers.update({
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,image/apng,*/*;"
            "q=0.8,application/signed-exchange;v=b3;q=0.7"
        ),
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none" if referer is None else "same-origin",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
    })
    if referer:
        headers["Referer"] = referer
    return headers


def api_request_headers(
    user_agent: str,
    referer: str,
) -> dict[str, str]:
    """
    Headers for an XHR / fetch API request.

    Args:
        user_agent: User-Agent string.
        referer: The page that triggered the API call.
    """
    headers = base_headers(user_agent)
    headers.update({
        "Accept": "application/json, text/plain, */*",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "Referer": referer,
        "Origin": "https://www.douyin.com",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    return headers


def video_download_headers(
    user_agent: str,
    referer: str = "https://www.douyin.com/",
) -> dict[str, str]:
    """
    Headers for downloading a video file from CDN.

    Args:
        user_agent: User-Agent string.
        referer: Usually the douyin.com page.
    """
    headers = base_headers(user_agent)
    headers.update({
        "Accept": "*/*",
        "Sec-Fetch-Dest": "video",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": "cross-site",
        "Referer": referer,
        "Origin": "https://www.douyin.com",
        "Range": "bytes=0-",
    })
    return headers
