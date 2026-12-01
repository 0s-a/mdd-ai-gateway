"""
قارئ ومولّد السجل الموحد للميتاداتا الرسمية (models_registry.json) من models_metadata/*.md.
يستخلص الأقسام 1 إلى 7 بشكل مهيكل وسريع، ويقرأ القسم 8 (البيانات الخام JSON) عند الطلب.
"""

import json
import logging
import re
from pathlib import Path

log = logging.getLogger("metadata_loader")

METADATA_DIR = Path("/mnt/date/my_project/ai-gateway-hub/models_metadata")
REGISTRY_PATH = Path(__file__).resolve().parent / "models_registry.json"

_CACHE: dict[str, dict] | None = None


def _strip_md(val: str) -> str:
    val = val.strip()
    if val.startswith("`") and val.endswith("`"):
        val = val[1:-1].strip()
    return val


def _parse_bool(val: str) -> bool:
    return _strip_md(val).lower() in ("true", "yes", "1")


def _parse_int_tokens(val: str) -> int:
    m = re.search(r"([\d,]+)", val)
    if not m:
        return 0
    return int(m.group(1).replace(",", ""))


def _parse_float(val: str) -> float | None:
    s = _strip_md(val).replace("$", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _extract_table_kv(section_text: str) -> dict[str, str]:
    kv: dict[str, str] = {}
    for line in section_text.splitlines():
        line = line.strip()
        if not line.startswith("|") or line.startswith("| :---") or line.startswith("| :---:"):
            continue
        parts = [p.strip() for p in line.strip("|").split("|")]
        if len(parts) >= 2:
            key = _strip_md(re.sub(r"\*+", "", parts[0]).strip())
            val = parts[1].strip()
            if key and val and key not in ("الخاصية", "المواصفة", "القدرة / المعامل", "البند"):
                kv[key] = val
    return kv


def _extract_markdown_table(section_text: str) -> list[dict[str, str]]:
    """يحوّل أي جدول Markdown قياسي إلى قائمة قواميس."""
    lines = [ln.strip() for ln in section_text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return []
    headers = [_strip_md(h) for h in lines[0].strip("|").split("|")]
    rows = []
    for ln in lines[2:]:
        if set(ln.replace("|", "").replace(":", "").replace("-", "").strip()) == set():
            continue
        vals = [_strip_md(v) for v in ln.strip("|").split("|")]
        if len(vals) == len(headers):
            rows.append(dict(zip(headers, vals)))
    return rows


def _extract_section(text: str, sec_num: int) -> str:
    m = re.search(
        rf"## {sec_num}\.[^\n]*\n(.*?)(?=\n## \d+\.|\Z)",
        text,
        re.DOTALL,
    )
    return m.group(1) if m else ""


def _parse_md_file(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception as exc:
        log.warning("Failed reading metadata %s: %s", path.name, exc)
        return None

    head_text = text.split("## 8.", 1)[0]
    kv = _extract_table_kv(head_text)

    slug = _strip_md(kv.get("معرّف النموذج (Model ID / Slug)", ""))
    if not slug:
        m = re.search(r"^#\s+.+?\(`([^`]+)`\)", head_text, re.MULTILINE)
        if m:
            slug = m.group(1).strip()
        else:
            return None

    display_name = _strip_md(kv.get("الاسم الرسمي (`displayName` / `name`)", slug))
    developer = _strip_md(kv.get("المطور / المالك الرسمي", "--")).split(" (في البوابة:")[0].strip("` ")
    family = _strip_md(kv.get("العائلة / البنية (`family`)", "--"))
    parameters = _strip_md(kv.get("عدد المعاملات الفعلي (`safetensors`)", "N/A"))
    license_name = _strip_md(kv.get("الترخيص (`license`)", "N/A"))
    open_weights = _parse_bool(kv.get("أوزان مفتوحة (`open_weights`)", "False"))
    release_date = _strip_md(kv.get("تاريخ الإصدار (`release_date`)", "N/A"))
    knowledge_cutoff = _strip_md(kv.get("حد المعرفة (`knowledge_cutoff`)", "N/A"))
    endpoint_types = [
        x.strip() for x in _strip_md(kv.get("نقاط النهاية في البوابة (`supported_endpoint_types`)", "openai")).split(",")
        if x.strip()
    ]

    hf_raw = kv.get("مستودع Hugging Face الرسمي", "")
    hf_match = re.search(r"\((https?://[^)]+)\)", hf_raw)
    hf_url = hf_match.group(1) if hf_match else None

    ctx_tokens = _parse_int_tokens(kv.get("نافذة السياق (`context_window` / `inputTokenLimit`)", "0"))
    max_out_tokens = _parse_int_tokens(kv.get("أقصى حد للإخراج (`max_completion_tokens` / `outputTokenLimit`)", "0"))
    modality = _strip_md(kv.get("نوع المعمارية (`modality`)", ""))
    tokenizer = _strip_md(kv.get("المُرمّز (`tokenizer`)", "--"))
    architectures = _strip_md(kv.get("HuggingFace `config.architectures`", "--"))
    model_type = _strip_md(kv.get("HuggingFace `config.model_type`", "--"))
    op_mode = _strip_md(kv.get("وضع التشغيل (`mode`)", "chat"))

    input_mod = _strip_md(kv.get("وسائط الإدخال (`input_modalities`)", "text"))
    output_mod = _strip_md(kv.get("وسائط الإخراج (`output_modalities`)", "text"))

    capabilities = {
        "vision": _parse_bool(kv.get("الرؤية البصرية (`vision`)", "False")),
        "audio_input": _parse_bool(kv.get("إدخال صوتي (`audio_input`)", "False")),
        "audio_output": _parse_bool(kv.get("إخراج صوتي (`audio_output`)", "False")),
        "tools": _parse_bool(kv.get("استدعاء الأدوات (`tool_call / tools`)", "False")),
        "reasoning": _parse_bool(kv.get("الاستدلال والتفكير (`reasoning / thinking`)", "False")),
        "structured_outputs": _parse_bool(kv.get("المخرجات المهيكلة (`structured_outputs / json_mode`)", "False")),
        "attachment": _parse_bool(kv.get("دعم المرفقات (`attachment`)", "False")),
    }

    api_params = {
        "supported_features": _strip_md(kv.get("ميزات Groq الرسمية (`supported_features`)", "")),
        "sampling_parameters": _strip_md(kv.get("معاملات Groq الرسمية (`supported_sampling_parameters`)", "")),
        "openrouter_parameters": _strip_md(kv.get("معاملات OpenRouter المدعومة", "")),
        "gemini_methods": _strip_md(kv.get("طرق التوليد الرسمية (`supportedGenerationMethods`)", "")),
        "gemini_defaults": _strip_md(kv.get("إعدادات التوليد الافتراضية (Gemini)", "")),
    }

    # القسم 4: التسعير
    input_per_1m = 0.0
    output_per_1m = 0.0
    pricing_tables: dict[str, list[dict[str, str]]] = {}
    sec4 = _extract_section(head_text, 4)
    if sec4:
        for sub_m in re.finditer(r"### ([^\n]+)\n(.*?)(?=\n### |\Z)", sec4, re.DOTALL):
            sub_title = sub_m.group(1).strip()
            sub_rows = _extract_markdown_table(sub_m.group(2))
            if sub_rows:
                pricing_tables[sub_title] = sub_rows

        m_mdev = re.search(r"### تسعير `models\.dev` المرجعي.*?(?=\n### |\Z)", sec4, re.DOTALL)
        if m_mdev:
            p_kv = _extract_table_kv(m_mdev.group(0))
            v_in = _parse_float(p_kv.get("input", ""))
            v_out = _parse_float(p_kv.get("output", ""))
            if v_in is not None:
                input_per_1m = v_in
            if v_out is not None:
                output_per_1m = v_out
        else:
            for line in sec4.splitlines():
                if "`prompt`" in line or "`input`" in line:
                    m_p = re.search(r"\$([\d.]+)\s*/\s*1M", line)
                    if m_p and input_per_1m == 0.0:
                        input_per_1m = float(m_p.group(1))
                elif "`completion`" in line or "`output`" in line:
                    m_p = re.search(r"\$([\d.]+)\s*/\s*1M", line)
                    if m_p and output_per_1m == 0.0:
                        output_per_1m = float(m_p.group(1))

    # القسم 5: بيانات Hugging Face
    sec5 = _extract_section(head_text, 5)
    hf_info: dict[str, str] = {}
    if sec5:
        for label, key_name in [
            ("Pipeline Tag", "pipeline_tag"),
            ("Library", "library"),
            ("Downloads / Likes", "downloads_likes"),
            ("Tags", "tags"),
        ]:
            m_hf = re.search(rf"\*\*{re.escape(label)}:\*\*\s*(.+)", sec5)
            if m_hf:
                hf_info[key_name] = _strip_md(m_hf.group(1)).replace("`", "")

    # القسم 6: توفر النموذج عبر المزودين في models.dev
    sec6 = _extract_section(head_text, 6)
    models_dev_providers = _extract_markdown_table(sec6) if sec6 else []

    # القسم 7: سجلات LiteLLM المطابقة
    sec7 = _extract_section(head_text, 7)
    litellm_records = _extract_markdown_table(sec7) if sec7 else []

    return {
        "slug": slug,
        "display_name": display_name,
        "developer": developer,
        "family": family,
        "parameters": parameters,
        "license": license_name,
        "open_weights": open_weights,
        "release_date": release_date,
        "knowledge_cutoff": knowledge_cutoff,
        "endpoint_types": endpoint_types,
        "hf_url": hf_url,
        "context_window": ctx_tokens,
        "max_output": max_out_tokens,
        "modality": modality or f"{input_mod} -> {output_mod}",
        "tokenizer": tokenizer,
        "architectures": architectures,
        "model_type": model_type,
        "mode": op_mode,
        "input_modalities": [x.strip() for x in input_mod.split(",") if x.strip()],
        "output_modalities": [x.strip() for x in output_mod.split(",") if x.strip()],
        "capabilities": capabilities,
        "api_params": api_params,
        "pricing_per_1m": {
            "input": input_per_1m,
            "output": output_per_1m,
        },
        "pricing_tables": pricing_tables,
        "huggingface": hf_info,
        "models_dev_providers": models_dev_providers,
        "litellm_records": litellm_records,
        "source_file": path.name,
    }


def build_registry_file() -> dict[str, dict]:
    """يقرأ مجلد models_metadata/*.md ويكتب السجل الموحد models_registry.json."""
    result: dict[str, dict] = {}
    if not METADATA_DIR.exists():
        log.warning("METADATA_DIR not found: %s", METADATA_DIR)
        return result

    for md_file in sorted(METADATA_DIR.glob("*.md")):
        if md_file.name.upper() == "README.MD":
            continue
        parsed = _parse_md_file(md_file)
        if parsed:
            result[parsed["slug"]] = parsed

    REGISTRY_PATH.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info("Built models_registry.json with %d models", len(result))
    return result


def load_all_metadata(force_reload: bool = False) -> dict[str, dict]:
    """يحمّل السجل السريع models_registry.json (ويبنيه إن لم يكن موجوداً)."""
    global _CACHE
    if _CACHE is not None and not force_reload:
        return _CACHE

    if REGISTRY_PATH.exists() and not force_reload:
        try:
            _CACHE = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            return _CACHE
        except Exception as exc:
            log.warning("Registry JSON read failed, rebuilding: %s", exc)

    _CACHE = build_registry_file()
    return _CACHE


def get_model_metadata(model_id: str) -> dict | None:
    return load_all_metadata().get(model_id)


def get_model_raw_json(model_id: str) -> dict | str | None:
    """يستخرج القسم 8 (JSON الخام الكامل) عند الطلب فقط."""
    meta = get_model_metadata(model_id)
    if not meta or not meta.get("source_file"):
        return None
    md_path = METADATA_DIR / meta["source_file"]
    if not md_path.exists():
        return None
    text = md_path.read_text(encoding="utf-8", errors="ignore")
    if "## 8." not in text:
        return None
    sec8 = text.split("## 8.", 1)[1]
    m = re.search(r"```json\s*\n(.*?)\n```", sec8, re.DOTALL)
    if not m:
        return None
    raw_str = m.group(1)
    try:
        return json.loads(raw_str)
    except Exception:
        return raw_str
