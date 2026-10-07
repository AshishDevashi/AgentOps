"""Start an HTTPS service without a writable root or on-disk private key."""

import os
import sys
from contextlib import ExitStack
from typing import BinaryIO


def material(value: str, files: ExitStack) -> BinaryIO:
    descriptor = os.memfd_create("agentops-tls", os.MFD_CLOEXEC)
    handle = files.enter_context(os.fdopen(descriptor, "wb+"))
    handle.write(value.encode("ascii"))
    handle.flush()
    return handle


def main(application: str) -> None:
    import uvicorn

    cert = os.environ.pop("AGENTOPS_TLS_CERT_PEM", "")
    key = os.environ.pop("AGENTOPS_TLS_KEY_PEM", "")
    if not cert or not key:
        raise SystemExit("HTTPS certificate and key are required.")
    with ExitStack() as files:
        certificate = material(cert, files)
        private_key = material(key, files)
        uvicorn.run(
            application,
            factory=True,
            host="0.0.0.0",
            port=8443,
            ssl_certfile=f"/proc/self/fd/{certificate.fileno()}",
            ssl_keyfile=f"/proc/self/fd/{private_key.fileno()}",
            proxy_headers=False,
            access_log=False,
            timeout_graceful_shutdown=25,
        )


if __name__ == "__main__":
    main(sys.argv[1])
