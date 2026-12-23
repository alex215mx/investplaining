"""Minimal encoder/decoder for the compact tree format TanStack Start's
server functions use on the wire (looks like a subset of the `seroval`
library). Only handles the JSON-safe subset actually observed from
assemblyprivate.com: strings, numbers, booleans, plain arrays and plain
objects. No Dates, Maps, Sets or circular references -- extend decode()/
encode() if a new node shape (`t` value) shows up.

Node shapes seen:
  {"t": 0, "s": <number>}
  {"t": 1, "s": <string>}
  {"t": 2, "s": 1|2}              -- boolean: 1=false, 2=true
  {"t": 9, "i": N, "a": [...]}    -- array
  {"t": 10, "i": N, "p": {"k": [...], "v": [...]}}  -- object
  {"t": 11, "i": N, "p": {"k": [], "v": []}}        -- empty object/map
"""

import itertools

SEROVAL_FEATURE_FLAG = 127  # observed constant; meaning unknown, mirrored as-is


def decode(node):
    t = node.get("t")
    if t in (0, 1):
        return node["s"]
    if t == 2:
        return node["s"] == 2
    if t == 9:
        return [decode(x) for x in node.get("a", [])]
    if t in (10, 11):
        p = node.get("p", {"k": [], "v": []})
        return {k: decode(v) for k, v in zip(p.get("k", []), p.get("v", []))}
    raise ValueError(f"Unknown seroval node type: {t!r} in {node!r}")


def _encode(value, counter):
    if isinstance(value, bool):
        return {"t": 2, "s": 2 if value else 1}
    if isinstance(value, (int, float)):
        return {"t": 0, "s": value}
    if isinstance(value, str):
        return {"t": 1, "s": value}
    if isinstance(value, (list, tuple)):
        i = next(counter)
        return {"t": 9, "i": i, "a": [_encode(x, counter) for x in value], "o": 0}
    if isinstance(value, dict):
        i = next(counter)
        keys = list(value.keys())
        return {
            "t": 10,
            "i": i,
            "p": {"k": keys, "v": [_encode(value[k], counter) for k in keys]},
            "o": 0,
        }
    raise TypeError(f"Can't encode value of type {type(value)}: {value!r}")


def encode_payload(value) -> dict:
    """Wrap a plain Python value as the {"t":..., "f":..., "m":[]} envelope
    TanStack Start expects in the `payload` query param / POST body."""
    counter = itertools.count()
    return {"t": _encode(value, counter), "f": SEROVAL_FEATURE_FLAG, "m": []}
