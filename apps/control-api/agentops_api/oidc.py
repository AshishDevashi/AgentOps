"""OIDC discovery, authorization-code exchange, and ID token validation."""

import json
from base64 import urlsafe_b64encode
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from hmac import digest
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from agentops_domain.wire import is_endpoint

from agentops_api.problems import Problem


def token_digest(value: str) -> bytes:
    return sha256(value.encode("utf-8")).digest()


def base64url(value: bytes) -> str:
    return urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class Settings:
    issuer: str
    client_id: str
    origin: str
    signing_key: bytes = field(repr=False)
    client_secret: str | None = field(default=None, repr=False)
    proxy: str | None = None

    def __post_init__(self) -> None:
        origin = urlsplit(self.origin)
        if (
            not is_endpoint(self.issuer)
            or not is_endpoint(self.origin)
            or origin.scheme != "https"
            or origin.path
            or self.issuer.endswith("/")
            or not self.client_id
            or len(self.signing_key) < 32
            or (
                self.proxy is not None
                and (
                    not self.proxy.startswith("https://")
                    or not is_endpoint(self.proxy)
                    or urlsplit(self.proxy).path
                )
            )
        ):
            raise ValueError("Invalid OIDC or browser session configuration.")

    @property
    def callback(self) -> str:
        return self.origin + "/api/v1/auth/callback"

    def bind(self, label: str, value: str) -> str:
        return base64url(
            digest(self.signing_key, f"{label}\0{value}".encode(), "sha256")
        )


class OIDC:
    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def _fetch(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        form: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            with client.stream(method, url, data=form) as response:
                if method == "POST" and response.status_code in (400, 401):
                    raise Problem(
                        401,
                        "invalid_authorization_code",
                        "Sign in again to continue.",
                    )
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 262144:
                        raise ValueError("Oversized OIDC response")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("Invalid OIDC document")
        except (httpx.HTTPError, ValueError):
            raise Problem(
                503,
                "identity_provider_unavailable",
                "Identity provider request failed.",
            ) from None
        return result

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=5,
            trust_env=False,
            follow_redirects=False,
            transport=self.transport,
            proxy=self.settings.proxy,
            headers={"Accept": "application/json"},
        )

    def _metadata(self, client: httpx.Client) -> dict[str, str]:
        issuer = self.settings.issuer
        body = self._fetch(client, "GET", issuer + "/.well-known/openid-configuration")
        if body.get("issuer") != issuer:
            raise Problem(
                503, "identity_provider_unavailable", "Identity issuer mismatch."
            )
        endpoints: dict[str, str] = {}
        owner = urlsplit(issuer)
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            value = body.get(key)
            if (
                not isinstance(value, str)
                or not is_endpoint(value)
                or (urlsplit(value).scheme, urlsplit(value).netloc)
                != (owner.scheme, owner.netloc)
            ):
                raise Problem(
                    503,
                    "identity_provider_unavailable",
                    "Invalid identity provider metadata.",
                )
            endpoints[key] = value
        return endpoints

    def authorization_url(self, state: str) -> str:
        with self._client() as client:
            endpoint = self._metadata(client)["authorization_endpoint"]
        pkce = self.settings.bind("pkce", state)
        return (
            endpoint
            + "?"
            + urlencode(
                {
                    "client_id": self.settings.client_id,
                    "redirect_uri": self.settings.callback,
                    "response_type": "code",
                    "scope": "openid",
                    "state": state,
                    "nonce": self.settings.bind("nonce", state),
                    "code_challenge": base64url(token_digest(pkce)),
                    "code_challenge_method": "S256",
                }
            )
        )

    def exchange(self, code: str, state: str) -> str:
        with self._client() as client:
            endpoints = self._metadata(client)
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.settings.client_id,
                "redirect_uri": self.settings.callback,
                "code_verifier": self.settings.bind("pkce", state),
            }
            if self.settings.client_secret:
                form["client_secret"] = self.settings.client_secret
            body = self._fetch(client, "POST", endpoints["token_endpoint"], form)
            jwks = self._fetch(client, "GET", endpoints["jwks_uri"])
        return self.validate_token(
            body.get("id_token"), jwks, self.settings.bind("nonce", state)
        )

    def validate_token(self, token: object, jwks: dict[str, Any], nonce: str) -> str:
        try:
            if not isinstance(token, str) or len(token) > 16384:
                raise ValueError("Invalid token")
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str):
                raise ValueError("Invalid token header")
            candidates = [
                entry
                for entry in jwks["keys"]
                if entry.get("kid") == kid
                and entry.get("use", "sig") == "sig"
                and entry.get("kty") == "RSA"
            ]
            if len(candidates) != 1:
                raise ValueError("Unknown signing key")
            key = jwt.PyJWK.from_dict(candidates[0], algorithm="RS256").key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.settings.client_id,
                issuer=self.settings.issuer,
                options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            )
            subject = claims["sub"]
            audiences = claims["aud"]
            if (
                claims.get("nonce") != nonce
                or not isinstance(subject, str)
                or not 0 < len(subject) <= 255
                or (
                    isinstance(audiences, list)
                    and len(audiences) > 1
                    and claims.get("azp") != self.settings.client_id
                )
                or ("azp" in claims and claims["azp"] != self.settings.client_id)
            ):
                raise ValueError("Invalid token claims")
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError):
            raise Problem(
                401, "invalid_identity_token", "Identity token validation failed."
            ) from None
        return subject
