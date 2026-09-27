"""Constrained JSON decoding at untrusted interfaces."""

import json
from typing import Any
from urllib.parse import urlsplit


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def nonfinite(value: str) -> None:
    raise ValueError("Nonfinite JSON value.")


def strict_json(data: bytes | bytearray | str) -> object:
    return json.loads(data, object_pairs_hook=unique_pairs, parse_constant=nonfinite)


def is_endpoint(value: str) -> bool:
    url = urlsplit(value)
    return bool(
        url.hostname
        and not (url.username or url.password or url.query or url.fragment)
        and (
            url.scheme == "https"
            or (url.scheme == "http" and url.hostname == "127.0.0.1")
        )
    )
