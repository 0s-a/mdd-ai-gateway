"""
Channel & Model Discovery Engine (Foundation Layer).
Performs zero-cost metadata/auth discovery against providers, updates `models_catalog`,
`channel_model_limits` (preserving `manual` overrides), and stores `discovery_snapshots`.
"""

import asyncio
from datetime import datetime, timezone
import json
import logging
import time

import httpx

from app.core import providers, registry
from app.core.database import get_connection, init_db

log = logging.getLogger("discovery")


def _save_snapshot(
    conn,
    channel_id: int,
    probe_kind: str,
    status_code: int,
    summary: dict,
    now_ts: int | None = None,
) -> None:
    ts = now_ts or int(time.time())
    conn.execute(
        """INSERT INTO discovery_snapshots (channel_id, probe_kind, status_code, summary_json, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (channel_id, probe_kind, int(status_code), json.dumps(summary, ensure_ascii=False), ts),
    )
    conn.execute(
        """DELETE FROM discovery_snapshots
           WHERE channel_id = ? AND probe_kind = ? AND id NOT IN (
               SELECT id FROM discovery_snapshots
               WHERE channel_id = ? AND probe_kind = ?
               ORDER BY id DESC LIMIT 3
           )""",
        (channel_id, probe_kind, channel_id, probe_kind),
    )


def _upsert_quota_runtime_state(
    conn,
    channel_id: int,
    model_id: str,
    *,
    state: str = "OK",
    blocked_until: int | None = None,
    remaining_rpm: int | None = None,
    remaining_rpd: int | None = None,
    remaining_tpm: int | None = None,
    remaining_tpd: int | None = None,
    provider_reset_at: str | None = None,
    last_reason: str = "",
    last_header_ts: int | None = None,
    now_ts: int | None = None,
) -> None:
    ts = now_ts or int(time.time())
    conn.execute(
        """INSERT INTO quota_runtime_state (
               channel_id, model_id, state, blocked_until,
               remaining_rpm, remaining_rpd, remaining_tpm, remaining_tpd,
               consecutive_failures, last_header_ts, provider_reset_at,
               last_error_class, last_reason, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, NULL, ?, ?)
           ON CONFLICT(channel_id, model_id) DO UPDATE SET
               state = excluded.state,
               blocked_until = excluded.blocked_until,
               remaining_rpm = COALESCE(excluded.remaining_rpm, quota_runtime_state.remaining_rpm),
               remaining_rpd = COALESCE(excluded.remaining_rpd, quota_runtime_state.remaining_rpd),
               remaining_tpm = COALESCE(excluded.remaining_tpm, quota_runtime_state.remaining_tpm),
               remaining_tpd = COALESCE(excluded.remaining_tpd, quota_runtime_state.remaining_tpd),
               last_header_ts = COALESCE(excluded.last_header_ts, quota_runtime_state.last_header_ts),
               provider_reset_at = COALESCE(excluded.provider_reset_at, quota_runtime_state.provider_reset_at),
               last_reason = excluded.last_reason,
               updated_at = excluded.updated_at""",
        (
            channel_id,
            model_id,
            state,
            blocked_until,
            remaining_rpm,
            remaining_rpd,
            remaining_tpm,
            remaining_tpd,
            last_header_ts,
            provider_reset_at,
            last_reason,
            ts,
        ),
    )


def _upsert_channel_limit(
    conn,
    channel_id: int,
    model_id: str,
    *,
    entitlement: str,
    rpm_limit: int | None = None,
    rpd_limit: int | None = None,
    tpm_limit: int | None = None,
    itpm_limit: int | None = None,
    otpm_limit: int | None = None,
    tpd_limit: int | None = None,
    max_output_cap: int | None = None,
    limit_source: str = "default_tier",
    evidence_note: str = "",
    now_ts: int | None = None,
) -> None:
    ts = now_ts or int(time.time())
    conn.execute(
        """INSERT INTO channel_model_limits (
               channel_id, model_id, entitlement,
               rpm_limit, rpd_limit, tpm_limit, itpm_limit, otpm_limit, tpd_limit,
               max_output_cap, limit_source, evidence_note, verified_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(channel_id, model_id) DO UPDATE SET
               entitlement = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.entitlement ELSE excluded.entitlement END,
               rpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpm_limit ELSE COALESCE(excluded.rpm_limit, channel_model_limits.rpm_limit) END,
               rpd_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.rpd_limit ELSE COALESCE(excluded.rpd_limit, channel_model_limits.rpd_limit) END,
               tpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpm_limit ELSE COALESCE(excluded.tpm_limit, channel_model_limits.tpm_limit) END,
               itpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.itpm_limit ELSE COALESCE(excluded.itpm_limit, channel_model_limits.itpm_limit) END,
               otpm_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.otpm_limit ELSE COALESCE(excluded.otpm_limit, channel_model_limits.otpm_limit) END,
               tpd_limit = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.tpd_limit ELSE COALESCE(excluded.tpd_limit, channel_model_limits.tpd_limit) END,
               max_output_cap = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.max_output_cap ELSE COALESCE(excluded.max_output_cap, channel_model_limits.max_output_cap) END,
               limit_source = CASE WHEN channel_model_limits.limit_source = 'manual' THEN 'manual' ELSE excluded.limit_source END,
               evidence_note = CASE WHEN channel_model_limits.limit_source = 'manual' THEN channel_model_limits.evidence_note ELSE excluded.evidence_note END,
               verified_at = excluded.verified_at""",
        (
            channel_id,
            model_id,
            entitlement,
            rpm_limit,
            rpd_limit,
            tpm_limit,
            itpm_limit,
            otpm_limit,
            tpd_limit,
            max_output_cap,
            limit_source,
            evidence_note,
            ts,
        ),
    )


def seed_foundation_from_ssot() -> dict:
    """Seeds `models_catalog` and `channel_model_limits` for all channels from ssot_catalog.json."""
    init_db()
    models_count = registry.seed_models_catalog_db()
    ssot = registry.load_catalog()
    models_meta = ssot.get("models", {})
    profiles = ssot.get("free_tier_profiles", {})

    conn = get_connection()
    now_ts = int(time.time())
    ch_rows = conn.execute("SELECT id, type FROM channels ORDER BY id ASC").fetchall()
    seeded_rows = 0

    for cid, ctype in ch_rows:
        prov = providers.get_provider(ctype)
        if prov and prov.quota_scope == "per_channel":
            pool_prof = profiles.get(f"{ctype}:*")
            if pool_prof:
                _upsert_channel_limit(
                    conn,
                    cid,
                    "*",
                    entitlement=pool_prof.get("entitlement", "verified"),
                    rpm_limit=pool_prof.get("rpm_limit"),
                    rpd_limit=pool_prof.get("rpd_limit"),
                    tpm_limit=pool_prof.get("tpm_limit"),
                    itpm_limit=pool_prof.get("itpm_limit"),
                    otpm_limit=pool_prof.get("otpm_limit"),
                    tpd_limit=pool_prof.get("tpd_limit"),
                    max_output_cap=pool_prof.get("max_output_cap"),
                    limit_source=pool_prof.get("limit_source", "default_tier"),
                    evidence_note=pool_prof.get("evidence_note", ""),
                    now_ts=now_ts,
                )
                seeded_rows += 1

        for mid, mspec in models_meta.items():
            if mspec.get("provider_type") != ctype:
                continue
            prof = profiles.get(f"{ctype}:{mid}")
            if prof:
                _upsert_channel_limit(
                    conn,
                    cid,
                    mid,
                    entitlement=prof.get("entitlement", "unverified"),
                    rpm_limit=prof.get("rpm_limit"),
                    rpd_limit=prof.get("rpd_limit"),
                    tpm_limit=prof.get("tpm_limit"),
                    itpm_limit=prof.get("itpm_limit"),
                    otpm_limit=prof.get("otpm_limit"),
                    tpd_limit=prof.get("tpd_limit"),
                    max_output_cap=prof.get("max_output_cap"),
                    limit_source=prof.get("limit_source", "default_tier"),
                    evidence_note=prof.get("evidence_note", ""),
                    now_ts=now_ts,
                )
            else:
                _upsert_channel_limit(
                    conn,
                    cid,
                    mid,
                    entitlement="disabled" if mspec.get("is_alias") else "unverified",
                    limit_source="ssot_catalog",
                    evidence_note="From SSOT catalog; awaiting probe",
                    now_ts=now_ts,
                )
            seeded_rows += 1

    conn.commit()
    conn.close()
    return {"models_catalog": models_count, "channel_model_limits_seeded": seeded_rows}


async def _discover_openrouter_channel(
    client: httpx.AsyncClient,
    ch: dict,
    or_models_map: dict[str, dict],
) -> dict:
    cid = ch["id"]
    key = ch["key"]
    prov = providers.get_provider(20)
    now_ts = int(time.time())
    try:
        resp = await client.get(
            prov.auth_key_endpoint,
            headers={"Authorization": f"Bearer {key}"},
            timeout=15.0,
        )
    except Exception as exc:
        return {"channel_id": cid, "status": 502, "error": f"{type(exc).__name__}: {exc}"}

    if resp.status_code != 200:
        conn = get_connection()
        _save_snapshot(conn, cid, "auth_key", resp.status_code, {"error": resp.text[:300]}, now_ts=now_ts)
        conn.commit()
        conn.close()
        return {"channel_id": cid, "status": resp.status_code, "error": resp.text[:200]}

    payload = resp.json()
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    free_daily = data.get("free_model_daily_requests") or {}
    rpd_lim = free_daily.get("limit")
    rpd_rem = free_daily.get("remaining")
    rpd_used = free_daily.get("used")
    is_free = bool(data.get("is_free_tier", True))
    tier = "free" if is_free else "paid"
    expires_at = data.get("expires_at")
    ws_id = data.get("workspace_id") or data.get("creator_user_id") or ch.get("account_group", "")

    safe_summary = {
        "tier": tier,
        "workspace_id": data.get("workspace_id"),
        "creator_user_id": data.get("creator_user_id"),
        "expires_at": expires_at,
        "free_model_daily_requests": free_daily,
        "limit_usd": data.get("limit"),
        "limit_remaining_usd": data.get("limit_remaining"),
    }

    conn = get_connection()
    conn.execute(
        """UPDATE channels
           SET tier = ?, account_group = ?, expires_at = ?, last_verified_at = ?
           WHERE id = ?""",
        (tier, str(ws_id), expires_at, now_ts, cid),
    )
    if rpd_lim is not None:
        _upsert_channel_limit(
            conn,
            cid,
            "*",
            entitlement="verified",
            rpm_limit=20,
            rpd_limit=int(rpd_lim),
            limit_source="auth_key",
            evidence_note=f"OpenRouter /auth/key live: limit={rpd_lim}, used={rpd_used}, remaining={rpd_rem}",
            now_ts=now_ts,
        )
    if rpd_rem is not None:
        rem_int = max(0, int(rpd_rem))
        _, next_reset_ts, _ = providers.get_provider_reset_window(20)
        reset_iso = datetime.fromtimestamp(next_reset_ts, tz=timezone.utc).isoformat()
        _upsert_quota_runtime_state(
            conn,
            cid,
            "*",
            state="EXHAUSTED_DAILY" if rem_int <= 0 else "OK",
            blocked_until=int(next_reset_ts) if rem_int <= 0 else None,
            remaining_rpm=20 if rem_int > 0 else 0,
            remaining_rpd=rem_int,
            provider_reset_at=reset_iso,
            last_reason=f"OpenRouter /auth/key live: remaining={rem_int}/{rpd_lim}, used={rpd_used}",
            last_header_ts=now_ts,
            now_ts=now_ts,
        )
    for mid, mobj in or_models_map.items():
        if mid in {m.get("model_id") for m in registry.list_models(provider_type=20)}:
            tp = mobj.get("top_provider") or {}
            arch = mobj.get("architecture") or {}
            params = set(mobj.get("supported_parameters") or [])
            existing = registry.get_model(mid) or {}
            spec = {
                **existing,
                "provider_type": 20,
                "display_name": existing.get("display_name") or mobj.get("name") or mid,
                "owned_by": existing.get("owned_by") or mid.split("/")[0],
                "endpoint_kind": existing.get("endpoint_kind") or "chat",
                "context_window": mobj.get("context_length") or existing.get("context_window") or 0,
                "max_output_tokens": tp.get("max_completion_tokens") or existing.get("max_output_tokens") or 0,
                "supports_tools": "tools" in params,
                "supports_vision": "image" in (arch.get("input_modalities") or []),
                "supports_reasoning": ("reasoning" in params) or ("include_reasoning" in params),
                "supports_json": ("structured_outputs" in params) or ("response_format" in params),
                "is_alias": existing.get("is_alias", False),
                "canonical_model_id": existing.get("canonical_model_id"),
                "status": existing.get("status", "active"),
                "spec_source": "openrouter_v1_models",
            }
            registry.upsert_model_to_db(conn, mid, spec, now_ts=now_ts)

    _save_snapshot(conn, cid, "auth_key", 200, safe_summary, now_ts=now_ts)
    conn.commit()
    conn.close()
    return {"channel_id": cid, "status": 200, "free_daily": free_daily, "expires_at": expires_at}


async def _discover_groq_channel(client: httpx.AsyncClient, ch: dict) -> dict:
    cid = ch["id"]
    key = ch["key"]
    prov = providers.get_provider(1)
    now_ts = int(time.time())
    try:
        resp = await client.get(
            prov.models_endpoint,
            headers={"Authorization": f"Bearer {key}"},
            timeout=15.0,
        )
    except Exception as exc:
        return {"channel_id": cid, "status": 502, "error": f"{type(exc).__name__}: {exc}"}

    if resp.status_code != 200:
        conn = get_connection()
        _save_snapshot(conn, cid, "models_list", resp.status_code, {"error": resp.text[:300]}, now_ts=now_ts)
        conn.commit()
        conn.close()
        return {"channel_id": cid, "status": resp.status_code, "error": resp.text[:200]}

    items = resp.json().get("data", [])
    live_ids = []
    conn = get_connection()
    for obj in items:
        mid = obj.get("id")
        if not mid:
            continue
        live_ids.append(mid)
        existing = registry.get_model(mid) or {}
        if existing:
            spec = {
                **existing,
                "provider_type": 1,
                "owned_by": obj.get("owned_by") or existing.get("owned_by", "Groq"),
                "context_window": obj.get("context_window") or existing.get("context_window", 0),
                "max_output_tokens": obj.get("max_completion_tokens") or existing.get("max_output_tokens", 0),
                "spec_source": "groq_v1_models",
            }
            registry.upsert_model_to_db(conn, mid, spec, now_ts=now_ts)

    conn.execute("UPDATE channels SET last_verified_at = ? WHERE id = ?", (now_ts, cid))
    _save_snapshot(
        conn,
        cid,
        "models_list",
        200,
        {"total_live_models": len(live_ids), "live_models": sorted(live_ids)},
        now_ts=now_ts,
    )
    conn.commit()
    conn.close()
    return {"channel_id": cid, "status": 200, "live_models": len(live_ids)}


async def _discover_gemini_channel(client: httpx.AsyncClient, ch: dict) -> dict:
    cid = ch["id"]
    key = ch["key"]
    prov = providers.get_provider(24)
    now_ts = int(time.time())
    try:
        resp = await client.get(
            prov.models_endpoint,
            headers={"x-goog-api-key": key},
            timeout=15.0,
        )
    except Exception as exc:
        return {"channel_id": cid, "status": 502, "error": f"{type(exc).__name__}: {exc}"}

    if resp.status_code != 200:
        conn = get_connection()
        _save_snapshot(conn, cid, "models_list", resp.status_code, {"error": resp.text[:300]}, now_ts=now_ts)
        conn.commit()
        conn.close()
        return {"channel_id": cid, "status": resp.status_code, "error": resp.text[:200]}

    items = resp.json().get("models", [])
    known_ids = {m["model_id"] for m in registry.list_models(provider_type=24)}
    live_ids = []
    matched_known = []
    conn = get_connection()

    for obj in items:
        mid = str(obj.get("name", "")).removeprefix("models/")
        if not mid:
            continue
        live_ids.append(mid)
        if mid in known_ids:
            matched_known.append(mid)
            existing = registry.get_model(mid) or {}
            spec = {
                **existing,
                "provider_type": 24,
                "display_name": obj.get("displayName") or existing.get("display_name") or mid,
                "context_window": obj.get("inputTokenLimit") or existing.get("context_window") or 0,
                "max_output_tokens": obj.get("outputTokenLimit") or existing.get("max_output_tokens") or 0,
                "supports_reasoning": bool(obj.get("thinking", existing.get("supports_reasoning", False))),
                "spec_source": "gemini_v1beta_models",
            }
            registry.upsert_model_to_db(conn, mid, spec, now_ts=now_ts)

    conn.execute("UPDATE channels SET last_verified_at = ? WHERE id = ?", (now_ts, cid))
    _save_snapshot(
        conn,
        cid,
        "models_list",
        200,
        {"total_live_models": len(live_ids), "known_catalog_matched": sorted(matched_known)},
        now_ts=now_ts,
    )
    conn.commit()
    conn.close()
    return {"channel_id": cid, "status": 200, "live_models": len(live_ids), "matched_known": len(matched_known)}


async def sync_openrouter_auth_keys(client: httpx.AsyncClient | None = None) -> list[dict]:
    """Zero-cost refresh of OpenRouter `/auth/key` balances into `quota_runtime_state`."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, name, type, key, account_group FROM channels WHERE status = 1 AND type = 20 ORDER BY id"
    ).fetchall()
    conn.close()
    if not rows:
        return []
    channels = [
        {"id": r[0], "name": r[1], "type": r[2], "key": r[3], "account_group": r[4]}
        for r in rows
    ]
    owns = client is None
    http = client or httpx.AsyncClient(timeout=15.0)
    try:
        res = await asyncio.gather(*[_discover_openrouter_channel(http, ch, {}) for ch in channels])
    finally:
        if owns:
            await http.aclose()
    return list(res)


async def sync_all_channels(client: httpx.AsyncClient | None = None) -> dict:
    """
    Runs zero-cost live metadata/auth discovery across all active channels
    and ensures `models_catalog` and `channel_model_limits` are synced with SSOT.
    """
    seed_stats = seed_foundation_from_ssot()
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, name, type, key, account_group FROM channels WHERE status = 1 ORDER BY type, id"
    ).fetchall()
    conn.close()

    channels = [
        {"id": r[0], "name": r[1], "type": r[2], "key": r[3], "account_group": r[4]}
        for r in rows
    ]

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=20.0)
    try:
        or_models_map: dict[str, dict] = {}
        if any(c["type"] == 20 for c in channels):
            try:
                r_or = await http.get(providers.get_provider(20).models_endpoint, timeout=15.0)
                if r_or.status_code == 200:
                    or_models_map = {
                        m["id"]: m for m in r_or.json().get("data", []) if isinstance(m, dict) and m.get("id")
                    }
            except Exception as exc:
                log.warning("OpenRouter /models fetch failed: %s", exc)

        tasks = []
        for ch in channels:
            if ch["type"] == 20:
                tasks.append(_discover_openrouter_channel(http, ch, or_models_map))
            elif ch["type"] == 1:
                tasks.append(_discover_groq_channel(http, ch))
            elif ch["type"] == 24:
                tasks.append(_discover_gemini_channel(http, ch))

        results = await asyncio.gather(*tasks) if tasks else []
    finally:
        if owns_client:
            await http.aclose()

    return {
        "seed": seed_stats,
        "channels_probed": len(results),
        "results": results,
    }


