"""Réglages pilotés par variables d'environnement (voir .env.example).
Développement : aucune variable requise (DEBUG=1 par défaut). Production : DEBUG=0 et SECRET_KEY obligatoires."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = os.environ.get
flag = lambda k, d="0": env(k, d).strip().lower() in ("1", "true", "yes", "on")
split = lambda k, d="": [x.strip() for x in env(k, d).split(",") if x.strip()]

DEBUG = flag("DEBUG", "1")
SECRET_KEY = env("SECRET_KEY") or ("dev-insecure-key-do-not-use-in-production" if DEBUG else None)
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY est obligatoire quand DEBUG=0 (voir .env.example).")
ALLOWED_HOSTS = split("ALLOWED_HOSTS", "*" if DEBUG else "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = split("CSRF_TRUSTED_ORIGINS")
HTTPS = flag("HTTPS")              # 1 = le site est servi en HTTPS (cookies sécurisés, HSTS)
TRUST_PROXY = flag("TRUST_PROXY")  # 1 = derrière un reverse proxy (X-Forwarded-*)
ADMIN_URL = env("ADMIN_URL", "django-admin/")

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "annota.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages"]},
}]
WSGI_APPLICATION = "annota.wsgi.application"

# Données : dossier unique (base SQLite + images) à monter en volume / sauvegarder.
DATA_DIR = Path(env("DATA_DIR", str(BASE_DIR)))
if env("DATABASE_URL"):  # ex. postgres://user:motdepasse@db:5432/annota
    import dj_database_url
    DATABASES = {"default": dj_database_url.parse(env("DATABASE_URL"), conn_max_age=60)}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "db.sqlite3"}}
AUTH_USER_MODEL = "core.User"
LOGIN_URL, LOGIN_REDIRECT_URL, LOGOUT_REDIRECT_URL = "login", "home", "login"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE, TIME_ZONE, USE_I18N, USE_TZ = "en-us", env("TIME_ZONE", "Africa/Casablanca"), True, True
STATIC_URL, STATIC_ROOT = "static/", BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = DEBUG
# Les images ne sont JAMAIS servies directement : uniquement via /img/<id>/ après contrôle des droits.
MEDIA_URL, MEDIA_ROOT = "private-media/", DATA_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Imports volumineux : jusqu'à 1000 fichiers par requête, les gros fichiers passent par le disque.
DATA_UPLOAD_MAX_NUMBER_FILES = 1000
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
MAX_AUDIO_UPLOAD_SIZE = int(env("MAX_AUDIO_UPLOAD_SIZE", str(250 * 1024 * 1024)))
MAX_AUDIO_DURATION = int(env("MAX_AUDIO_DURATION", str(12 * 3600)))

# Traitement audio : les requêtes ne lancent jamais Whisper directement. Elles
# créent un job traité par ``python manage.py process_transcriptions`` (ou un
# worker équivalent). ``disabled`` est le choix sûr tant que le modèle n'est pas
# installé. Les variables ne contiennent aucun secret par défaut.
WHISPER_MODE = env("WHISPER_MODE", "disabled").lower()  # disabled | local | external
WHISPER_MODEL = env("WHISPER_MODEL", "base")
WHISPER_EXTERNAL_URL = env("WHISPER_EXTERNAL_URL", "")
WHISPER_EXTERNAL_TIMEOUT = int(env("WHISPER_EXTERNAL_TIMEOUT", "3600"))
PYANNOTE_AUTH_TOKEN = env("PYANNOTE_AUTH_TOKEN", "")
PYANNOTE_MODEL = env("PYANNOTE_MODEL", "pyannote/speaker-diarization-3.1")

# Sécurité
SESSION_COOKIE_AGE = int(env("SESSION_HOURS", "12")) * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if TRUST_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True
if HTTPS and not DEBUG:
    SECURE_HSTS_SECONDS, SECURE_HSTS_INCLUDE_SUBDOMAINS = 31536000, True
    SECURE_SSL_REDIRECT = flag("SSL_REDIRECT", "1")
if not DEBUG:
    STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}}

LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"console": {"class": "logging.StreamHandler"}},
           "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")}}
