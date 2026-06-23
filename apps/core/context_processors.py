from django.conf import settings


def app_name_prefix(request):
    return {
        'app_name_prefix': settings.APP_NAME_PREFIX,
    }
