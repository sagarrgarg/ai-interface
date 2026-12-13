"""Tests for capability routing on Frappe Flow Models (2026-12-14): caller → prompt template → routing rules → AI
Settings (default, then the vision model when images are sent), each a Flow Model; a model that cannot serve the call
is skipped with the reason; the chain is the fallback order. LiteLLM's catalog is replaced where capability matters."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from ai_interface.services import flow_models, router
from ai_interface.tests.test_flow_models import flow_model

DEFAULT, VISION, CHEAP = "AI Router Default", "AI Router Vision", "AI Router Cheap"


def _settings(**overrides):
	doc = frappe.get_single("AI Settings")
	doc.routing_rules = []
	doc.update({"default_model": None, "vision_model": None, "enable_fallback": 1, **overrides})
	return doc


def _rule(model, calling_app=None, function_type=None, priority=0, enabled=1):
	return frappe._dict(model=model, calling_app=calling_app, function_type=function_type, priority=priority,
						enabled=enabled, idx=0)  # fmt: skip


def _chain(settings, needs=None, model=None, template=None, function_type="Generation", calling_app="excom", prompt="hi"):
	return router.build_chain(settings, provider=None, model=model, template=template, function_type=function_type,
							  calling_app=calling_app, needs=needs, prompt=prompt)  # fmt: skip


class TestRouter(IntegrationTestCase):
	def setUp(self):
		self.default = flow_model(DEFAULT, "openai/gpt-4o-mini")
		self.vision = flow_model(VISION, "openai/gpt-4o")
		self.cheap = flow_model(CHEAP, "groq/llama-3.1-8b-instant")

	def vision_only(self, *models):
		"""LiteLLM's catalog says only `models` (Flow Model names) read images."""
		ids = {frappe.db.get_value("Flow Model", m, "model_id") for m in models}
		return patch("litellm.get_model_info", side_effect=lambda mid: {"supports_vision": mid in ids})

	def test_the_default_model_serves_a_plain_call(self):
		self.assertEqual(_chain(_settings(default_model=self.default)), [{"provider": "openai", "model": self.default}])

	def test_a_call_with_images_falls_to_the_vision_model(self):
		with self.vision_only(self.vision):
			chain = _chain(_settings(default_model=self.cheap, vision_model=self.vision), needs=["vision"])
		self.assertEqual([c["model"] for c in chain], [self.vision])

	def test_caller_override_wins_by_flow_model_or_model_id(self):
		settings = _settings(default_model=self.default)
		self.assertEqual(_chain(settings, model=self.cheap)[0]["model"], self.cheap)
		self.assertEqual(_chain(settings, model="groq/llama-3.1-8b-instant")[0]["model"], self.cheap)
		self.assertEqual(_chain(settings, model="llama-3.1-8b-instant")[0]["model"], self.cheap)

	def test_a_specific_rule_beats_a_catch_all_and_rules_come_before_the_default(self):
		settings = _settings(default_model=self.default)
		settings.routing_rules = [_rule(self.cheap), _rule(self.vision, calling_app="excom")]
		self.assertEqual([c["model"] for c in _chain(settings)], [self.vision, self.cheap, self.default])
		self.assertEqual([c["model"] for c in _chain(settings, calling_app="docpulse")], [self.cheap, self.default])
		settings.routing_rules = [_rule(self.cheap, function_type="Vision"), _rule(self.vision, enabled=0)]
		self.assertEqual([c["model"] for c in _chain(settings)], [self.default])

	def test_fallback_off_keeps_one_entry_and_the_chain_has_no_duplicates(self):
		settings = _settings(default_model=self.default)
		settings.routing_rules = [_rule(self.default), _rule(self.cheap)]
		self.assertEqual([c["model"] for c in _chain(settings)], [self.default, self.cheap])
		settings.enable_fallback = 0
		self.assertEqual(len(_chain(settings)), 1)

	def test_a_model_that_cannot_serve_is_skipped_and_nothing_left_is_refused(self):
		with self.vision_only(self.vision):
			with self.assertRaises(router.RoutingError) as caught:
				_chain(_settings(default_model=self.cheap), needs=["vision"])
		self.assertIn("does not read images", str(caught.exception))
		frappe.db.set_value("Flow Model", self.cheap, "enabled", 0)
		with self.assertRaises(router.RoutingError):
			_chain(_settings(default_model=self.cheap))
		with self.assertRaises(router.RoutingError) as caught:
			_chain(_settings())
		self.assertIn("No AI model", str(caught.exception))

	def test_an_unknown_model_name_is_refused(self):
		with self.assertRaises(router.RoutingError):
			_chain(_settings(default_model=self.default), model="no-such-model")

	def test_auth_and_config_errors_are_never_retryable(self):
		self.assertNotIn("Authentication Error", router.RETRYABLE)
		self.assertIn("Rate Limit", router.RETRYABLE)
		self.assertIs(router.RoutingError, flow_models.RoutingError)
