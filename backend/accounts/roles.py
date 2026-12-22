"""역할별 권한 (F01).

- 생산 관리자(production): 투입 계획 등록, 공급 요청 생성, 배차, 우선순위 조정
- 품질 담당자(quality): 체결 재검토 사유·조치 기록
- 관리자(is_staff)는 둘 다. 조회·메모·교대 인계는 로그인한 사용자 누구나.
"""

from functools import wraps

from rest_framework import status
from rest_framework.response import Response

from .models import Profile

Role = Profile.Role


def role_of(user):
    profile = Profile.objects.filter(user_id=user.pk).first()
    return profile.role if profile else ""


def allowed_roles(user):
    """이 사용자가 할 수 있는 일의 역할 목록."""
    if user.is_staff:
        return [r.value for r in Role]
    role = role_of(user)
    return [role] if role else []


def deny_unless(user, role):
    """권한이 없으면 403 응답, 있으면 None."""
    if role in allowed_roles(user):
        return None
    detail = f"{Role(role).label}만 할 수 있습니다."
    if not role_of(user):
        detail += " 프로필에서 역할을 먼저 선택하세요."
    return Response({"detail": detail}, status=status.HTTP_403_FORBIDDEN)


def require_role(role, methods):
    """api_view 안쪽에 붙인다: methods로 들어온 요청만 역할을 확인한다."""
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method in methods:
                denied = deny_unless(request.user, role)
                if denied:
                    return denied
            return view(request, *args, **kwargs)
        return wrapper
    return deco
