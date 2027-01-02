"""
Django settings for cs_cas project.

Environment-specific values and secrets are read from environment variables. In local development they are loaded
from the `.env` file at the project root (copy `.env.example` to `.env`). Real environment variables take precedence
over values in `.env`.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/topics/settings/

For the full list of settings and their values, see
https://docs.djangoproject.com/en/6.1/ref/settings/
"""
from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / '.env')


# Core settings
# See https://docs.djangoproject.com/en/6.1/howto/deployment/checklist/

SECRET_KEY = env.str('DJANGO_SECRET_KEY')

DEBUG = env.bool('DJANGO_DEBUG', default=False)

ALLOWED_HOSTS = env.list('DJANGO_ALLOWED_HOSTS', default=[])

TWO_FACTOR_PATCH_ADMIN = False

# Application definition

INSTALLED_APPS = [
    'daphne',  # first, so `runserver` serves WebSockets too (Django Channels)
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',

    # Third-party apps
    'ninja',  # provides manage.py export_openapi_schema, and serves the API docs' assets locally
    'pgtrigger',
    'phonenumber_field',
    'ninja_jwt',
    'django_otp',
    'django_otp.plugins.otp_totp',
    'two_factor',
    'two_factor.plugins.phonenumber',

    # Local apps
    'common',
    'myadmin',
    'myauth',
    'catalogs',
    'ships_cabins',
    'routes',
    'seasons_sailings',
    'pricing',
    'discounts',
    'selling',
    'import_export',
    'reports',
    'realtime',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django_otp.middleware.OTPMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'cs_cas.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'cs_cas.wsgi.application'
ASGI_APPLICATION = 'cs_cas.asgi.application'  # HTTP and WebSockets (cs_cas/asgi.py)


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env.str('POSTGRES_DB'),
        'USER': env.str('POSTGRES_USER'),
        'PASSWORD': env.str('POSTGRES_PASSWORD'),
        'HOST': env.str('POSTGRES_HOST', default='localhost'),
        'PORT': env.int('POSTGRES_PORT', default=5432),
        'OPTIONS': {
            'connect_timeout': 5,
        }
    }
}


# Password validation
# https://docs.djangoproject.com/en/6.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Use Argon2 as the default storage algorithm for passwords
# https://docs.djangoproject.com/en/6.1/topics/auth/passwords/
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_USER_MODEL = 'myauth.User'

# ModelBackend handles sign-in and the Django admin; RolePermissionBackend gives users their roles' permissions.
AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'myadmin.backends.RolePermissionBackend',
]

# Two-Factor Authentication (SMS) and email delivery. The defaults print messages to the console; set real
# backends per environment.
TWO_FACTOR_SMS_GATEWAY = env.str('TWO_FACTOR_SMS_GATEWAY', default='two_factor.gateways.fake.Fake')
EMAIL_BACKEND_PATH = env.str('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
MAILERS = {"default": {"BACKEND": EMAIL_BACKEND_PATH}}
# Any provider that accepts SMTP (spec2 2: "provider-agnostic, e.g. SendGrid"): set EMAIL_BACKEND to the SMTP backend.
if EMAIL_BACKEND_PATH == 'django.core.mail.backends.smtp.EmailBackend':
    MAILERS["default"]["OPTIONS"] = {
        'host': env.str('EMAIL_HOST'),
        'port': env.int('EMAIL_PORT', default=587),
        'username': env.str('EMAIL_HOST_USER', default=''),
        'password': env.str('EMAIL_HOST_PASSWORD', default=''),
        'use_tls': env.bool('EMAIL_USE_TLS', default=True),
    }
DEFAULT_FROM_EMAIL = env.str('DEFAULT_FROM_EMAIL', default='no-reply@example.com')

# Browser push (Web Push with VAPID; spec.html 15C). Without the keys, browser push is off and only email is sent.
VAPID_PUBLIC_KEY = env.str('VAPID_PUBLIC_KEY', default='')
VAPID_PRIVATE_KEY = env.str('VAPID_PRIVATE_KEY', default='')
VAPID_SUBJECT = env.str('VAPID_SUBJECT', default=f'mailto:{DEFAULT_FROM_EMAIL}')

# Logging settings for debugging purposes
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'level': 'DEBUG',
            'class': 'logging.StreamHandler',
        },
    },
    'loggers': {
        'two_factor': {
            'handlers': ['console'],
            'level': 'INFO',
        }
    }
}

