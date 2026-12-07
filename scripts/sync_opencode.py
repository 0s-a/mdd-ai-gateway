#!/usr/bin/env python3
"""
Synchronizes ~/.config/opencode/opencode.json with live verified models,
virtual profiles, context/output limits, and language servers for MDD AI Gateway v3.0.
"""

import argparse
import json
from pathlib import Path
import urllib.request

GATEWAY_BASE_URL = "http://localhost:7171"
DEFAULT_OPENCODE_CONFIG = Path.home() / ".config" / "opencode" / "opencode.json"

VIRTUAL_PROFILE_META: dict[str, dict] = {
    "mdd-auto": {
        "name": "MDD Smart Router (Auto + Failover)",
        "limit": {"context": 1000000, "output": 16384},
    },
    "mdd-coder": {
        "name": "MDD Coder Profile (Build & Tool Calling)",
        "limit": {"context": 1000000, "output": 16384},
    },
    "mdd-architect": {
        "name": "MDD Architect Profile (Plan & Review)",
        "limit": {"context": 1000000, "output": 16384},
    },
    "mdd-compact": {
        "name": "MDD Compact Profile (Fast Summarization)",
        "limit": {"context": 1000000, "output": 8192},
    },
    "mdd-council": {
        "name": "MDD Council Profile (Multi-Model Synthesis)",
        "limit": {"context": 1000000, "output": 16384},
    },
}

# Models known to hang on OpenAI-compatible 503 overload or fail shared free pools constantly
UNSAFE_OR_QUARANTINED_MODELS: frozenset[str] = frozenset({
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "inclusionai/ling-3.2-flash:free",
    "gemini-1.5-flash",
})

PREFERRED_DIRECT_MODELS: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
    "recursive/flint-v1.1:free",
)


def _fetch_json(url: str, timeout: float = 10.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sync_config_dict(
    cfg: dict,
    *,
    gateway_models: list[dict],
    catalog_rows: list[dict] | None = None,
    base_url: str = GATEWAY_BASE_URL,
    enable_dart_lsp: bool = True,
) -> tuple[dict, dict]:
    """Pure transform updating provider.mdd-gateway.models and LSP cleanly."""
    v1_url = base_url.rstrip("/") + "/v1"
    cfg["model"] = cfg.get("model") or "mdd-gateway/mdd-auto"
    cfg["small_model"] = cfg.get("small_model") or "mdd-gateway/mdd-compact"

    provider_root = cfg.setdefault("provider", {})
    mdd_prov = provider_root.setdefault("mdd-gateway", {})
    mdd_prov["name"] = "MDD AI Gateway (localhost:7171)"
    mdd_prov["npm"] = mdd_prov.get("npm") or "@ai-sdk/openai-compatible"
    opts = mdd_prov.setdefault("options", {})
    opts["baseURL"] = v1_url
    headers = opts.setdefault("headers", {})
    headers.setdefault("x-mdd-agent", "opencode")

    if enable_dart_lsp:
        lsp = cfg.setdefault("lsp", {})
        lsp.setdefault(
            "dart",
            {"command": ["dart", "language-server", "--protocol=lsp"], "extensions": [".dart"]},
        )

    live_ids = {m["id"] for m in gateway_models if isinstance(m, dict) and m.get("id")}
    cat_by_id = {
        c["id"]: c
        for c in (catalog_rows or [])
        if isinstance(c, dict) and c.get("id")
    }

    old_models: dict = mdd_prov.get("models") or {}
    new_models: dict = {}
    removed: list[str] = []
    added: list[str] = []

    for old_id in old_models:
        if old_id in UNSAFE_OR_QUARANTINED_MODELS:
            removed.append(old_id)

    for pid, meta in VIRTUAL_PROFILE_META.items():
        if pid in live_ids or pid in old_models or pid == "mdd-auto":
            if pid not in old_models:
                added.append(pid)
            new_models[pid] = {
                "name": meta["name"],
                "limit": dict(meta["limit"]),
            }

    for mid in PREFERRED_DIRECT_MODELS:
        if mid in UNSAFE_OR_QUARANTINED_MODELS:
            continue
        if mid not in live_ids and mid not in cat_by_id:
            continue
        c_row = cat_by_id.get(mid) or {}
        if c_row.get("status") in ("deprecated", "restricted"):
            continue
        if c_row.get("endpoint_kind") and c_row["endpoint_kind"] != "chat":
            continue
        ctx_win = int(c_row.get("context_window") or (old_models.get(mid, {}).get("limit", {}).get("context")) or 131072)
        max_out = int(c_row.get("max_output_tokens") or (old_models.get(mid, {}).get("limit", {}).get("output")) or 8192)
        max_out = max(1024, min(16384, max_out))
        pname = c_row.get("provider") or ""
        display = c_row.get("display_name") or mid
        label = f"{display} ({pname})" if pname and pname not in display else display
        if mid not in old_models:
            added.append(mid)
        new_models[mid] = {
            "name": label,
            "limit": {"context": ctx_win, "output": max_out},
        }

    mdd_prov["models"] = new_models
    return cfg, {"total": len(new_models), "added": added, "removed": removed}


def sync(config_path: Path = DEFAULT_OPENCODE_CONFIG, base_url: str = GATEWAY_BASE_URL) -> int:
    models_payload = _fetch_json(f"{base_url.rstrip('/')}/v1/models")
    try:
        status_payload = _fetch_json(f"{base_url.rstrip('/')}/api/status")
        catalog_rows = (status_payload.get("telemetry") or {}).get("models_catalog") or []
    except Exception:
        catalog_rows = []

    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    updated_cfg, stats = sync_config_dict(
        cfg,
        gateway_models=models_payload.get("data", []),
        catalog_rows=catalog_rows,
        base_url=base_url,
    )
    config_path.write_text(json.dumps(updated_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Synced {config_path}: {stats['total']} models "
        f"(added={stats['added']}, removed={stats['removed']})"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync OpenCode config with MDD AI Gateway v3.0")
    parser.add_argument("--config", type=Path, default=DEFAULT_OPENCODE_CONFIG)
    parser.add_argument("--base-url", default=GATEWAY_BASE_URL)
    args = parser.parse_args()
    return sync(config_path=args.config, base_url=args.base_url)


if __name__ == "__main__":
    raise SystemExit(main())
