import hashlib
import base64
import secrets
import time

from django.utils.crypto import get_random_string

CODE_VERIFIER_MIN_LENGTH = 43
CODE_VERIFIER_MAX_LENGTH = 128
CODE_VERIFIER_LENGTH = 64
CHALLENGE_METHOD = "S256"
VERIFIER_TTL_SECONDS = 600


def base64_url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_code_verifier(length: int = CODE_VERIFIER_LENGTH) -> str:
    if not (CODE_VERIFIER_MIN_LENGTH <= length <= CODE_VERIFIER_MAX_LENGTH):
        raise ValueError(
            f"code_verifier length must be between "
            f"{CODE_VERIFIER_MIN_LENGTH} and {CODE_VERIFIER_MAX_LENGTH}"
        )
    return get_random_string(length)


def compute_code_challenge(verifier: str, method: str = CHALLENGE_METHOD) -> str:
    if method == "plain":
        return verifier
    if method == "S256":
        return base64_url_encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        )
    raise ValueError(f"unsupported challenge method: {method}")


def generate_pkce_pair(length: int = CODE_VERIFIER_LENGTH):
    verifier = generate_code_verifier(length)
    challenge = compute_code_challenge(verifier)
    return verifier, challenge


def verify_pkce(verifier: str, challenge: str, method: str = CHALLENGE_METHOD) -> bool:
    expected = compute_code_challenge(verifier, method)
    return secrets.compare_digest(expected, challenge)


def prune_expired_verifiers(session, now: float | None = None):
    if now is None:
        now = time.time()
    states = session.get("oidc_states")
    if not isinstance(states, dict):
        return
    expired = [
        state for state, data in states.items()
        if data.get("added_on", 0) + VERIFIER_TTL_SECONDS < now
    ]
    for state in expired:
        del states[state]
    if expired and hasattr(session, 'save'):
        session.save()
