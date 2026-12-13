"""Capability routing.

Callers say what a call *needs* — vision, tools, a context window big enough for
the prompt — and the router picks a provider and model that can do it. Naming a
model in application code is what makes a provider un-swappable: point AI
Settings at a different vendor and every caller that hardcoded a Claude model id
starts failing. So the model name is resolved here, from configuration, at call
time.

Every candidate is a Frappe Flow Model (2026-12-14: Flow owns the providers, models and keys; services/flow_models.py).
Resolution order, most specific first:
    caller override -> prompt template override -> routing rules -> AI Settings default -> AI Settings vision model
    (the last only for a call that sends images)

Everything that survives is then filtered by capability, and what comes out is a
*chain*: the first entry serves the call, the rest are fallbacks for retryable
failures.
"""

import frappe
from frappe import _
from frappe.utils import flt

# Roughly four characters to a token. Only used to catch prompts that obviously
# overflow a model's context, so precision would buy nothing here.
CHARS_PER_TOKEN = 4

# Failures worth trying another provider for. Auth and configuration errors are
# deliberately absent: retrying a bad key just spends money to fail again.
RETRYABLE = {"Rate Limit", "Timeout", "Provider Error"}


from ai_interface.services.flow_models import RoutingError, capable, target  # noqa: E402


def build_chain(
	settings,
	*,
	provider: str | None,
	model: str | None,
	template: str | None,
	function_type: str,
	calling_app: str,
	needs: list[str] | None,
	prompt: str,
) -> list[dict]:
	"""Ordered list of {provider (the vendor), model (a Flow Model)} to try, best first.

	`model` (or, from callers written before Flow, `provider`) names a Flow Model by name or model id. Raises before
	anything is queued if nothing can serve the call — a clear error now beats a confusing vendor rejection inside a
	background job.
	"""
	requirements = _requirements(needs, prompt)
	# Before Flow, callers named a provider and a model on it; the provider is the Flow Model now.
	named = provider if provider and frappe.db.exists("Flow Model", provider) else (model or provider)
	candidates = _candidates(settings, named, template, function_type, calling_app, requirements)
	if not candidates:
		frappe.throw(
			_("No AI model is set. Set a Default Model (a Flow Model) in AI Settings, or add a routing rule."),
			exc=RoutingError,
		)
	chain, rejections = [], []
	for name in candidates:
		try:
			resolved = _resolve(name, requirements)
		except RoutingError as e:
			rejections.append(str(e))
			continue
		if not any(c["model"] == resolved["model"] for c in chain):
			chain.append(resolved)
	if not chain:
		frappe.throw(_("No model can serve this call.<br><br>{0}").format("<br>".join(rejections)), exc=RoutingError)
	if not settings.get("enable_fallback", 1):
		return chain[:1]
	return chain


def _requirements(needs: list[str] | None, prompt: str) -> dict:
	req = {"vision": False, "tools": False, "min_context": 0}
	for need in needs or []:
		key = str(need).strip().lower()
		if key in ("vision", "image", "images"):
			req["vision"] = True
		elif key in ("tools", "tool", "function_calling"):
			req["tools"] = True
	req["min_context"] = int(len(prompt or "") / CHARS_PER_TOKEN)
	return req


def _candidates(settings, named, template, function_type, calling_app, req) -> list[str]:
	"""Flow Model names, most specific first. A caller's or a template's model wins outright."""
	if named:
		return [named]
	if template:
		override = frappe.db.get_value("AI Prompt Template", template, "model_override")
		if override:
			return [override]
	out = [r.model for r in _matching_rules(settings, function_type, calling_app) if r.model]
	if settings.get("default_model"):
		out.append(settings.default_model)
	if req["vision"] and settings.get("vision_model"):
		out.append(settings.vision_model)
	return out


def _matching_rules(settings, function_type: str, calling_app: str) -> list:
	"""Rules that apply here, most specific first, then by priority.
	Specificity beats priority so a rule written for one app is never shadowed
	by a lower-priority catch-all.
	"""
	matches = []
	for rule in settings.get("routing_rules") or []:
		if not rule.enabled:
			continue
		if rule.function_type and rule.function_type != function_type:
			continue
		if rule.calling_app and rule.calling_app != calling_app:
			continue
		specificity = (1 if rule.calling_app else 0) + (1 if rule.function_type else 0)
		matches.append((-specificity, flt(rule.priority), rule.idx, rule))
	return [m[-1] for m in sorted(matches, key=lambda m: m[:3])]


def _flow_model(name: str) -> str:
	"""The Flow Model a caller means: by its name, else by its model id ("openai/gpt-4o" or "gpt-4o")."""
	if frappe.db.exists("Flow Model", name):
		return name
	found = frappe.db.get_value("Flow Model", {"model_id": name}) or frappe.db.get_value(
		"Flow Model", {"model_id": ("like", f"%/{name}")}
	)
	if not found:
		frappe.throw(_("No Flow Model is named {0} or has that model id.").format(name), exc=RoutingError)
	return found


def _resolve(name: str, req: dict) -> dict:
	model = target(_flow_model(name))
	if not capable(model, {"vision": req["vision"], "tools": False, "min_context": 0}):
		raise RoutingError(_("{0} does not read images.").format(model.name))
	if not capable(model, {"vision": False, "tools": req["tools"], "min_context": 0}):
		raise RoutingError(_("{0} does not use tools.").format(model.name))
	if not capable(model, {"vision": False, "tools": False, "min_context": req["min_context"]}):
		raise RoutingError(_("{0} cannot hold a prompt of about {1} tokens.").format(model.name, req["min_context"]))
	return {"provider": model.vendor, "model": model.name}