async def verify_model_eligibility(client: httpx.AsyncClient, channel_id: int, model_id: str) -> dict:
    """
    Explicit on-demand 1-token eligibility probe for a single (channel_id, model_id).
    Never runs automatically in background; parses live headers & errors into `channel_model_limits`.
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT id, name, type, key, base_url FROM channels WHERE id = ?",
        (channel_id,),
    ).fetchone()
    conn.close()
    if not row:
        return {"ok": False, "error": "Channel not found"}

    ch = {"id": row[0], "name": row[1], "type": row[2], "key": row[3], "base_url": row[4]}
    url = providers.get_upstream_url(ch)
    headers = providers.build_upstream_headers(ch)
    now_ts = int(time.time())

    try:
        resp = await client.post(
            url,
            headers=headers,
            json={"model": model_id, "messages": [{"role": "user", "content": "1"}], "max_tokens": 1},
            timeout=30.0,
        )
    except Exception as exc:
        return {"ok": False, "status_code": 502, "error": f"{type(exc).__name__}: {exc}"}

    rl_parsed = providers.parse_rate_limit_headers(ch["type"], resp.headers)
    conn = get_connection()
    if resp.status_code == 200:
        _upsert_channel_limit(
            conn,
            channel_id,
            model_id,
            entitlement="verified",
            rpm_limit=rl_parsed.get("rpm_limit"),
            rpd_limit=rl_parsed.get("rpd_limit"),
            tpm_limit=rl_parsed.get("tpm_limit"),
            limit_source="live_header" if rl_parsed else "live_probe",
            evidence_note=f"Verified 200 via explicit probe; headers={rl_parsed}",
            now_ts=now_ts,
        )
        _save_snapshot(conn, channel_id, "eligibility_probe", 200, {"model": model_id, "headers": rl_parsed}, now_ts=now_ts)
        conn.commit()
        conn.close()
        return {"ok": True, "status_code": 200, "entitlement": "verified", "headers": rl_parsed}

    classified = providers.classify_upstream_error(ch["type"], resp.status_code, resp.content)
    err_cls = classified["error_class"]
    entitlement = "unverified"
    if err_cls == "QUOTA_ZERO":
        entitlement = "quota_zero"
    elif err_cls == "DEPRECATED_MODEL":
        entitlement = "deprecated"
    elif err_cls == "REQUIRES_TOOLS":
        entitlement = "requires_tools"

    kwargs: dict = {
        "entitlement": entitlement,
        "limit_source": "error_learned",
        "evidence_note": f"Probe {resp.status_code} ({err_cls}): {classified['summary'][:180]}",
        "now_ts": now_ts,
    }
    if classified.get("limit_value") is not None:
        m = classified.get("metric")
        val = int(classified["limit_value"])
        if m in ("rpd", "rpm", "tpm", "itpm", "otpm"):
            kwargs[f"{m}_limit"] = val

    _upsert_channel_limit(conn, channel_id, model_id, **kwargs)
    _save_snapshot(
        conn,
        channel_id,
        "eligibility_probe",
        resp.status_code,
        {"model": model_id, "classified": classified},
        now_ts=now_ts,
    )
    conn.commit()
    conn.close()
    return {"ok": False, "status_code": resp.status_code, "entitlement": entitlement, "classified": classified}


def sync_channel_models_override(channel_id: int, provider_type: int, models_csv: str) -> int:
    """Seeds/enables comma-separated models for a channel in `channel_model_limits`."""
    model_ids = [m.strip() for m in (models_csv or "").split(",") if m.strip()]
    if not model_ids:
        return 0
    now_ts = int(time.time())
    conn = get_connection()
    for mid in dict.fromkeys(model_ids):
        prof = registry.get_free_tier_profile(provider_type, mid)
        _upsert_channel_limit(
            conn,
            channel_id,
            mid,
            entitlement=(prof or {}).get("entitlement", "verified"),
            rpm_limit=(prof or {}).get("rpm_limit"),
            rpd_limit=(prof or {}).get("rpd_limit"),
            tpm_limit=(prof or {}).get("tpm_limit"),
            itpm_limit=(prof or {}).get("itpm_limit"),
            otpm_limit=(prof or {}).get("otpm_limit"),
            tpd_limit=(prof or {}).get("tpd_limit"),
            max_output_cap=(prof or {}).get("max_output_cap"),
            limit_source=(prof or {}).get("limit_source", "channel_models_override"),
            evidence_note=(prof or {}).get("evidence_note", "Configured via channel models field"),
            now_ts=now_ts,
        )
    conn.commit()
    conn.close()
    return len(model_ids)


def get_foundation_inventory() -> dict:
    """Returns a complete, safe (no raw keys) inventory of providers, channels, models, limits, and snapshots."""
    init_db()
    conn = get_connection()
    cur = conn.cursor()

    ch_rows = cur.execute(
        """SELECT id, name, type, key_fingerprint, base_url, tier, account_group, owner_label,
                  quota_scope, reset_timezone, status, priority, expires_at, last_verified_at, created_at
           FROM channels ORDER BY type ASC, id ASC"""
    ).fetchall()

    mod_rows = cur.execute(
        """SELECT model_id, provider_type, display_name, owned_by, family, modality, endpoint_kind,
                  context_window, max_output_tokens, supports_tools, supports_vision,
                  supports_reasoning, supports_json, is_alias, canonical_model_id,
                  open_weights, release_date, status, input_price_per_1m, output_price_per_1m,
                  supported_methods, provider_constraints, spec_source, updated_at
           FROM models_catalog ORDER BY provider_type ASC, endpoint_kind ASC, model_id ASC"""
    ).fetchall()

    lim_rows = cur.execute(
        """SELECT channel_id, model_id, entitlement, rpm_limit, rpd_limit, tpm_limit,
                  itpm_limit, otpm_limit, tpd_limit, max_output_cap, limit_source,
                  evidence_note, verified_at
           FROM channel_model_limits ORDER BY channel_id ASC, model_id ASC"""
    ).fetchall()

    snap_rows = cur.execute(
        """SELECT channel_id, probe_kind, status_code, summary_json, created_at
           FROM discovery_snapshots ORDER BY id DESC LIMIT 30"""
    ).fetchall()

    rt_rows = cur.execute(
        """SELECT channel_id, model_id, state, blocked_until, remaining_rpm, remaining_rpd,
                  remaining_tpm, remaining_tpd, consecutive_failures, last_header_ts,
                  provider_reset_at, last_error_class, last_reason, updated_at
           FROM quota_runtime_state ORDER BY channel_id ASC, model_id ASC"""
    ).fetchall()
    conn.close()

    providers_list = [
        {
            "type_id": p.type_id,
            "slug": p.slug,
            "display_name": p.display_name,
            "default_base_url": p.default_base_url,
            "quota_scope": p.quota_scope,
            "reset_timezone": p.reset_timezone,
            "supports_auth_key_probe": p.supports_auth_key_probe,
        }
        for p in providers.PROVIDERS.values()
    ]

    channels_list = [
        {
            "id": r[0],
            "name": r[1],
            "type": r[2],
            "provider_name": providers.get_provider_name(r[2]),
            "key_fingerprint": r[3],
            "base_url": r[4],
            "tier": r[5],
            "account_group": r[6],
            "owner_label": r[7],
            "quota_scope": r[8],
            "reset_timezone": r[9],
            "status": "Active" if r[10] == 1 else "Disabled",
            "priority": r[11],
            "expires_at": r[12],
            "last_verified_at": r[13],
            "created_at": r[14],
        }
        for r in ch_rows
    ]

    models_list = []
    for r in mod_rows:
        try:
            methods = json.loads(r[20]) if r[20] else []
        except Exception:
            methods = []
        models_list.append({
            "model_id": r[0],
            "provider_type": r[1],
            "provider_name": providers.get_provider_name(r[1]),
            "display_name": r[2],
            "owned_by": r[3],
            "family": r[4],
            "modality": r[5],
            "endpoint_kind": r[6],
            "context_window": r[7],
            "max_output_tokens": r[8],
            "supports_tools": bool(r[9]),
            "supports_vision": bool(r[10]),
            "supports_reasoning": bool(r[11]),
            "supports_json": bool(r[12]),
            "is_alias": bool(r[13]),
            "canonical_model_id": r[14],
            "open_weights": bool(r[15]),
            "release_date": r[16],
            "status": r[17],
            "input_price_per_1m": float(r[18] or 0.0),
            "output_price_per_1m": float(r[19] or 0.0),
            "supported_methods": methods,
            "provider_constraints": r[21] or "",
            "spec_source": r[22],
            "updated_at": r[23],
        })

    limits_list = [
        {
            "channel_id": r[0],
            "model_id": r[1],
            "entitlement": r[2],
            "rpm_limit": r[3],
            "rpd_limit": r[4],
            "tpm_limit": r[5],
            "itpm_limit": r[6],
            "otpm_limit": r[7],
            "tpd_limit": r[8],
            "max_output_cap": r[9],
            "limit_source": r[10],
            "evidence_note": r[11],
            "verified_at": r[12],
        }
        for r in lim_rows
    ]

    snapshots_list = []
    for r in snap_rows:
        try:
            parsed_sum = json.loads(r[3])
        except Exception:
            parsed_sum = r[3]
        snapshots_list.append({
            "channel_id": r[0],
            "probe_kind": r[1],
            "status_code": r[2],
            "summary": parsed_sum,
            "created_at": r[4],
        })

    runtime_list = [
        {
            "channel_id": r[0],
            "model_id": r[1],
            "state": r[2],
            "blocked_until": r[3],
            "remaining_rpm": r[4],
            "remaining_rpd": r[5],
            "remaining_tpm": r[6],
            "remaining_tpd": r[7],
            "consecutive_failures": r[8],
            "last_header_ts": r[9],
            "provider_reset_at": r[10],
            "last_error_class": r[11],
            "last_reason": r[12],
            "updated_at": r[13],
        }
        for r in rt_rows
    ]

    return {
        "providers": providers_list,
        "channels": channels_list,
        "models_catalog": models_list,
        "channel_model_limits": limits_list,
        "recent_snapshots": snapshots_list,
        "quota_runtime_state": runtime_list,
    }
