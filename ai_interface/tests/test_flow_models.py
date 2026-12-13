"""Tests for a Flow Model as AI Interface's call target (2026-12-14): its key and base come from Frappe Flow (the model's
own, else its Flow Provider's), its LiteLLM route, vendor and capabilities (from LiteLLM's model catalog; a model it
does not know is allowed, never refused on a guess), and an unknown or disabled model is refused before any call."""

from unittest.mock import patch

import frappe
from frappe.flow.lib.model import clear_enabled_cache
from frappe.tests import IntegrationTestCase

from ai_interface.services import flow_models

TITLE = "AI Interface Test GPT"


def flow_model(title=TITLE, model_id="openai/gpt-4o-mini", key="sk-provider", **extra) -> str:
	"""A Flow Model (and its OpenAI Flow Provider with a key), for tests."""
	if not frappe.db.exists("Flow Provider", "openai"):
		frappe.get_doc({"doctype": "Flow Provider", "provider": "openai", "api_key": key, "enabled": 1}).insert()
	name = frappe.db.get_value("Flow Model", {"title": title})
	if name:
		frappe.db.set_value("Flow Model", name, {"model_id": model_id, "enabled": 1, **extra})
	else:
		name = frappe.get_doc({"doctype": "Flow Model", "title": title, "model_id": model_id, "enabled": 1, **extra}).insert().name
	clear_enabled_cache()
	return name


class TestFlowModels(IntegrationTestCase):
	def test_a_flow_model_carries_flows_credentials_and_its_vendor(self):
		target = flow_models.target(flow_model())
		self.assertEqual((target.vendor, target.model_id, target.provider_type), ("openai", "openai/gpt-4o-mini", "LiteLLM"))
		self.assertEqual(target.get_credential(), (frappe.get_doc("Flow Provider", "openai").get_password("api_key"), "API Key"))
		self.assertEqual(target.currency, "USD")
		target.record_health(ok=True)  # a no-op: a model's health is Flow's concern

	def test_capabilities_come_from_litellms_catalog_and_unknown_is_allowed(self):
		with patch("litellm.supports_vision", return_value=True), \
			 patch("litellm.supports_function_calling", return_value=False), \
			 patch("litellm.get_model_info", return_value={"max_input_tokens": 1000}):  # fmt: skip
			target = flow_models.target(flow_model())
			self.assertTrue(flow_models.capable(target, {"vision": True, "tools": False, "min_context": 10}))
			self.assertFalse(flow_models.capable(target, {"vision": False, "tools": True, "min_context": 0}))
			self.assertFalse(flow_models.capable(target, {"vision": False, "tools": False, "min_context": 5000}))
		with patch("litellm.supports_vision", side_effect=Exception("unknown model")), \
			 patch("litellm.get_model_info", side_effect=Exception("unknown model")):  # fmt: skip
			self.assertTrue(flow_models.capable(flow_models.target(flow_model()), {"vision": True, "tools": False, "min_context": 99}))

	def test_a_missing_or_disabled_model_is_refused(self):
		self.assertRaises(flow_models.RoutingError, flow_models.target, "No Such Model")
		name = flow_model()
		frappe.db.set_value("Flow Model", name, "enabled", 0)
		self.assertRaises(flow_models.RoutingError, flow_models.target, name)
