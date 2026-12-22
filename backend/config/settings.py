"""LineSync 백엔드 설정."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-linesync-secret-key-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"
# 시뮬레이션 PC가 접속할 때 쓰는 이 PC의 IP는 .env의 DJANGO_ALLOWED_HOSTS에 적는다 (쉼표로 여러 개)
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"] + [
    h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",") if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "accounts",
    "cell",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
]

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}

CORS_ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

# ---- LineSync 전용 설정 ----
# RMF 연동 방식: "mock"(기본, 웹 개발·발표 대비) 또는 "rmf"(시뮬레이션 PC에서 브리지 연결)
RMF_MODE = os.getenv("RMF_MODE", "mock")
AMR_IDS = ["AMR-1", "AMR-2"]

# 학습된 운반 시간 예측 모델 위치
ML_MODEL_PATH = BASE_DIR / "ml" / "artifacts" / "travel_model.joblib"

# SSAFY GMS (OpenAI 호환) — 키는 .env에만 둔다
GMS_KEY = os.getenv("GMS_KEY", "")
GMS_BASE_URL = os.getenv("GMS_BASE_URL", "https://gms.ssafy.io/gmsapi/api.openai.com/v1")
GMS_MODEL = os.getenv("GMS_MODEL", "gpt-6-luna")
# 모델마다 받는 값이 다르다 (gpt-6-luna: none·low 등, 예전 gpt-5-nano의 minimal은 안 받음)
GMS_REASONING_EFFORT = os.getenv("GMS_REASONING_EFFORT", "none")

# YouTube Data API v3 (F1302) — 키는 .env에만 둔다
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")
