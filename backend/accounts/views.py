from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import Profile
from .roles import allowed_roles, role_of

User = get_user_model()


def _user_payload(user):
    role = role_of(user)
    return {"id": user.id, "username": user.username, "display_name": user.first_name or user.username,
            "role": role, "role_label": Profile.Role(role).label if role else "", "can": allowed_roles(user)}


@api_view(["POST"])
@permission_classes([AllowAny])
def signup(request):
    username = (request.data.get("username") or "").strip()
    password = request.data.get("password") or ""
    display_name = (request.data.get("display_name") or "").strip()
    if not username or not password:
        return Response({"detail": "아이디와 비밀번호를 입력하세요."}, status=status.HTTP_400_BAD_REQUEST)
    role = request.data.get("role")
    if role not in Profile.Role.values:
        return Response({"detail": "역할(생산 관리자 또는 품질 담당자)을 선택하세요."}, status=status.HTTP_400_BAD_REQUEST)
    if User.objects.filter(username=username).exists():
        return Response({"detail": "이미 있는 아이디입니다."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        validate_password(password)
    except ValidationError as e:
        return Response({"detail": " ".join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
    user = User.objects.create_user(username=username, password=password, first_name=display_name)
    Profile.objects.create(user=user, role=role)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": _user_payload(user)}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    user = authenticate(username=request.data.get("username"), password=request.data.get("password"))
    if user is None:
        return Response({"detail": "아이디 또는 비밀번호가 맞지 않습니다."}, status=status.HTTP_400_BAD_REQUEST)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": _user_payload(user)})


@api_view(["POST"])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET", "PATCH"])
def me(request):
    """GET: 내 정보 / PATCH {role}: 역할이 없는 예전 계정이 역할을 한 번 고른다. 바꾸는 건 관리자만(admin)."""
    if request.method == "PATCH":
        role = request.data.get("role")
        if role not in Profile.Role.values:
            return Response({"detail": "역할(생산 관리자 또는 품질 담당자)을 선택하세요."}, status=status.HTTP_400_BAD_REQUEST)
        _, created = Profile.objects.get_or_create(user=request.user, defaults={"role": role})
        if not created:
            return Response({"detail": "역할은 이미 정해져 있습니다. 바꾸려면 관리자에게 요청하세요."},
                            status=status.HTTP_409_CONFLICT)
    return Response(_user_payload(request.user))