# JWT environment var settings
NINJA_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),

    # aud/iss claims
    'AUDIENCE': 'cscas-client',
    'ISSUER': 'cscas-api',

    # algorithm choice
    # keep default for now, switch to RS256 later
    # 'ALGORITHM': 'RS256',
    # 'SIGNING_KEY':
    # 'VERIFYING_KEY':

    # clock skew
    'LEEWAY': 60, # seconds (±60s)
}

REFRESH_COOKIE_KEY = 'cscas-refresh'
REFRESH_IDLE_TIMEOUT = timedelta(days=7)

# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = 'static/'

# Default primary key field type
# https://docs.djangoproject.com/en/6.1/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Redis: the cache, and (through common/redis.py) the recent real-time events and the collaborative locks
REDIS_URL = env.str('REDIS_URL')
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        }
    }
}

# Object Storage (S3-compatible: Silo locally, AWS S3 or similar in production)
S3_ENDPOINT_URL = env.str('S3_ENDPOINT_URL')
S3_ACCESS_KEY = env.str('S3_ACCESS_KEY')
S3_SECRET_KEY = env.str('S3_SECRET_KEY')
S3_BUCKET_NAME = env.str('S3_BUCKET_NAME')
S3_PUBLIC_URL = env.str('S3_PUBLIC_URL')  # base URL for public file access

# Cabin map deck plans (SVG, JPG or PNG): the largest file accepted.
CABIN_MAP_MAX_BYTES = env.int('CABIN_MAP_MAX_BYTES', default=10 * 1024 * 1024)

# External integrations
GOOGLE_PLACES_API_KEY = env.str('GOOGLE_PLACES_API_KEY', default='')

# Background jobs (cs_cas/celery.py). Redis is the broker, in its own database apart from the cache. The beat
# scheduler runs the sweeps every minute: expiring holds past their expiry, sending due reminder emails, and
# recording (and announcing) discounts that have started or ended. It announces expired collaborative locks every 10
# seconds, as often as their holders send heartbeats.
CELERY_BROKER_URL = env.str('CELERY_BROKER_URL', default='redis://localhost:6378/1')
CELERY_BEAT_SCHEDULE = {
    'expire-overdue-holds': {'task': 'selling.tasks.expire_overdue_holds', 'schedule': 60.0},
    'send-hold-reminders': {'task': 'selling.tasks.send_hold_reminders', 'schedule': 60.0},
    'update-discount-statuses': {'task': 'discounts.tasks.update_discount_statuses', 'schedule': 60.0},
    'announce-lock-expiries': {'task': 'realtime.tasks.announce_lock_expiries', 'schedule': 10.0},
}

# Real-time updates (spec.html 8; docs/realtime.md). Events reach every server process through Redis, in a database
# of their own. A socket may listen to at most WS_MAX_ROOMS_PER_USER rooms (spec.html 15C).
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {'hosts': [env.str('CHANNELS_REDIS_URL', default='redis://localhost:6378/2')]},
    },
}
WS_MAX_ROOMS_PER_USER = env.int('WS_MAX_ROOMS_PER_USER', default=200)

# Collaborative locks (realtime/services/locks.py): a lock lasts LOCK_TTL_SECONDS unless its holder sends a heartbeat,
# which clients do every LOCK_HEARTBEAT_SECONDS (spec.html 8: "TTL 60s; heartbeat 10s"). Sockets send presence
# heartbeats as often, and stop counting as viewing a sailing after as long (realtime/services/presence.py).
LOCK_TTL_SECONDS = env.int('LOCK_TTL_SECONDS', default=60)
LOCK_HEARTBEAT_SECONDS = env.int('LOCK_HEARTBEAT_SECONDS', default=10)
if not 0 < LOCK_HEARTBEAT_SECONDS < LOCK_TTL_SECONDS:
    raise ImproperlyConfigured('LOCK_HEARTBEAT_SECONDS must be more than 0 and less than LOCK_TTL_SECONDS.')

# Exchange rates: a live rate older than this many hours is still used, but marked stale.
FX_STALE_AFTER_HOURS = env.int('FX_STALE_AFTER_HOURS', default=12)
if FX_STALE_AFTER_HOURS < 1:
    raise ImproperlyConfigured('FX_STALE_AFTER_HOURS must be a whole number of hours, 1 or more.')
