"""Isaac Sim 화면 스트리밍 시그널링: 송출 PC와 웹 브라우저의 WebRTC 연결을 맺어 준다.

영상은 송출 PC(병관)에서 브라우저로 직접 간다. Django는 연결 정보(SDP)만 전달하고 영상은 지나가지 않는다.

    송출 PC  POST /api/sim/stream/                  1초마다 '송출 중' 보고, 답을 기다리는 시청 요청을 받아 감
    브라우저 GET  /api/sim/stream/                  지금 송출 중인지
    브라우저 POST /api/sim/stream/offers/           시청 요청(offer) 등록
    브라우저 GET  /api/sim/stream/offers/<id>/      송출 PC의 답(answer) 확인
    송출 PC  POST /api/sim/stream/offers/<id>/      답(answer) 등록

송출 PC 쪽 POST는 브리지 계정(sim-bridge)만. sim_map과 같이 DB가 아닌 캐시에 최신 것만 둔다.
"""

import threading
import time
import uuid

from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .sim_map import _is_bridge

SENDER_KEY, QUEUE_KEY = "sim_stream_sender", "sim_stream_queue"
LIVE_SEC = 6              # 송출 PC가 이보다 오래 조용하면 '송출 꺼짐'
OFFER_TTL = 30            # 시청 요청은 이 시간 안에 연결되지 않으면 버린다
MAX_SDP, MAX_WAITING = 100_000, 20

_lock = threading.Lock()  # 대기 목록을 읽고 고치는 동안 다른 요청이 끼어들지 않게


def _offer_key(offer_id):
    return f"sim_stream_offer_{offer_id}"


def _sender():
    """송출 중이면 송출 정보, 아니면 None."""
    data = cache.get(SENDER_KEY)
    return data if data and time.time() - data["seen_at"] <= LIVE_SEC else None


def _forbidden():
    return Response({"detail": "시뮬레이션 브리지 계정만 보낼 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)


def _valid_sdp(sdp):
    return isinstance(sdp, str) and sdp.startswith("v=0") and len(sdp) <= MAX_SDP


@api_view(["GET", "POST"])
def sim_stream(request):
    if request.method == "GET":
        sender = _sender()
        return Response({"live": bool(sender), "session": sender["session"] if sender else None})
    if not _is_bridge(request.user):
        return _forbidden()
    if not request.data.get("live", True):
        cache.delete_many([SENDER_KEY, QUEUE_KEY])
        return Response({"offers": []})
    session = str(request.data.get("session", ""))[:64]
    if not session:
        return Response({"detail": "session이 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    cache.set(SENDER_KEY, {"session": session, "seen_at": time.time()}, LIVE_SEC * 2)
    with _lock:
        waiting = cache.get(QUEUE_KEY, [])
        cache.delete(QUEUE_KEY)
    offers = [(i, cache.get(_offer_key(i))) for i in waiting]
    return Response({"offers": [{"id": i, "sdp": o["sdp"]} for i, o in offers if o]})


@api_view(["POST"])
def sim_stream_offers(request):
    if not _sender():
        return Response({"detail": "지금은 Isaac Sim 화면을 송출하고 있지 않습니다."}, status=status.HTTP_409_CONFLICT)
    sdp = request.data.get("sdp")
    if not _valid_sdp(sdp):
        return Response({"detail": "sdp가 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    offer_id = uuid.uuid4().hex
    with _lock:
        # 시간이 지나 사라진 요청은 자리를 차지하지 않게 걸러 낸다
        waiting = [i for i in cache.get(QUEUE_KEY, []) if cache.get(_offer_key(i))]
        if len(waiting) >= MAX_WAITING:
            return Response({"detail": "시청 요청이 많습니다. 잠시 뒤 다시 연결합니다."},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        cache.set(_offer_key(offer_id), {"sdp": sdp, "user": request.user.pk, "answer": None}, OFFER_TTL)
        cache.set(QUEUE_KEY, [*waiting, offer_id], OFFER_TTL)
    return Response({"id": offer_id}, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def sim_stream_offer(request, offer_id):
    offer = cache.get(_offer_key(offer_id))
    if request.method == "GET":
        if offer is None or offer["user"] != request.user.pk:
            return Response({"detail": "시청 요청이 없거나 만료되었습니다."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"answer": offer["answer"]})
    if not _is_bridge(request.user):
        return _forbidden()
    if offer is None:
        return Response({"detail": "시청 요청이 없거나 만료되었습니다."}, status=status.HTTP_404_NOT_FOUND)
    sdp = request.data.get("sdp")
    if not _valid_sdp(sdp):
        return Response({"detail": "sdp가 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    cache.set(_offer_key(offer_id), {**offer, "answer": sdp}, OFFER_TTL)
    return Response(status=status.HTTP_204_NO_CONTENT)
