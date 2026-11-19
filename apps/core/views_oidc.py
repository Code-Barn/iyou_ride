from typing import Any
from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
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


# Loop-safe silent SSO state (canonical SSOT: docs/ecosystem_shared/auth_pkce.py).
SESSION_KEY_SSO_SILENT_ATTEMPTED = "sso_silent_attempted"
SESSION_KEY_SSO_SILENT_INFLIGHT = "sso_silent_inflight"
SESSION_KEY_OIDC_LOGIN_NEXT = "oidc_login_next"
SSO_HINT_COOKIE = "iyou_sso_hint"
SILENT_SSO_ERRORS = {
    "login_required",
    "interaction_required",
    "consent_required",
    "account_selection_required",
}


class PKCEOIDCAuthenticationRequestView(OIDCAuthenticationRequestView):
    def get_extra_params(self, request):
        """Attach ``prompt=none`` only to a one-shot silent SSO attempt.

        Interactive clicks on the Layer 1 ``Authenticate`` link never carry
        ``prompt=none`` because the inflight flag is only latched by
        ``SilentSSOMiddleware``.
        """
        parent_method = getattr(super(), "get_extra_params", None)
        params = dict(parent_method(request) or {}) if parent_method else {}
        if request.session.pop(SESSION_KEY_SSO_SILENT_INFLIGHT, False):
            params["prompt"] = "none"
        return params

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
            params.update(self.get_extra_params(request))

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
    def login_success(self):
        if hasattr(self, 'request') and self.request and hasattr(self.request, 'session'):
            self.request.session.pop(SESSION_KEY_SSO_SILENT_ATTEMPTED, None)
            self.request.session.pop(SESSION_KEY_SSO_SILENT_INFLIGHT, None)
        return super().login_success()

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


    def login_failure(self):
        """Recover cleanly from a silent ``prompt=none`` probe.

        iyou_idp answers ``login_required`` / ``interaction_required`` when no
        master session exists. For a silent attempt this is not an error: latch
        the session, return to the originally requested URL, and show no error
        banner. Interactive failures keep the library's normal behavior.
        """
        request = getattr(self, "request", None)
        if (
            request is not None
            and hasattr(request, "session")
            and request.GET.get("error") in SILENT_SSO_ERRORS
            and (
                request.session.pop(SESSION_KEY_SSO_SILENT_INFLIGHT, False)
                or request.COOKIES.get(SSO_HINT_COOKIE) == "1"
            )
        ):
            request.session[SESSION_KEY_SSO_SILENT_ATTEMPTED] = True
            next_url = request.session.pop(SESSION_KEY_OIDC_LOGIN_NEXT, None)
            return HttpResponseRedirect(
                next_url or getattr(settings, "LOGIN_REDIRECT_URL", "/")
            )
        return super().login_failure()


class PKCEOIDCLogoutView(OIDCLogoutView):
    """Seamless GET and POST logout with federated IdP session termination.

    Flushes the local Django session, then chains to the master IdP's
    ``/auth/logout/?next=...`` so the central OIDC session is destroyed too —
    preventing a "false logout" where another satellite silently restores the
    user from the still-authenticated IdP. The ``iyou_sso_hint`` cookie is
    removed in the same response so silent SSO cannot reverse the logout.
    """

    def get(self, request, *args, **kwargs):
        return self.post(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        logout(request)
        idp_base = getattr(settings, "IDP_BASE_PUBLIC_URL", "https://iyou.me").rstrip("/")
        next_url = getattr(settings, "IDP_LOGOUT_RETURN_URL", "/")
        response = redirect(f"{idp_base}/auth/logout/?{urlencode({'next': next_url})}")
        response.delete_cookie(
            SSO_HINT_COOKIE,
            domain=None if getattr(settings, "DEBUG", False) else ".iyou.me",
        )
        return response

OIDCLogoutView = PKCEOIDCLogoutView


class SilentSSOMiddleware:
    """One-shot, loop-safe ``prompt=none`` probe for anonymous GET requests.

    Must run after ``SessionMiddleware`` and ``AuthenticationMiddleware`` so
    ``request.session`` and ``request.user`` are available. A returning
    visitor whose browser still carries ``iyou_sso_hint=1`` gets exactly one
    silent chance to re-authenticate from the master IdP session. Both the
    in-flight redirect and its eventual outcome are latched in the session,
    so neither successful nor failed probes can recur in this session.

    OIDC endpoints, admin, static assets and health checks are exempt. The
    interactive Layer 1 ``Authenticate`` link remains the user-facing fallback
    and never receives ``prompt=none``.
    """

    EXEMPT_PREFIXES = (
        "/oidc/authenticate/",
        "/oidc/callback/",
        "/oidc/logout/",
        "/auth/logout/",
        "/admin/",
        "/static/",
        "/health",
    )

    def __init__(self, get_response: Any) -> None:
        self.get_response = get_response
        self.enabled = getattr(settings, "SSO_SILENT_ENABLED", True)

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if self.enabled and self._should_probe(request):
            session = request.session
            session[SESSION_KEY_SSO_SILENT_INFLIGHT] = True
            session[SESSION_KEY_OIDC_LOGIN_NEXT] = request.get_full_path()
            session.save()
            return HttpResponseRedirect(reverse("oidc_authentication_init"))
        return self.get_response(request)

    def _should_probe(self, request: HttpRequest) -> bool:
        if getattr(request, "method", None) != "GET":
            return False
        path = str(getattr(request, "path", "") or "")
        if any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
            return False
        if "error" in getattr(request, "GET", {}):
            return False

        user = getattr(request, "user", None)
        if user is None or getattr(user, "is_authenticated", False):
            return False
        if getattr(request, "COOKIES", {}).get(SSO_HINT_COOKIE) != "1":
            return False

        session = getattr(request, "session", None)
        if session is None:
            return False
        if session.get(SESSION_KEY_SSO_SILENT_ATTEMPTED):
            return False
        if session.get(SESSION_KEY_SSO_SILENT_INFLIGHT):
            return False
        return True


class PKCEVerifierCleanupMiddleware:
    """Evicts stale PKCE code_verifier keys older than 300s from the session."""

    def __init__(self, get_response: Any) -> None:
        self.get_response = get_response
        self.max_age_seconds = getattr(
            settings,
            "OIDC_PKCE_VERIFIER_MAX_AGE_SECONDS",
            300,
        )

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self.cleanup_stale_verifier(request)
        return self.get_response(request)

    def cleanup_stale_verifier(self, request: HttpRequest) -> bool:
        """Remove stale PKCE verifier keys from request.session."""
        if not hasattr(request, "session"):
            return False

        has_key = (
            "_pkce_cv" in request.session
            or "pkce_code_verifier" in request.session
        )
        if not has_key:
            return False

        created_at = request.session.get("_pkce_cv_ts")
        now = time.time()
        is_stale = (
            created_at is None
            or not isinstance(created_at, (int, float))
            or (now - float(created_at)) > self.max_age_seconds
        )
        if is_stale:
            request.session.pop("_pkce_cv", None)
            request.session.pop("pkce_code_verifier", None)
            request.session.pop("_pkce_cv_ts", None)
            request.session.modified = True
            return True
        return False
