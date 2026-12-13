"""AI Interface on Frappe Flow (2026-12-14): every AI Provider with an API key becomes a Flow Provider of its vendor
(one that exists is left as it is), each of its enabled models a Flow Model, and AI Settings' default, routing rules
and prompt templates point at those Flow Models. A provider Flow cannot take (the Claude subscription: a CLI login, no
API key) or one without a key is not moved and is named in the log ("AI Interface: providers moved to Flow").

Runs before the schema sync, from the old tables (read with SQL: the doctypes go in this release), and does nothing on
a site without them. Idempotent: a Flow Model that exists is reused.
"""

import frappe
from frappe.utils.password import get_decrypted_password

# AI Provider Type → Flow Provider vendor (LiteLLM's provider prefix); others are reached as an OpenAI-compatible
# endpoint with their base URL
VENDORS = {"anthropic": "anthropic", "openai": "openai", "google gemini": "gemini", "gemini": "gemini",
		   "openrouter": "openrouter", "groq": "groq", "mistral": "mistral", "deepseek": "deepseek", "xai": "xai",
		   "cerebras": "cerebras"}  # fmt: skip
NOT_MOVABLE = ("claude code", "subscription", "cli")


def execute():
	if not frappe.db.table_exists("AI Provider"):
		return
	moved, skipped, models = [], [], {}
	types = {}
	if frappe.db.table_exists("AI Provider Type"):
		types = {t.name: t for t in frappe.db.sql(
			"SELECT name, default_base_url, no_credential FROM `tabAI Provider Type`", as_dict=True)}  # fmt: skip
	for p in frappe.db.sql("SELECT name, provider_type, enabled, api_base_url FROM `tabAI Provider`", as_dict=True):
		kind = (p.provider_type or "").strip().lower()
		ptype = types.get(p.provider_type) or frappe._dict()
		p.api_base_url = (p.api_base_url or ptype.default_base_url or "").strip()
		if any(word in kind for word in NOT_MOVABLE) or "subscription" in p.name.lower():
			skipped.append(f"{p.name}: the Claude subscription has no API key for Flow")
			continue
		key = get_decrypted_password("AI Provider", p.name, "api_key", raise_exception=False)
		vendor = VENDORS.get(kind)
		if not vendor and not p.api_base_url.startswith(("http://", "https://")):
			skipped.append(f"{p.name}: no vendor Flow knows and no web address for it ({p.api_base_url or 'none'})")
			continue
		if not key and not ptype.no_credential:
			skipped.append(f"{p.name}: no API key")
			continue
		rows = frappe.db.sql(
			"SELECT model_id FROM `tabAI Provider Model` WHERE parent = %s AND enabled = 1 AND IFNULL(model_id, '') != ''",
			p.name, as_dict=True,
		)  # fmt: skip
		if not rows:
			skipped.append(f"{p.name}: no enabled model")
			continue
		flow_vendor = vendor or "custom_openai"
		if not frappe.db.exists("Flow Provider", flow_vendor):
			frappe.get_doc({"doctype": "Flow Provider", "provider": flow_vendor, "api_key": key or None,
							"base_url": None if vendor else p.api_base_url,
							"enabled": int(bool(p.enabled))}).insert(ignore_permissions=True)  # fmt: skip
		for row in rows:
			prefix = flow_vendor if vendor else "openai"
			model_id = row.model_id if row.model_id.startswith(f"{prefix}/") else f"{prefix}/{row.model_id}"
			title = f"{p.name} · {row.model_id}"[:140]
			if not frappe.db.exists("Flow Model", title):
				frappe.get_doc({"doctype": "Flow Model", "title": title, "model_id": model_id, "enabled": 1,
								"api_key": None if vendor else key, "base_url": None if vendor else p.api_base_url,
								}).insert(ignore_permissions=True)  # fmt: skip
			models[(p.name, row.model_id)] = title
		moved.append(f"{p.name} → Flow Provider {flow_vendor}, {len(rows)} model(s)")
	_point_settings_at(models)
	frappe.log_error(
		title="AI Interface: providers moved to Flow",
		message="Moved:\n" + "\n".join(moved or ["none"]) + "\n\nNot moved:\n" + "\n".join(skipped or ["none"]),
	)


def _model(models, provider, model_id):
	"""The Flow Model made for (provider, model id); with one of them only, the first that matches it."""
	if provider and model_id and (provider, model_id) in models:
		return models[(provider, model_id)]
	if provider:
		return next((title for (p, _m), title in models.items() if p == provider), None)
	if model_id:
		return next((title for (_p, m), title in models.items() if m == model_id), None)
	return None


def _point_settings_at(models):
	"""AI Settings' default, routing rules and prompt templates: from (provider, model id) to the Flow Model."""
	singles = dict(
		frappe.db.sql(
			"SELECT field, value FROM `tabSingles` WHERE doctype = 'AI Settings' AND field IN ('default_provider', 'default_model')"
		)
	)
	default = _model(models, singles.get("default_provider"), singles.get("default_model"))
	if default:
		frappe.db.set_single_value("AI Settings", "default_model", default)
	if frappe.db.table_exists("AI Routing Rule") and "provider" in frappe.db.get_table_columns("AI Routing Rule"):
		for r in frappe.db.sql("SELECT name, provider, model FROM `tabAI Routing Rule`", as_dict=True):
			frappe.db.set_value("AI Routing Rule", r.name, "model", _model(models, r.provider, r.model), update_modified=False)
	template_columns = frappe.db.get_table_columns("AI Prompt Template") if frappe.db.table_exists("AI Prompt Template") else []
	if "provider_override" in template_columns:
		for t in frappe.db.sql("SELECT name, provider_override, model_override FROM `tabAI Prompt Template`", as_dict=True):
			if t.provider_override or t.model_override:
				frappe.db.set_value("AI Prompt Template", t.name, "model_override",
									_model(models, t.provider_override, t.model_override), update_modified=False)  # fmt: skip
