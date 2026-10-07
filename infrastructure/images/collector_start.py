"""Start the pinned collector with a memory-backed TLS certificate and key."""

import os

from container_http import material


def main() -> None:
    from contextlib import ExitStack

    with ExitStack() as files:
        for kind in ("CERT", "KEY"):
            pem = os.environ.pop(f"AGENTOPS_TLS_{kind}_PEM")
            key = material(pem, files)
            descriptor = key.fileno()
            os.set_inheritable(descriptor, True)
            os.environ[f"AGENTOPS_TLS_{kind}_PATH"] = f"/proc/self/fd/{descriptor}"
        os.execv(
            "/otelcol-contrib",
            ["/otelcol-contrib", "--config=/etc/agentops/collector.yaml"],
        )


if __name__ == "__main__":
    main()
