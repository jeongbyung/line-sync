"""YouTube Data API v3 연동 (F1302 외부 API 활용).

불량 유형·작업에 맞는 작업 표준·교육 영상을 찾아 준다. 키는 .env의 YOUTUBE_API_KEY에만 두고,
브라우저에는 노출하지 않도록 Django가 대신 호출한다(NF1302). 같은 검색어는 10분 캐시한다(쿼터 절약).
"""

import html
import time

import requests
from django.conf import settings

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
CACHE_SEC = 600
_cache = {}

# 불량 유형 → 영상 검색어 (영어 자료가 많은 주제는 영어로)
DEFECT_QUERY = {
    "202_broken-contact-surface": "screw joint contact surface damage inspection",
    "201_damaged-contact-surface": "screw joint contact surface damage inspection",
    "205_different-material": "screw tightening wrong material plastic part",
    "203_metal-ring-upper-part": "screw tightening foreign object assembly",
    "204_rubber-ring-upper-part": "screw tightening foreign object assembly",
    "401_surface-lubricant": "screw tightening friction lubricant torque",
    "105_worn-out-screw": "worn screw thread inspection",
    "101_deformed-thread": "damaged screw thread inspection",
    "302_enlarged-screw-hole": "stripped screw hole plastic repair",
}


class VideoError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


def query_for(defect_class=None, q=None):
    if q:
        return q
    if defect_class:
        return DEFECT_QUERY.get(defect_class, "torque angle screw tightening " + defect_class.split("_", 1)[-1].replace("-", " "))
    return "자동차 의장 공정 체결 작업 표준"


def search(query, max_results=4):
    if not settings.YOUTUBE_API_KEY:
        raise VideoError("YOUTUBE_API_KEY가 .env에 없습니다. 키를 넣으면 영상 추천이 표시됩니다.", 503)
    hit = _cache.get(query)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        resp = requests.get(SEARCH_URL, params={
            "key": settings.YOUTUBE_API_KEY, "part": "snippet", "type": "video", "q": query,
            "maxResults": max_results, "safeSearch": "strict", "relevanceLanguage": "ko",
        }, timeout=8)
    except requests.RequestException as exc:
        raise VideoError(f"YouTube API에 연결하지 못했습니다: {exc.__class__.__name__}", 502) from exc
    if resp.status_code != 200:
        raise VideoError(f"YouTube API 오류 {resp.status_code}", 502)
    items = [{
        "video_id": it["id"]["videoId"],
        "title": html.unescape(it["snippet"]["title"]),
        "channel": it["snippet"]["channelTitle"],
        "thumbnail": it["snippet"]["thumbnails"].get("medium", it["snippet"]["thumbnails"]["default"])["url"],
        "url": f"https://www.youtube.com/watch?v={it['id']['videoId']}",
    } for it in resp.json().get("items", []) if it.get("id", {}).get("videoId")]
    _cache[query] = (time.time(), items)
    return items
