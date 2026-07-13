from django.contrib import admin
from django.urls import path, include

from core.views_oidc import (
    OIDCAuthenticationRequestView,
    OIDCAuthenticationCallbackView,
    OIDCLogoutView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('oidc/authenticate/', OIDCAuthenticationRequestView.as_view(), name='oidc_authentication_init'),
    path('oidc/callback/', OIDCAuthenticationCallbackView.as_view(), name='oidc_authentication_callback'),
    path('oidc/logout/', OIDCLogoutView.as_view(), name='oidc_logout'),
    path('', include('core.urls')),
]
