
from .auth_pkce import prune_expired_verifiers


class PKCEVerifierPruneMiddleware:
    """
    Scavenges expired PKCE code_verifier entries from the session
    on every request to prevent session bloat and replay attacks.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if hasattr(request, 'session') and request.session:
            prune_expired_verifiers(request.session)
        response = self.get_response(request)
        return response


class GeographicRoutingMiddleware:
    """
    Parses incoming HTTP_HOST components from right-to-left to dynamically
    bound localized spatial parameters directly onto the request object.

    Examples:
      - ride.iyou.me                      -> Global/System scope
      - us.ride.iyou.me                   -> Country: US
      - il.us.ride.iyou.me                -> State: IL, Country: US
      - dkc.il.us.ride.iyou.me            -> City/County: DKC, State: IL, Country: US
    """
    def __init__(self, get_response):
        self.get_response = get_response
        self.reserved_subdomains = {'admin', 'api', 'static', 'media', 'health'}

    def __call__(self, request):
        host = request.get_host().split(':')[0].lower()

        request.scope_context = {
            "is_localized": False,
            "country": None,
            "state": None,
            "locality": None,
            "raw_host": host
        }

        parts = host.split('.')

        try:
            if 'ride' in parts:
                ride_index = parts.index('ride')
                prefix_parts = parts[:ride_index]
            else:
                prefix_parts = []
        except ValueError:
            prefix_parts = []

        if prefix_parts:
            if prefix_parts[-1] not in self.reserved_subdomains:
                request.scope_context["is_localized"] = True

                if len(prefix_parts) >= 1:
                    request.scope_context["country"] = prefix_parts[-1]
                if len(prefix_parts) >= 2:
                    request.scope_context["state"] = prefix_parts[-2]
                if len(prefix_parts) >= 3:
                    request.scope_context["locality"] = prefix_parts[-3]

        response = self.get_response(request)
        return response
