"""Constrained JSON decoding at untrusted interfaces."""

import json
from typing import Any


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
