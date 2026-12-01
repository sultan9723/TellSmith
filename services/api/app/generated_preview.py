"""Generate the bounded, credential-free lead intake app preview."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.automation import validate_spec


ALLOWED_FILES = {"index.html", "app.js", "styles.css"}
SUPPORTED_PREVIEW_FIELDS = {"company", "priority"}


def apply_supported_preview_change(spec: dict[str, Any], request_text: str) -> dict[str, Any]:
    """Apply only an explicit, bounded lead-form change to a copied spec."""
    text = request_text.strip()
    match = re.search(r"\b(?:add|collect|include)\s+(?:an?\s+)?(company|priority)(?:\s+field)?\b", text, re.IGNORECASE)
    if not match:
        raise ValueError("Unsupported preview change. Supported changes are adding a company or priority field.")
    field = match.group(1).lower()
    updated = json.loads(json.dumps(spec))
    current = list(updated.get("preview_fields") or [])
    if field not in current:
        current.append(field)
    updated["preview_fields"] = current
    return updated


def generate_lead_preview(spec: dict[str, Any], build_id: str) -> tuple[dict[str, str], str]:
    """Return deterministic browser files for the supported lead pattern."""
    if spec.get("automation_pattern") not in (None, "lead_validation_routing"):
        raise ValueError("Only the lead_validation_routing preview is supported.")
    missing = validate_spec(spec)
    if missing:
        raise ValueError("Resolve automation details before generating the preview.")
    # Required lead fields are part of the locked automation contract.  Older
    # previews used preview_fields for additive form fields, so retain that
    # compatibility while deriving supported optional fields from required_fields
    # as well.  This prevents a valid priority requirement from disappearing at
    # the generated-file boundary.
    required_fields = [str(field) for field in (spec.get("required_fields") or [])]
    preview_fields = list(dict.fromkeys([
        *(field for field in required_fields if field not in {"name", "email", "region"}),
        *(str(field) for field in (spec.get("preview_fields") or [])),
    ]))
    unsupported_fields = [field for field in preview_fields if field not in SUPPORTED_PREVIEW_FIELDS]
    if unsupported_fields:
        raise ValueError("Unsupported generated preview fields: " + ", ".join(unsupported_fields))
    config = {
        "build_id": build_id,
        "required_fields": spec.get("required_fields", []),
        "routing_rules": spec.get("routing_rules", []),
        "preview_fields": preview_fields,
    }
    config_json = json.dumps(config, sort_keys=True, separators=(",", ":"))
    labels = {"name": "Name", "email": "Email", "region": "Region", "company": "Company", "priority": "Priority"}
    form_fields = list(dict.fromkeys(["name", "email", "region", *preview_fields]))
    field_markup = "".join(
        f'<label>{labels[field]}<input name="{field}" autocomplete="{field}"{" type=\"email\"" if field == "email" else ""}{" value=\"NA\"" if field == "region" else ""}></label>'
        for field in form_fields
    )
    files = {
        "index.html": f"""<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>TellSmith lead intake</title><link rel=\"stylesheet\" href=\"./styles.css\"></head><body><main><p class=\"eyebrow\">Synthetic generated preview</p><h1>Lead intake</h1><p class=\"muted\">This form uses the approved lead-routing scope and the isolated mock CRM.</p><form id=\"lead-form\">{field_markup}<button type=\"submit\">Submit synthetic lead</button></form><p id=\"state\" role=\"status\"></p><section id=\"result\" hidden><h2>Outcome</h2><p id=\"route\"></p><p id=\"receipt\"></p><details><summary>Technical details</summary><p id=\"execution\"></p><pre id=\"evidence\"></pre></details></section></main><script src=\"./app.js\" defer></script></body></html>""",
        "styles.css": """*{box-sizing:border-box}body{margin:0;background:#f5f7fb;color:#172033;font:16px system-ui,sans-serif}main{max-width:560px;margin:32px auto;padding:28px;background:white;border:1px solid #dce2ed;border-radius:16px;box-shadow:0 12px 32px #17203312}.eyebrow{color:#4d6b9b;text-transform:uppercase;letter-spacing:.08em;font-size:12px;font-weight:700}h1{margin:.2em 0}label{display:block;margin:16px 0;font-weight:600}input{display:block;width:100%;margin-top:6px;padding:10px;border:1px solid #b9c3d4;border-radius:8px;font:inherit}button{padding:11px 16px;border:0;border-radius:8px;background:#2463eb;color:#fff;font-weight:700;cursor:pointer}.muted{color:#5c6880}#state{min-height:24px}#result{margin-top:24px;padding:16px;background:#eef5ff;border-radius:10px}pre{white-space:pre-wrap;font-size:12px}""",
        "app.js": f"""const CONFIG={config_json};const form=document.getElementById('lead-form');const state=document.getElementById('state');const result=document.getElementById('result');const route=document.getElementById('route');const receipt=document.getElementById('receipt');const execution=document.getElementById('execution');const evidence=document.getElementById('evidence');const apiPath='/api/v1/automation-builds/'+CONFIG.build_id+'/previews';function setState(value){{state.textContent=value;}}function routeFor(region){{const rule=(CONFIG.routing_rules||[]).find(item=>{{if(!item)return false;if(item.region===region)return true;const condition=typeof item.condition==='string'&&item.condition.match(/^\\s*region\\s*==\\s*['\"]([^'\"]+)['\"]\\s*$/i);return Boolean(condition&&condition[1]===region);}});return rule?(rule.action||('route to '+rule.queue)):'Rejected: unsupported region';}}async function loadLatest(){{try{{const response=await fetch(apiPath,{{credentials:'include'}});if(!response.ok)return;const runs=await response.json();const latest=runs[0];if(latest&&latest.status==='succeeded')showResult(latest);}}catch{{}}}}function showResult(run){{const payload=run.result&&run.result.response&&run.result.response.payload||{{}};const response=run.result&&run.result.response||{{}};const input=run.input_payload||{{}};const routeText=routeFor(payload.region||response.region||input.region||'');route.textContent=routeText.startsWith('Rejected')?routeText:'Lead accepted and routed to '+routeText.replace(/^route to /,'');const receiptId=response.receipt_id||payload.receipt_id;receipt.textContent=receiptId?'Mock CRM receipt: '+receiptId:'No CRM receipt recorded';execution.textContent=run.execution_id?'n8n execution: '+run.execution_id:'Execution ID unavailable';evidence.textContent=JSON.stringify(run.result,null,2);result.hidden=false;setState('Preview completed.');}}form.addEventListener('submit',async event=>{{event.preventDefault();setState('Submitting synthetic lead…');result.hidden=true;const lead=Object.fromEntries(new FormData(form).entries());try{{const csrf=await fetch('/api/v1/auth/csrf',{{credentials:'include'}}).then(r=>r.json());const response=await fetch(apiPath,{{method:'POST',credentials:'include',headers:{{'Content-Type':'application/json','X-CSRF-Token':csrf.csrf_token}},body:JSON.stringify({{lead}})}});const run=await response.json();if(!response.ok)throw new Error(run.detail||'Preview failed.');if(run.status==='succeeded')showResult(run);else setState(run.error_message||'Preview failed.');}}catch(error){{setState(error.message||'Preview failed.');}}}});loadLatest();""",
    }
    app_hash = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return files, app_hash
