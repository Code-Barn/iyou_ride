import json
import hashlib
import time
import coincurve

CLOCK_SKEW_GRACE_SECONDS = 900


def canonical_serialize_event(event: dict) -> bytes:
    serialized_array = [
        0,
        str(event["pubkey"]).lower(),
        int(event["created_at"]),
        int(event["kind"]),
        event["tags"],
        str(event["content"])
    ]
    return json.dumps(
        serialized_array,
        separators=(',', ':'),
        ensure_ascii=False
    ).encode('utf-8')


def verify_nostr_event(event: dict) -> tuple[bool, str]:
    """
    Executes strict type coercion and mathematical BIP-340 Schnorr verification
    using the system's coincurve layer. Zero bypass shortcuts allowed.
    """
    try:
        required_fields = ("id", "pubkey", "sig", "created_at", "kind", "tags", "content")
        if not all(k in event for k in required_fields):
            return False, "Malformed event: Missing envelope attributes."

        event["pubkey"] = str(event["pubkey"]).lower()
        event["id"] = str(event["id"]).lower()
        event["sig"] = str(event["sig"]).lower()
        event["kind"] = int(event["kind"])
        event["created_at"] = int(event["created_at"])
        event["content"] = str(event["content"])

        if not isinstance(event["tags"], list):
            return False, "Malformed event: Tags attribute must be a structured list."

        current_time = int(time.time())
        if event["created_at"] > current_time + CLOCK_SKEW_GRACE_SECONDS:
            return False, "Temporal Violation: Event timestamp drifts too far into the future."

        canonical_bytes = canonical_serialize_event(event)
        calculated_hash = hashlib.sha256(canonical_bytes).digest()

        if calculated_hash.hex() != event["id"]:
            return False, "Hash Mismatch: Calculated SHA-256 value does not equal event ID."

        pubkey_bytes = bytes.fromhex(event["pubkey"])
        sig_bytes = bytes.fromhex(event["sig"])

        pk = coincurve.PublicKeyXOnly(pubkey_bytes)
        if not pk.verify(sig_bytes, calculated_hash):
            return False, "Cryptographic Mismatch: Invalid BIP-340 Schnorr signature."

        return True, ""

    except Exception as e:
        return False, f"Verification loop failure: {str(e)}"
