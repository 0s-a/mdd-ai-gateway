#!/usr/bin/env python3
"""
Syncs ~/.config/opencode/opencode.json `provider.mdd-gateway.models`
with live models exposed by MDD AI Gateway (http://localhost:7171/v1/models).
"""

import json
import urllib.request
from pathlib import Path

GATEWAY_MODELS_URL = "http://localhost:7171/v1/models"
OPENCODE_CONFIG = Path.home() / ".config" / "opencode" / "opencode.json"

_DEFAULT_LIMITS = {
    "mdd-auto": {"context": 1000000, "output": 16384},
    "mdd-coder": {"context": 1000000, "output": 16384},
    "mdd-architect": {"context": 1000000, "output": 16384},
    "mdd-compact": {"context": 1000000, "output": 8192},
    "mdd-council": {"context": 1000000, "output": 16384},
}


def sync() -> int:
    with urllib.request.urlopen(GATEWAY_MODELS_URL, timeout=10) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    gateway_ids = {m["id"] for m in payload.get("data", []) if isinstance(m, dict) and m.get("id")}
    cfg = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8"))
    provider = cfg.setdefault("provider", {}).setdefault("mdd-gateway", {})
    models = provider.setdefault("models", {})

    added = 0
    for mid in sorted(_DEFAULT_LIMITS):
        if mid in gateway_ids and mid not in models:
            models[mid] = {
                "name": f"MDD {mid}",
                "limit": _DEFAULT_LIMITS[mid],
            }
            added += 1

    OPENCODE_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Synced opencode.json: {len(models)} configured models ({added} added, {len(gateway_ids)} live in gateway)")
    return 0


if __name__ == "__main__":
    raise SystemExit(sync())
