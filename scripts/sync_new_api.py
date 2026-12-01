"""
مزامنة الموردين (vendors) والنماذج (models) الرسمية من models_registry.json
إلى قاعدة بيانات البوابة الرئيسية New-API (one-api.db).
ينشئ نسخة احتياطية قبل أي تعديل.
"""

import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.config import DB_PATH
from app.core.metadata_loader import build_registry_file
from app.core.models_catalog import MODEL_SPECS

VENDOR_META = {
    "Google": {"desc": "Google Gemini & Gemma family models", "icon": "gemini"},
    "Alibaba Cloud": {"desc": "Qwen open-weights & coding models", "icon": "qwen"},
    "OpenAI": {"desc": "OpenAI GPT, o1 & Whisper models", "icon": "openai"},
    "NVIDIA": {"desc": "NVIDIA Nemotron ultra & vision models", "icon": "nvidia"},
    "SDAIA": {"desc": "ALLaM Arabic flagship language model", "icon": "allam"},
    "LiquidAI": {"desc": "Liquid Foundation Micro models", "icon": "liquid"},
    "Meta": {"desc": "Meta Llama open-weights models", "icon": "meta"},
    "Microsoft": {"desc": "Microsoft Phi reasoning models", "icon": "microsoft"},
    "Canopy Labs": {"desc": "Orpheus Arabic Saudi TTS models", "icon": "audio"},
    "OpenRouter": {"desc": "OpenRouter free community models", "icon": "openrouter"},
}


def _resolve_vendor_name(slug: str, dev: str) -> str:
    d = (dev or "").lower()
    s = slug.lower()
    if "gemini" in d or "google" in d or s.startswith("gemini") or s.startswith("gemma"):
        return "Google"
    if "alibaba" in d or s.startswith("qwen"):
        return "Alibaba Cloud"
    if "openai" in d or s.startswith("openai/") or s.startswith("whisper"):
        return "OpenAI"
    if "nvidia" in s or "nemotron" in s:
        return "NVIDIA"
    if "sdaia" in d or "allam" in s:
        return "SDAIA"
    if "liquid" in d or s.startswith("liquid/"):
        return "LiquidAI"
    if "meta" in d or s.startswith("meta/"):
        return "Meta"
    if "microsoft" in d or s.startswith("microsoft/"):
        return "Microsoft"
    if "canopy" in d or "orpheus" in s:
        return "Canopy Labs"
    return "OpenRouter"


def _build_tags(meta: dict, spec: dict) -> str:
    tags = []
    if spec.get("tier"):
        tags.append(f"Tier {spec['tier']}")
    caps = meta.get("capabilities", {})
    if caps.get("vision"):
        tags.append("Vision")
    if caps.get("tools"):
        tags.append("Tools")
    if caps.get("reasoning"):
        tags.append("Reasoning")
    if caps.get("structured_outputs"):
        tags.append("JSON")
    if meta.get("open_weights"):
        tags.append("OpenWeights")
    ctx = meta.get("context_window") or 0
    if ctx >= 1_000_000:
        tags.append("1M Context")
    elif ctx >= 100_000:
        tags.append(f"{round(ctx/1024)}K Context")
    return ",".join(tags[:6])


def _build_endpoints(meta: dict) -> str:
    ep_types = meta.get("endpoint_types") or ["openai"]
    ep_map = {}
    if "openai" in ep_types:
        ep_map["openai"] = "/v1/chat/completions"
    if "gemini" in ep_types:
        ep_map["gemini"] = "/v1beta/models"
    if "audio" in meta.get("output_modalities", []) or "speech" in meta.get("output_modalities", []):
        ep_map["openai"] = "/v1/audio/speech"
    if "audio" in meta.get("input_modalities", []) and "text" not in meta.get("input_modalities", []):
        ep_map["openai"] = "/v1/audio/transcriptions"
    return json.dumps(ep_map, ensure_ascii=False)


def sync():
    db_path = Path(DB_PATH)
    if not db_path.exists():
        raise FileNotFoundError(f"DB not found: {db_path}")

    # 1. نسخة احتياطية
    bak_path = db_path.with_name(f"one-api.db.bak_{int(time.time())}")
    shutil.copy2(db_path, bak_path)
    print(f"Backup created: {bak_path}")

    # 2. تحديث السجل الموحد
    registry = build_registry_file()
    now = int(time.time())

    conn = sqlite3.connect(str(db_path), timeout=5.0)
    cur = conn.cursor()

    # 3. مزامنة vendors
    vendor_ids: dict[str, int] = {}
    for v_name, v_info in VENDOR_META.items():
        row = cur.execute(
            "SELECT id FROM vendors WHERE name = ? AND deleted_at IS NULL", (v_name,)
        ).fetchone()
        if row:
            v_id = row[0]
            cur.execute(
                "UPDATE vendors SET description=?, icon=?, status=1, updated_time=? WHERE id=?",
                (v_info["desc"], v_info["icon"], now, v_id),
            )
        else:
            cur.execute(
                """INSERT INTO vendors (name, description, icon, status, created_time, updated_time)
                   VALUES (?, ?, ?, 1, ?, ?)""",
                (v_name, v_info["desc"], v_info["icon"], now, now),
            )
            v_id = cur.lastrowid
        vendor_ids[v_name] = v_id

    # 4. مزامنة models
    inserted = 0
    updated = 0
    for slug, meta in sorted(registry.items()):
        spec = MODEL_SPECS.get(slug, {})
        v_name = _resolve_vendor_name(slug, meta.get("developer", ""))
        v_id = vendor_ids.get(v_name, 0)
        v_icon = VENDOR_META.get(v_name, {}).get("icon", "")
        tags = _build_tags(meta, spec)
        endpoints = _build_endpoints(meta)

        desc = spec.get("description") or (
            f"{meta.get('display_name', slug)} — Context: {meta.get('context_window', 0):,}, "
            f"Max Output: {meta.get('max_output', 0):,}, Modality: {meta.get('modality', 'text->text')}."
        )

        row = cur.execute(
            "SELECT id FROM models WHERE model_name = ? AND deleted_at IS NULL", (slug,)
        ).fetchone()
        if row:
            cur.execute(
                """UPDATE models
                   SET description=?, icon=?, tags=?, vendor_id=?, endpoints=?,
                       status=1, sync_official=0, updated_time=?
                   WHERE id=?""",
                (desc, v_icon, tags, v_id, endpoints, now, row[0]),
            )
            updated += 1
        else:
            cur.execute(
                """INSERT INTO models
                   (model_name, description, icon, tags, vendor_id, endpoints, status, sync_official, created_time, updated_time, name_rule)
                   VALUES (?, ?, ?, ?, ?, ?, 1, 0, ?, ?, 0)""",
                (slug, desc, v_icon, tags, v_id, endpoints, now, now),
            )
            inserted += 1

    conn.commit()
    conn.close()
    print(f"Sync complete: vendors={len(vendor_ids)}, models_inserted={inserted}, models_updated={updated}")


if __name__ == "__main__":
    sync()
