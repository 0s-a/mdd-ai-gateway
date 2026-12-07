"""
Single Source of Truth (SSOT) Model Registry.
Loads technical model specs and evidence-backed free-tier limit profiles
from app/core/data/ssot_catalog.json and syncs with SQLite `models_catalog`.
"""

import json
import logging
import time
from pathlib import Path

from app.core.database import get_connection

log = logging.getLogger("registry")

CATALOG_PATH = Path(__file__).resolve().parent / "data" / "ssot_catalog.json"

_CACHE: dict | None = None


def load_catalog(force_reload: bool = False) -> dict:
    global _CACHE
    if _CACHE is not None and not force_reload:
        return _CACHE
    if not CATALOG_PATH.exists():
        _CACHE = {"version": "0", "models": {}, "free_tier_profiles": {}}
        return _CACHE
    _CACHE = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return _CACHE


def reload_catalog() -> dict:
    return load_catalog(force_reload=True)


def _normalize_model_dict(model_id: str, entry: dict) -> dict:
    max_out = int(entry.get("max_output_tokens") or entry.get("max_output") or 0)
    caps = entry.get("capabilities") or {
        "tools": bool(entry.get("supports_tools")),
        "vision": bool(entry.get("supports_vision")),
        "reasoning": bool(entry.get("supports_reasoning")),
        "structured_outputs": bool(entry.get("supports_json")),
    }
    return {
        "model_id": model_id,
        **entry,
        "max_output_tokens": max_out,
        "max_output": max_out,
        "capabilities": caps,
        "family": entry.get("family") or "--",
        "modality": entry.get("modality") or "text -> text",
        "open_weights": bool(entry.get("open_weights", False)),
        "release_date": entry.get("release_date") or "N/A",
        "pricing_per_1m": entry.get("pricing_per_1m") or {
            "input": float(entry.get("input_price_per_1m") or 0.0),
            "output": float(entry.get("output_price_per_1m") or 0.0),
        },
        "supported_methods": list(entry.get("supported_methods") or []),
        "provider_constraints": entry.get("provider_constraints") or "",
    }


def get_model(model_id: str) -> dict | None:
    cat = load_catalog()
    entry = cat.get("models", {}).get(model_id)
    if entry:
        return _normalize_model_dict(model_id, entry)
    # Fallback to SQLite models_catalog if dynamically discovered
    try:
        conn = get_connection()
        row = conn.execute(
            """SELECT model_id, provider_type, display_name, owned_by, family, modality,
                      endpoint_kind, context_window, max_output_tokens, supports_tools,
                      supports_vision, supports_reasoning, supports_json, is_alias,
                      canonical_model_id, open_weights, release_date, status,
                      input_price_per_1m, output_price_per_1m, supported_methods,
                      provider_constraints, spec_source
               FROM models_catalog WHERE model_id = ?""",
            (model_id,),
        ).fetchone()
        conn.close()
        if row:
            try:
                methods = json.loads(row[20]) if row[20] else []
            except Exception:
                methods = []
            return _normalize_model_dict(
                row[0],
                {
                    "provider_type": row[1],
                    "display_name": row[2],
                    "owned_by": row[3],
                    "family": row[4],
                    "modality": row[5],
                    "endpoint_kind": row[6],
                    "context_window": row[7],
                    "max_output_tokens": row[8],
                    "supports_tools": bool(row[9]),
                    "supports_vision": bool(row[10]),
                    "supports_reasoning": bool(row[11]),
                    "supports_json": bool(row[12]),
                    "is_alias": bool(row[13]),
                    "canonical_model_id": row[14],
                    "open_weights": bool(row[15]),
                    "release_date": row[16],
                    "status": row[17],
                    "pricing_per_1m": {"input": float(row[18] or 0.0), "output": float(row[19] or 0.0)},
                    "supported_methods": methods,
                    "provider_constraints": row[21] or "",
                    "spec_source": row[22],
                },
            )
    except Exception:
        pass
    return None


def list_models(
    provider_type: int | None = None,
    endpoint_kind: str | None = None,
    status: str | None = None,
) -> list[dict]:
    models = load_catalog().get("models", {})
    out = []
    for mid, spec in models.items():
        if provider_type is not None and spec.get("provider_type") != provider_type:
            continue
        if endpoint_kind is not None and spec.get("endpoint_kind") != endpoint_kind:
            continue
        if status is not None and spec.get("status") != status:
            continue
        out.append({"model_id": mid, **spec})
    return sorted(out, key=lambda x: (x.get("provider_type", 999), x["model_id"]))


