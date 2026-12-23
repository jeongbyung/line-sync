"""YouTube Data API v3 연동 (F1302 외부 API 활용).

AMR이 고장 났을 때 작업자가 따라 할 점검·조치 영상을 증상에 맞춰 찾아 준다. 키는 .env의 YOUTUBE_API_KEY에만 두고,
브라우저에는 노출하지 않도록 Django가 대신 호출한다(NF1302). 같은 검색어는 10분 캐시한다(쿼터 절약).
"""

import html
import time

import requests
from django.conf import settings

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
CACHE_SEC = 600
_cache = {}

# AMR 제조사 Mobile Industrial Robots(MiR) 공식 채널에서만 찾는다. 검색어만으로 찾으면 관계없는 영상이 섞인다.
MIR_CHANNEL = "UC3MRxsNU6AW_hKdExtnGr1Q"

# 고장 증상 → 검색어 (채널의 영상 제목이 영어다)
TOPICS = {
    "wheel": {"label": "바퀴가 돌지 않음", "query": "inspecting drive wheels"},
    "sensor": {"label": "앞을 인식하지 못함", "query": "inspecting 3D cameras"},
    "power": {"label": "전원이 켜지지 않음", "query": "inspecting battery disconnect switch"},
    "all": {"label": "전체 점검", "query": "preventative maintenance"},
}


class VideoError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


def search(query, max_results=4):
    if not settings.YOUTUBE_API_KEY:
        raise VideoError("YOUTUBE_API_KEY가 .env에 없습니다. 키를 넣으면 영상 추천이 표시됩니다.", 503)
    hit = _cache.get(query)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        resp = requests.get(SEARCH_URL, params={
            "key": settings.YOUTUBE_API_KEY, "part": "snippet", "type": "video", "q": query,
            "maxResults": max_results, "safeSearch": "strict",
            "channelId": MIR_CHANNEL, "videoEmbeddable": "true",      # 화면 안에서 재생할 수 있는 영상만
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
