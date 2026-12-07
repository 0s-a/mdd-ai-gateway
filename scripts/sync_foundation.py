#!/usr/bin/env python3
"""
Foundation Sync & Documentation Generator.
1. Runs DB initialization & migration (`init_db()`).
2. Runs zero-cost live discovery across all active channels (`discovery.sync_all_channels()`).
3. Generates `docs/FOUNDATION_INVENTORY.md` with every provider, account, model, limit, and evidence source.
"""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from app.core import discovery, providers, registry
from app.core.database import init_db


def _fmt_num(val) -> str:
    if val is None:
        return "—"
    return f"{val:,}"


def generate_inventory_markdown(inv: dict) -> str:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines: list[str] = [
        "# توثيق الأساس الموحد لبوابة مدد AI (Foundation Inventory)",
        "",
        f"> **آخر تحديث وتوليد آلي:** `{now_str}`  ",
        "> **مصدر الحقيقة:** `app/core/providers.py` + `app/core/data/ssot_catalog.json` + `data/mdd_gateway.db`  ",
        "> **نطاق الوثيقة:** توثيق المزودين والحسابات والنماذج والحدود والأدلة فقط (بدون منطق التوجيه).",
        "",
        "---",
        "",
        "## 1. المزودون المعرّفون (`providers.py`)",
        "",
        "| ID | Slug | الاسم | نطاق الحصة (`quota_scope`) | التوقيت المرجعي للتصفير | التصفير المتبقي الآن | فحص `/auth/key` |",
        "| :---: | :--- | :--- | :--- | :--- | :---: | :---: |",
    ]

    for p in inv["providers"]:
        _, _, countdown = providers.get_provider_reset_window(p["type_id"])
        auth_probe = "نعم (مجاني)" if p["supports_auth_key_probe"] else "لا"
        lines.append(
            f"| `{p['type_id']}` | `{p['slug']}` | {p['display_name']} | `{p['quota_scope']}` | `{p['reset_timezone']}` | `{countdown}` | {auth_probe} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 2. الحسابات والقنوات المربوطة (`channels`)",
        "",
        "| ID | الاسم | المالك (`owner_label`) | المزود | بصمة المفتاح | الخطة | مجموعة الحساب (`account_group`) | النطاق | الانتهاء | الحالة |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: | :---: |",
    ]

    ch_map = {c["id"]: c for c in inv["channels"]}
    for c in inv["channels"]:
        exp = c["expires_at"][:10] if c["expires_at"] else "—"
        lines.append(
            f"| `{c['id']}` | {c['name']} | {c.get('owner_label') or '—'} | {c['provider_name']} | `{c['key_fingerprint']}` | `{c['tier']}` | `{c['account_group']}` | `{c['quota_scope']}` | `{exp}` | {c['status']} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 3. كتالوج النماذج والمواصفات التقنية (`models_catalog`)",
        "",
        "| النموذج | المزود | العائلة | النوع (`endpoint_kind`) | السياق | أقصى إخراج | أدوات | رؤية | تفكير | JSON | مفتوح الأوزان | القيود والملاحظات (`provider_constraints`) | الحالة |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: |",
    ]

    for m in inv["models_catalog"]:
        cons = (m.get("provider_constraints") or "—").replace("|", "/")
        lines.append(
            "| `{id}` | {prov} | `{fam}` | `{ep}` | {ctx} | {out} | {tools} | {vis} | {reas} | {js} | {ow} | {cons} | `{st}` |".format(
                id=m["model_id"],
                prov=m["provider_name"],
                fam=m.get("family") or "--",
                ep=m["endpoint_kind"],
                ctx=_fmt_num(m["context_window"]),
                out=_fmt_num(m["max_output_tokens"]),
                tools="✅" if m["supports_tools"] else "—",
                vis="✅" if m["supports_vision"] else "—",
                reas="✅" if m["supports_reasoning"] else "—",
                js="✅" if m["supports_json"] else "—",
                ow="✅" if m.get("open_weights") else "—",
                cons=cons,
                st=m["status"],
            )
        )

    lines += [
        "",
        "---",
        "",
        "## 4. مصفوفة الحدود والإتاحة بالأدلة (`channel_model_limits`)",
        "",
        "### أ. ملخص الحدود الموثّقة حسب `(المزود × النموذج)`",
        "",
        "| المزود | النموذج / النطاق | الإتاحة (`entitlement`) | `RPM` | `RPD` | `TPM` | `ITPM` | `OTPM` | `TPD` | `Max Out Cap` | المصدر (`source`) | الدليل (`evidence_note`) |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |",
    ]

    # Group identical profiles per (provider_type, model_id) for concise readability
    seen_summary: dict[tuple[int, str], tuple[int, dict]] = {}
    for lim in inv["channel_model_limits"]:
        ch = ch_map.get(lim["channel_id"], {})
        ptype = ch.get("type", 0)
        key = (ptype, lim["model_id"])
        if key not in seen_summary:
            seen_summary[key] = (1, lim)
        else:
            cnt, prev = seen_summary[key]
            seen_summary[key] = (cnt + 1, prev)

    for (ptype, mid), (cnt, lim) in sorted(seen_summary.items(), key=lambda x: (x[0][0], x[0][1])):
        pname = providers.get_provider_name(ptype)
        lines.append(
            "| {prov} ({cnt} قنوات) | `{mid}` | `{ent}` | {rpm} | {rpd} | {tpm} | {itpm} | {otpm} | {tpd} | {outc} | `{src}` | {note} |".format(
                prov=pname,
                cnt=cnt,
                mid=mid,
                ent=lim["entitlement"],
                rpm=_fmt_num(lim["rpm_limit"]),
                rpd=_fmt_num(lim["rpd_limit"]),
                tpm=_fmt_num(lim["tpm_limit"]),
                itpm=_fmt_num(lim["itpm_limit"]),
                otpm=_fmt_num(lim["otpm_limit"]),
                tpd=_fmt_num(lim["tpd_limit"]),
                outc=_fmt_num(lim["max_output_cap"]),
                src=lim["limit_source"],
                note=lim["evidence_note"],
            )
        )

    lines += [
        "",
        f"> **إجمالي صفوف `channel_model_limits` الموثّقة في القاعدة:** `{len(inv['channel_model_limits'])}` صفاً عبر `{len(inv['channels'])}` قناة.",
        "",
        "---",
        "",
        "## 5. الحالة الحية للرصيد (`quota_runtime_state`)",
        "",
        "| القناة (`channel_id`) | النموذج / النطاق | الحالة | المتبقي يومياً (`RPD`) | المتبقي بالدقيقة (`RPM`) | التصفير التالي | السبب / آخر فحص |",
        "| :--- | :--- | :---: | :---: | :---: | :--- | :--- |",
    ]
    rt_rows = inv.get("quota_runtime_state") or []
    if rt_rows:
        for rt in rt_rows:
            ch_info = ch_map.get(rt["channel_id"], {})
            ch_lbl = f"`{rt['channel_id']}` {ch_info.get('name', '')}".strip()
            lines.append(
                "| {ch} | `{mid}` | `{st}` | {rpd} | {rpm} | `{rst}` | {rsn} |".format(
                    ch=ch_lbl,
                    mid=rt["model_id"],
                    st=rt["state"],
                    rpd=_fmt_num(rt["remaining_rpd"]),
                    rpm=_fmt_num(rt["remaining_rpm"]),
                    rst=rt.get("provider_reset_at") or "—",
                    rsn=(rt.get("last_reason") or "—").replace("|", "/"),
                )
            )
    else:
        lines.append("| — | — | — | — | — | — | لا توجد صفوف رصيد حي مسجّلة بعد |")

    lines.append("")
    return "\n".join(lines)


async def main() -> int:
    init_db()
    registry.reload_catalog()
    sync_res = await discovery.sync_all_channels()
    inv = discovery.get_foundation_inventory()

    docs_dir = ROOT_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_doc = docs_dir / "FOUNDATION_INVENTORY.md"
    out_doc.write_text(generate_inventory_markdown(inv), encoding="utf-8")

    print(
        f"Foundation synced: channels={len(inv['channels'])}, "
        f"models={len(inv['models_catalog'])}, "
        f"limits={len(inv['channel_model_limits'])}, "
        f"probed={sync_res['channels_probed']}, "
        f"doc={out_doc}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
