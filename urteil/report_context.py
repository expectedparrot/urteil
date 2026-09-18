"""Bound report-agent payloads independently of dataset and audit-store size."""
from __future__ import annotations

import hashlib
import json

MAX_CONTEXT_BYTES = 65536


def bound_context(context: dict) -> dict:
    limit = 20
    text_limit = 1000
    while True:
        truncated = []

        def note(path, omitted):
            if len(truncated) < 20:
                truncated.append({"path": path[:200], "omitted": omitted})

        def bounded(value, path="", depth=0):
            if isinstance(value, str):
                if len(value) > text_limit:
                    note(path, len(value) - text_limit)
                    return value[:text_limit] + "…"
                return value
            if isinstance(value, (dict, list)):
                if depth >= 8:
                    note(path, len(value))
                    return {} if isinstance(value, dict) else []
                if len(value) > limit:
                    note(path, len(value) - limit)
                if isinstance(value, dict):
                    # Long free-text label values can also occur as dictionary keys.
                    output = {}
                    for k, v in list(value.items())[:limit]:
                        key = str(k)
                        if len(key) > text_limit:
                            note(path, len(key) - text_limit)
                            key = key[:text_limit] + "…[" + hashlib.sha256(key.encode()).hexdigest()[:12] + "]"
                        output[key] = bounded(v, f"{path}.{str(k)[:80]}", depth + 1)
                    return output
                return [bounded(v, f"{path}[{i}]", depth + 1) for i, v in enumerate(value[:limit])]
            return value

        result = bounded(context)
        result["bounds"] = {
            "max_bytes": MAX_CONTEXT_BYTES,
            "max_collection_items": limit,
            "max_string_characters": text_limit,
            "truncated": bool(truncated),
            "omissions": truncated,
            "detail": "Consult the source artifacts for complete labels, distributions, runs, and disagreements.",
        }
        if len(json.dumps(result, indent=2, sort_keys=True).encode()) + 1 <= MAX_CONTEXT_BYTES:
            return result
        limit = max(1, limit // 2)
        text_limit = max(16, text_limit // 2)
