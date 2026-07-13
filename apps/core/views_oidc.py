from urllib.parse import urlencode

from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.crypto import get_random_string

from mozilla_django_oidc.views import (
    OIDCAuthenticationRequestView as BaseRequestView,
    OIDCAuthenticationCallbackView as BaseCallbackView,
    OIDCLogoutView as BaseLogoutView,
)
from mozilla_django_oidc.utils import (
    absolutify,
    add_state_and_verifier_and_nonce_to_session,
    import_from_settings,
)

from .auth_pkce import (
    generate_code_verifier,
    compute_code_challenge,
    CODE_VERIFIER_LENGTH,
    CHALLENGE_METHOD,
)


class OIDCAuthenticationRequestView(BaseRequestView):
    """
    Custom authentication init view with PKCE always enabled.
    Replaces mozilla_django_oidc.views.OIDCAuthenticationRequestView.
    """

    http_method_names = ["get"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.OIDC_OP_AUTH_ENDPOINT = import_from_settings(
            "OIDC_OP_AUTHORIZATION_ENDPOINT"
        )
        self.OIDC_RP_CLIENT_ID = import_from_settings("OIDC_RP_CLIENT_ID")

    def get(self, request):
        state = get_random_string(import_from_settings("OIDC_STATE_SIZE", 32))
        redirect_field_name = import_from_settings(
            "OIDC_REDIRECT_FIELD_NAME", "next"
        )
        reverse_url = import_from_settings(
            "OIDC_AUTHENTICATION_CALLBACK_URL", "oidc_authentication_callback"
        )

        params = {
            "response_type": "code",
            "scope": import_from_settings("OIDC_RP_SCOPES", "openid email"),
            "client_id": self.OIDC_RP_CLIENT_ID,
            "redirect_uri": absolutify(request, reverse(reverse_url)),
            "state": state,
        }

        extra = import_from_settings("OIDC_AUTH_REQUEST_EXTRA_PARAMS", {})
        params.update(extra)

        nonce = get_random_string(import_from_settings("OIDC_NONCE_SIZE", 32))
        params.update({"nonce": nonce})

        code_verifier = generate_code_verifier(CODE_VERIFIER_LENGTH)
        code_challenge = compute_code_challenge(code_verifier, CHALLENGE_METHOD)
        params.update({
            "code_challenge": code_challenge,
            "code_challenge_method": CHALLENGE_METHOD,
        })

        add_state_and_verifier_and_nonce_to_session(
            request, state, params, code_verifier
        )

        next_url = self._get_next_url(request, redirect_field_name)
        request.session["oidc_login_next"] = next_url

        query = urlencode(params)
        redirect_url = f"{self.OIDC_OP_AUTH_ENDPOINT}?{query}"
        return HttpResponseRedirect(redirect_url)

    @staticmethod
    def _get_next_url(request, redirect_field_name):
        from mozilla_django_oidc.views import get_next_url
        return get_next_url(request, redirect_field_name)


class OIDCAuthenticationCallbackView(BaseCallbackView):
    pass


class OIDCLogoutView(BaseLogoutView):
    pass
