from datetime import UTC, datetime, timedelta

import jwt
import pytest
from agentops_api.oidc import OIDC, Settings
from agentops_api.problems import Problem
from cryptography.hazmat.primitives.asymmetric import rsa


@pytest.mark.parametrize(
    "defect", ["expired", "issuer", "audience", "signature", "nonce"]
)
def test_rejects_invalid_tokens(defect: str) -> None:
    settings = Settings(
        "http://127.0.0.1:8080/realm", "local-client", "https://localhost", bytes(32)
    )
    signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    trusted = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        if defect == "signature"
        else signing
    )
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(trusted.public_key(), as_dict=True)
    assert isinstance(jwk, dict)
    jwk["kid"] = "fixture"
    now = datetime.now(UTC)
    claims = {
        "iss": "https://wrong.invalid" if defect == "issuer" else settings.issuer,
        "sub": "synthetic-user",
        "aud": "other-client" if defect == "audience" else settings.client_id,
        "nonce": "wrong" if defect == "nonce" else "expected",
        "iat": now - timedelta(minutes=2),
        "exp": now + timedelta(seconds=-1 if defect == "expired" else 45),
    }
    token = jwt.encode(claims, signing, algorithm="RS256", headers={"kid": "fixture"})
    with pytest.raises(Problem) as failure:
        OIDC(settings).validate_token(token, {"keys": [jwk]}, "expected")
    assert failure.value.status == 401
