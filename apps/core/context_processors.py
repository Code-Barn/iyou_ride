from django.conf import settings


def satellite_urls(request):
    raw = settings.APP_NAME_PREFIX
    prefix = raw.removeprefix("iyou-") if raw else "ride"
    return {
        "app_prefix": prefix,
    }
