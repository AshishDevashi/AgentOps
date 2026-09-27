from secrets import token_bytes

from agentops_domain.workload import authorize_request, valid_request


def test_worker_proof_binds_method_target_audience_and_expiry() -> None:
    key = token_bytes(32)
    target = "/internal/invocations/example"
    proof = authorize_request(key, "POST", target, now=10)
    assert valid_request(key, "POST", target, proof, now=11)
    assert not valid_request(key, "POST", target, proof, now=30)
    assert not valid_request(key, "POST", target, proof, now=5)
    assert not valid_request(key, "GET", target, proof, now=11)
    assert not valid_request(key, "POST", target + "/other", proof, now=11)
    assert not valid_request(token_bytes(32), "POST", target, proof, now=11)
    assert not valid_request(key, "POST", target, "Bearer fake", now=11)
