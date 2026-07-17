import hashlib
import logging
from base64 import urlsafe_b64encode
from urllib.parse import urlencode

from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.crypto import get_random_string

from mozilla_django_oidc.views import (
    OIDCAuthenticationRequestView,
    OIDCAuthenticationCallbackView,
    OIDCLogoutView,
)
from mozilla_django_oidc.utils import (
    absolutify,
    add_state_and_verifier_and_nonce_to_session,
    import_from_settings,
)

logger = logging.getLogger(__name__)

SESSION_KEY_CODE_VERIFIER = "pkce_code_verifier"


class PKCEOIDCAuthenticationRequestView(OIDCAuthenticationRequestView):
    """Generate a PKCE code_verifier, compute its S256 code_challenge,
    and redirect the user-agent to iyou_idp with both injected into the
    authorization request parameters.

    The verifier is persisted in request.session['pkce_code_verifier']
    so it survives the round-trip through the OP without server-side state.
    """

    http_method_names = ["get"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.OIDC_OP_AUTH_ENDPOINT = import_from_settings(
            "OIDC_OP_AUTHORIZATION_ENDPOINT"
        )
        self.OIDC_RP_CLIENT_ID = import_from_settings("OIDC_RP_CLIENT_ID")

    def get(self, request):
        try:
            state = get_random_string(import_from_settings("OIDC_STATE_SIZE", 32))
            redirect_field_name = import_from_settings(
                "OIDC_REDIRECT_FIELD_NAME", "next"
            )
            reverse_url = import_from_settings(
                "OIDC_AUTHENTICATION_CALLBACK_URL", "oidc_authentication_callback"
            )

            code_verifier = self._generate_code_verifier()
            code_challenge = urlsafe_b64encode(
                hashlib.sha256(code_verifier.encode("utf-8")).digest()
            ).decode("utf-8").rstrip("=")

            request.session[SESSION_KEY_CODE_VERIFIER] = code_verifier

            params = {
                "response_type": "code",
                "scope": import_from_settings("OIDC_RP_SCOPES", "openid profile email"),
                "client_id": self.OIDC_RP_CLIENT_ID,
                "redirect_uri": absolutify(request, reverse(reverse_url)),
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }

            extra = import_from_settings("OIDC_AUTH_REQUEST_EXTRA_PARAMS", {})
            params.update(extra)

            nonce = get_random_string(import_from_settings("OIDC_NONCE_SIZE", 32))
            params.update({"nonce": nonce})

            add_state_and_verifier_and_nonce_to_session(
                request, state, params, code_verifier
            )

            next_url = self._get_next_url(request, redirect_field_name)
            request.session["oidc_login_next"] = next_url
            request.session.save()

            query = urlencode(params)
            redirect_url = f"{self.OIDC_OP_AUTH_ENDPOINT}?{query}"
            return HttpResponseRedirect(redirect_url)

        except Exception:
            logger.exception("PKCE auth request failed")
            return HttpResponseRedirect(
                import_from_settings("LOGIN_REDIRECT_URL_FAILURE", "/")
            )

    @staticmethod
    def _get_next_url(request, redirect_field_name):
        from mozilla_django_oidc.views import get_next_url
        return get_next_url(request, redirect_field_name)

    @staticmethod
    def _generate_code_verifier():
        import secrets
        return secrets.token_urlsafe(64)


class PKCEOIDCAuthenticationCallbackView(OIDCAuthenticationCallbackView):
    """Rule 3: Override get_backend_kwargs(), NOT get().

    Pops the PKCE code_verifier from the session and forwards it to the
    authentication backend via the kwargs dictionary.
    """

    def get_backend_kwargs(self, request):
        kwargs = super().get_backend_kwargs(request)

        code_verifier = request.session.pop(SESSION_KEY_CODE_VERIFIER, None)

        if code_verifier is None:
            logger.warning(
                "No pkce_code_verifier in session -- possible replay, "
                "cookie rotation failure, or direct callback access"
            )

        kwargs.update({"code_verifier": code_verifier})
        return kwargs


class OIDCLogoutView(OIDCLogoutView):
    pass
