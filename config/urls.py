from django.contrib import admin
from django.urls import path, include

from core.views_oidc import (
    PKCEOIDCLogoutView,
    PKCEOIDCAuthenticationRequestView,
    PKCEOIDCAuthenticationCallbackView,
    OIDCLogoutView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('oidc/authenticate/', PKCEOIDCAuthenticationRequestView.as_view(), name='oidc_authentication_init'),
    path('oidc/callback/', PKCEOIDCAuthenticationCallbackView.as_view(), name='oidc_authentication_callback'),
    path('oidc/logout/', PKCEOIDCLogoutView.as_view(), name='oidc_logout'),
    path('', include('core.urls')),
]
