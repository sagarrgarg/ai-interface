"""A Frappe Flow Model as AI Interface's call target (2026-12-14, AI Interface on Frappe Flow).

Flow owns the providers, the models and the keys (Flow Provider, Flow Model). A call target is a Flow Model by name:
its key and base come from Flow (`model_config`: the model's own, else its provider's), its LiteLLM route from Flow
(`litellm_route`), its vendor from the model id ("anthropic/claude-…" → anthropic). Capabilities come from LiteLLM's
model catalog; a model the catalog does not know is allowed (refusing a model the vendor would accept is worse than
trusting the configuration). Cost is LiteLLM's, in USD (providers/litellm_provider.py).

The target keeps the few attributes the call path read off an AI Provider (removed 2026-12-14) before (get_credential, api_base_url,
provider_type, currency, record_health), so the services did not have to change shape.
"""

from dataclasses import dataclass

import frappe
from frappe import _

PROVIDER_TYPE = "LiteLLM"
CURRENCY = "USD"


class RoutingError(frappe.ValidationError):
	pass


@dataclass
class Target:
	name: str  # the Flow Model's name
	model_id: str  # LiteLLM's route for it
	vendor: str
	api_key: str | None
	api_base_url: str
	provider_type: str = PROVIDER_TYPE
	currency: str = CURRENCY

	def get_credential(self) -> tuple[str, str]:
		return self.api_key or "", "API Key"

	def record_health(self, ok: bool = True, error: str | None = None) -> None:
		"""A model's health is Flow's concern now; kept so the call path reads the same."""


def target(model: str) -> Target:
	"""The Flow Model `model` ready to call: credentials, route and vendor. Refused when it is missing or disabled."""
	if not model or not frappe.db.exists("Flow Model", model):
		frappe.throw(_("Flow Model {0} does not exist. Add it in the desk (Flow Model) or pick another.").format(model),
					 exc=RoutingError)  # fmt: skip
	if not frappe.db.get_value("Flow Model", model, "enabled"):
		frappe.throw(_("Flow Model {0} is disabled.").format(model), exc=RoutingError)
	from frappe.flow.lib.model import litellm_route, model_config

	config = model_config(model, check_permission=False)
	model_id, api_base = litellm_route(config["model"], config.get("api_base"))
	return Target(name=model, model_id=model_id, vendor=(config["model"].partition("/")[0] or "custom"),
				  api_key=config.get("api_key"), api_base_url=api_base or "")  # fmt: skip


def capable(model: Target, req: dict) -> bool:
	"""Whether the model can serve a call needing `req` ({vision, tools, min_context}), by LiteLLM's model catalog; a
	model the catalog does not know can serve anything (the configuration is trusted)."""
	import litellm

	try:
		info = litellm.get_model_info(model.model_id) or {}
	except Exception:
		return True
	if req.get("vision") and info.get("supports_vision") is False:
		return False
	if req.get("tools") and info.get("supports_function_calling") is False:
		return False
	window = info.get("max_input_tokens")
	if req.get("min_context") and window and window < req["min_context"]:
		return False
	return True


def enabled_models() -> list[str]:
	"""Every enabled chat (not embedding) Flow Model, oldest first."""
	return frappe.get_all("Flow Model", filters={"enabled": 1, "embedding": 0}, pluck="name", order_by="creation asc")
