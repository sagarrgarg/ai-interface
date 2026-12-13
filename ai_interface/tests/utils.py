"""Fixtures for the AI Interface test suite (on Frappe Flow since 2026-12-14).

A "provider" here is a Frappe Flow Model (Flow owns providers, models and keys). The helpers keep their names from
before Flow so apps' tests (excom) read the same: make_provider makes a Flow Model named after it, make_provider_type
puts a test's scripted adapter in place of LiteLLM for every call (providers.adapter). Every record made here is
prefixed `_T` and torn down afterwards. Nothing in this suite touches the network.
"""

import frappe
from frappe.flow.lib.model import clear_enabled_cache

PREFIX = "_T"

TYPE_OPENAI = f"{PREFIX} Generic"
TYPE_LOCAL = f"{PREFIX} Local CLI"

PROVIDER_A = f"{PREFIX} Provider USD"
PROVIDER_B = f"{PREFIX} Provider INR"

ADAPTER = "ai_interface.providers.litellm_provider.LiteLLMProvider"


def make_provider_type(name=TYPE_OPENAI, adapter_path=None, **overrides):
	"""Before Flow, a vendor's wire settings. Now: the scripted adapter (a dotted path) every call goes through."""
	if adapter_path:
		frappe.flags.ai_interface_adapter = adapter_path
	return frappe._dict(name=name, adapter_path=adapter_path or ADAPTER)


def make_provider(name=PROVIDER_A, type_name=None, models=None, api_base_url=None, enabled=1, **overrides):
	"""A Flow Model named `name`, on the first model of `models` ({"model_id", "enabled"}); `api_base_url` is its base
	(a scripted adapter keys its script by it). Capabilities and prices are LiteLLM's: patch its catalog to shape
	them."""
	spec = (models or [{}])[0]
	model_id = spec.get("model_id") or "gpt-4o-mini"
	if "/" not in model_id:
		model_id = f"openai/{model_id}"
	if not frappe.db.exists("Flow Provider", "openai"):
		frappe.get_doc({"doctype": "Flow Provider", "provider": "openai", "api_key": "sk-test-not-a-real-key",
						"enabled": 1}).insert(ignore_permissions=True)  # fmt: skip
	if api_base_url and not api_base_url.startswith(("http://", "https://")):
		api_base_url = f"https://{api_base_url}.test"  # Flow wants an absolute URL; a scripted adapter keys by the label
	if frappe.db.exists("Flow Model", name):
		frappe.delete_doc("Flow Model", name, force=True, ignore_permissions=True)
	doc = frappe.get_doc({
		"doctype": "Flow Model",
		"title": name,
		"model_id": model_id,
		"enabled": int(bool(enabled and spec.get("enabled", 1))),
		"base_url": api_base_url or overrides.get("base_url"),
		"api_key": overrides.get("api_key", "sk-test-not-a-real-key"),
	}).insert(ignore_permissions=True)
	clear_enabled_cache()
	return doc


def settings_for_test(**overrides):
	"""AI Settings mutated in-memory only.

	Returned unsaved: the router and budget code read attributes off the doc, so a test can shape policy without
	writing to a Single that other tests share. `default_provider` (before Flow) is taken as the default model.
	"""
	doc = frappe.get_single("AI Settings")
	doc.routing_rules = []
	doc.app_budgets = []
	doc.enable_fallback = 1
	doc.enable_budget = 0
	doc.daily_budget = 0
	doc.monthly_budget = 0
	doc.budget_action = "Warn"
	doc.budget_alert_threshold = 80
	doc.default_model = None
	doc.vision_model = None
	doc.base_currency = "USD"
	if "default_provider" in overrides:
		overrides["default_model"] = overrides.pop("default_provider")
	doc.update(overrides)
	return doc


def add_rule(settings, provider, **kw):
	"""A routing rule to the Flow Model `provider` (or `model`)."""
	settings.append("routing_rules", {
		"enabled": kw.get("enabled", 1),
		"function_type": kw.get("function_type"),
		"calling_app": kw.get("calling_app"),
		"model": kw.get("model") or provider,
		"priority": kw.get("priority", 0),
	})
	return settings


def cleanup():
	"""Remove everything this module creates."""
	frappe.db.sql("DELETE FROM `tabAI Call Log` WHERE calling_app LIKE %s", (PREFIX + "%",))
	for name in frappe.get_all("Flow Model", filters={"title": ["like", PREFIX + "%"]}, pluck="name"):
		frappe.delete_doc("Flow Model", name, force=True, ignore_permissions=True)
	frappe.flags.ai_interface_adapter = None
	clear_enabled_cache()
	frappe.db.commit()
