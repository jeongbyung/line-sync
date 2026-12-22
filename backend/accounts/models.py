from django.conf import settings
from django.db import models


class Profile(models.Model):
    """사용자 역할 (F01). 조회는 누구나 하고, 일을 바꾸는 기능만 역할로 나눈다.

    역할이 생기기 전에 만든 계정은 Profile이 없다. 그런 계정은 프로필 화면에서 한 번 고른다.
    """

    class Role(models.TextChoices):
        PRODUCTION = "production", "생산 관리자"
        QUALITY = "quality", "품질 담당자"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField("역할", max_length=12, choices=Role.choices)

    def __str__(self):
        return f"{self.user.username}({self.get_role_display()})"
