"""Short-lived, audience-bound authentication for private worker requests."""

from hashlib import sha256
from hmac import compare_digest, digest
from time import time

AUDIENCE = "agentops.gateway.worker.v1"
LIFETIME_SECONDS = 20


def deployment_key(value: str) -> bytes:
    key = bytes.fromhex(value)
    if len(key) != 32:
        raise ValueError("Expected a deployment key of 32 bytes.")
    return key


def authorize_request(
    key: bytes, method: str, target: str, *, now: int | None = None
) -> str:
    expires = (int(time()) if now is None else now) + LIFETIME_SECONDS
    message = f"{AUDIENCE}\n{method}\n{target}\n{expires}".encode("ascii")
    return f"Worker {expires}.{digest(key, message, sha256).hex()}"


def valid_request(
    key: bytes, method: str, target: str, header: str | None, *, now: int | None = None
) -> bool:
    scheme, _, proof = (header or "").partition(" ")
    expiry, _, signature = proof.partition(".")
    if (
        scheme != "Worker"
        or not expiry.isascii()
        or not expiry.isdecimal()
        or len(expiry) > 12
        or len(signature) != 64
        or not signature.isascii()
    ):
        return False
    current = int(time()) if now is None else now
    expires = int(expiry)
    if not current < expires <= current + LIFETIME_SECONDS + 2:
        return False
    expected = authorize_request(key, method, target, now=expires - LIFETIME_SECONDS)
    return compare_digest(header or "", expected)