def get_free_tier_profile(provider_type: int, model_id: str) -> dict | None:
    profiles = load_catalog().get("free_tier_profiles", {})
    key = f"{int(provider_type)}:{model_id}"
    return profiles.get(key)


def list_free_tier_profiles(provider_type: int | None = None) -> dict[str, dict]:
    profiles = load_catalog().get("free_tier_profiles", {})
    if provider_type is None:
        return dict(profiles)
    prefix = f"{int(provider_type)}:"
    return {k: v for k, v in profiles.items() if k.startswith(prefix)}


def upsert_model_to_db(conn, model_id: str, spec: dict, now_ts: int | None = None) -> None:
    ts = now_ts or int(time.time())
    pricing = spec.get("pricing_per_1m") or {}
    in_price = float(pricing.get("input", spec.get("input_price_per_1m", 0.0)) or 0.0)
    out_price = float(pricing.get("output", spec.get("output_price_per_1m", 0.0)) or 0.0)
    methods_raw = spec.get("supported_methods") or []
    methods_json = (
        json.dumps(methods_raw, ensure_ascii=False)
        if isinstance(methods_raw, (list, tuple))
        else str(methods_raw)
    )
    conn.execute(
        """INSERT INTO models_catalog (
               model_id, provider_type, display_name, owned_by, family, modality,
               endpoint_kind, context_window, max_output_tokens, supports_tools,
               supports_vision, supports_reasoning, supports_json, is_alias,
               canonical_model_id, open_weights, release_date, status,
               input_price_per_1m, output_price_per_1m, supported_methods,
               provider_constraints, spec_source, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(model_id) DO UPDATE SET
               provider_type = excluded.provider_type,
               display_name = excluded.display_name,
               owned_by = excluded.owned_by,
               family = excluded.family,
               modality = excluded.modality,
               endpoint_kind = excluded.endpoint_kind,
               context_window = excluded.context_window,
               max_output_tokens = excluded.max_output_tokens,
               supports_tools = excluded.supports_tools,
               supports_vision = excluded.supports_vision,
               supports_reasoning = excluded.supports_reasoning,
               supports_json = excluded.supports_json,
               is_alias = excluded.is_alias,
               canonical_model_id = excluded.canonical_model_id,
               open_weights = excluded.open_weights,
               release_date = excluded.release_date,
               status = excluded.status,
               input_price_per_1m = excluded.input_price_per_1m,
               output_price_per_1m = excluded.output_price_per_1m,
               supported_methods = excluded.supported_methods,
               provider_constraints = excluded.provider_constraints,
               spec_source = excluded.spec_source,
               updated_at = excluded.updated_at""",
        (
            model_id,
            int(spec.get("provider_type", 0)),
            spec.get("display_name") or model_id,
            spec.get("owned_by") or "--",
            spec.get("family") or "--",
            spec.get("modality") or "text -> text",
            spec.get("endpoint_kind") or "chat",
            int(spec.get("context_window") or 0),
            int(spec.get("max_output_tokens") or 0),
            1 if spec.get("supports_tools") else 0,
            1 if spec.get("supports_vision") else 0,
            1 if spec.get("supports_reasoning") else 0,
            1 if spec.get("supports_json") else 0,
            1 if spec.get("is_alias") else 0,
            spec.get("canonical_model_id"),
            1 if spec.get("open_weights") else 0,
            spec.get("release_date") or "N/A",
            spec.get("status") or "active",
            in_price,
            out_price,
            methods_json,
            spec.get("provider_constraints") or "",
            spec.get("spec_source") or "ssot_catalog",
            ts,
        ),
    )


def seed_models_catalog_db() -> int:
    """Seeds/refreshes SQLite `models_catalog` from ssot_catalog.json."""
    cat = load_catalog()
    models = cat.get("models", {})
    conn = get_connection()
    now_ts = int(time.time())
    for mid, spec in models.items():
        upsert_model_to_db(conn, mid, spec, now_ts=now_ts)
    conn.commit()
    conn.close()
    return len(models)
