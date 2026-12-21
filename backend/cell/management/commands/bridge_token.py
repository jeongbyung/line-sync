"""시뮬레이션 브리지 전용 계정과 API 토큰 발급: python manage.py bridge_token

김병관 PC의 다중 AMR 관제·Isaac Sim 브리지가 이벤트 API를 호출할 때 쓰는 계정이다.
- 계정 이름은 sim-bridge이고, 사람이 로그인하는 계정이 아니라서 비밀번호를 쓰지 않는다.
- 토큰은 화면에만 출력하고 저장소에 남기지 않는다. 브리지 쪽 .env에 넣어서 쓴다.
- 토큰이 새어 나갔으면 --reset으로 기존 토큰을 지우고 새로 발급한다.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from rest_framework.authtoken.models import Token

User = get_user_model()


class Command(BaseCommand):
    help = "시뮬레이션 브리지 전용 계정(sim-bridge)과 API 토큰을 만든다."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="sim-bridge", help="브리지 계정 이름 (기본 sim-bridge)")
        parser.add_argument("--reset", action="store_true", help="기존 토큰을 지우고 새로 발급")

    def handle(self, *args, **options):
        username = options["username"]
        user, created = User.objects.get_or_create(username=username, defaults={"first_name": "시뮬레이션 브리지"})
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
        if options["reset"]:
            Token.objects.filter(user=user).delete()
        token, _ = Token.objects.get_or_create(user=user)

        self.stdout.write(f"계정: {username} ({'새로 만듦' if created else '이미 있음'})")
        self.stdout.write(f"토큰: {token.key}")
        self.stdout.write("브리지 요청 헤더: Authorization: Token <토큰>")
