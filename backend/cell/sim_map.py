"""시뮬레이션 2D 지도: 관제(시뮬레이션) 브리지가 보내는 레이아웃과 실시간 상태를 웹 화면에 넘긴다.

- POST /api/sim/layout/ : 공장 레이아웃(노드·통로·셀). 브리지가 시작할 때 한 번 보낸다.
- POST /api/sim/state/  : AMR 위치·자세·단계·작업과 셀 상태. 브리지가 0.5초마다 보낸다.
- GET 은 로그인한 사용자 누구나, POST 는 브리지 계정(sim-bridge)만.

실시간 상태라 DB에 쌓지 않고 캐시(기본: 프로세스 메모리)에 최신 것만 둔다.
여러 프로세스로 띄우는 배포에서는 CACHES를 Redis 같은 공유 캐시로 바꿔야 한다.
"""

import time

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

LAYOUT_KEY, STATE_KEY = "sim_map_layout", "sim_map_state"
STATE_TTL = 60            # 브리지가 1분 넘게 조용하면 상태를 버린다
OFFLINE_SEC = 3           # 이보다 오래된 상태면 화면에 '연결 끊김'
MAX_NODES, MAX_ROBOTS = 2000, 200


def _is_bridge(user):
    return user.username == getattr(settings, "SIM_BRIDGE_USERNAME", "sim-bridge")


@api_view(["GET", "POST"])
def sim_layout(request):
    if request.method == "GET":
        data = cache.get(LAYOUT_KEY)
        if data is None:
            return Response({"detail": "시뮬레이션이 아직 레이아웃을 보내지 않았습니다."}, status=status.HTTP_404_NOT_FOUND)
        return Response(data)
    if not _is_bridge(request.user):
        return Response({"detail": "시뮬레이션 브리지 계정만 보낼 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)
    body = request.data
    nodes, links = body.get("nodes"), body.get("links")
    if not isinstance(nodes, list) or not isinstance(links, list) or not nodes or len(nodes) > MAX_NODES:
        return Response({"detail": "nodes·links 목록이 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    data = {**body, "received_at": time.time()}
    cache.set(LAYOUT_KEY, data, None)
    return Response({"nodes": len(nodes), "links": len(links)}, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def sim_state(request):
    if request.method == "GET":
        data = cache.get(STATE_KEY)
        if data is None:
            return Response({"online": False})
        age = time.time() - data["received_at"]
        return Response({**data, "age_sec": round(age, 1), "online": age <= OFFLINE_SEC})
    if not _is_bridge(request.user):
        return Response({"detail": "시뮬레이션 브리지 계정만 보낼 수 있습니다."}, status=status.HTTP_403_FORBIDDEN)
    robots = request.data.get("robots")
    if not isinstance(robots, list) or len(robots) > MAX_ROBOTS:
        return Response({"detail": "robots 목록이 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
    cache.set(STATE_KEY, {**request.data, "received_at": time.time()}, STATE_TTL)
    return Response(status=status.HTTP_204_NO_CONTENT)
