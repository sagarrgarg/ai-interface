"""Tests for the one adapter that serves every Flow Model (2026-12-14, AI Interface on Frappe Flow): requests go out
through LiteLLM in the OpenAI format with the Flow Model's key and base; the answer, the tool calls, the tokens and
LiteLLM's cost come back in the shape every service already reads. LiteLLM is replaced; nothing reaches a vendor."""

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from ai_interface.providers.base import CompletionRequest, ProviderHTTPError
from ai_interface.providers.litellm_provider import LiteLLMProvider

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def _answer(content="Hello", tool_calls=None, finish="stop", usage=None, model="openai/gpt-4o-mini"):
	message = {"role": "assistant", "content": content}
	if tool_calls:
		message["tool_calls"] = tool_calls
	data = {"model": model, "choices": [{"message": message, "finish_reason": finish}],
			"usage": usage or {"prompt_tokens": 12, "completion_tokens": 3}}  # fmt: skip
	return SimpleNamespace(model_dump=lambda: data)


class TestLiteLLMProvider(IntegrationTestCase):
	def call(self, method, *args, answer=None, cost=0.0042, **kwargs):
		sent = {}

		def completion(**payload):
			sent.update(payload)
			return answer or _answer()

		with patch("litellm.completion", side_effect=completion), patch("litellm.completion_cost", return_value=cost):
			response = getattr(LiteLLMProvider(), method)(*args, **kwargs)
		return response, sent

	def test_chat_goes_out_with_the_flow_models_key_and_base(self):
		response, sent = self.call("chat", [{"role": "user", "content": "Hi"}], model="openai/gpt-4o-mini",
								   max_tokens=50, credential="sk-test", api_base_url="https://proxy.example")  # fmt: skip
		self.assertEqual((sent["model"], sent["api_key"], sent["api_base"]), ("openai/gpt-4o-mini", "sk-test", "https://proxy.example"))
		self.assertTrue(sent["drop_params"])  # a parameter a model does not take is left out, not an error
		self.assertEqual((response.content, response.input_tokens, response.output_tokens), ("Hello", 12, 3))
		self.assertEqual(response.raw_response["cost_usd"], 0.0042)

	def test_vision_sends_each_image_as_a_data_url(self):
		_, sent = self.call("vision", [{"role": "user", "content": "Read the invoice"}], images=[PNG],
							model="openai/gpt-4o", max_tokens=200)  # fmt: skip
		content = sent["messages"][-1]["content"]
		self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/png;base64,"))
		self.assertEqual(content[-1], {"type": "text", "text": "Read the invoice"})

	def test_complete_maps_tools_schema_and_effort_and_reads_tool_calls(self):
		call = {"id": "c1", "type": "function", "function": {"name": "erp_read", "arguments": '{"doctype": "Item"}'}}
		request = CompletionRequest(messages=[{"role": "user", "content": "List items"}], model="anthropic/claude-sonnet-4-6",
									max_tokens=100, system=[{"text": "Be terse.", "cache": True}],
									tools=[{"name": "erp_read", "description": "Read", "input_schema": {"type": "object"}}],
									output_schema={"type": "object", "properties": {}}, effort="high")  # fmt: skip
		response, sent = self.call("complete", request, answer=_answer(content="", tool_calls=[call], finish="tool_calls"))
		self.assertEqual(sent["messages"][0], {"role": "system", "content": "Be terse."})
		self.assertEqual(sent["tools"][0]["function"]["name"], "erp_read")
		self.assertEqual(sent["response_format"]["type"], "json_schema")
		self.assertEqual(sent["reasoning_effort"], "high")
		self.assertEqual((response.stop_reason, response.tool_calls[0].name, response.tool_calls[0].input),
						 ("tool_use", "erp_read", {"doctype": "Item"}))  # fmt: skip
		self.assertEqual(response.assistant_message["tool_calls"], [call])
		self.assertEqual(LiteLLMProvider().tool_results_message([{"id": "c1", "content": "[]"}]),
						 [{"role": "tool", "tool_call_id": "c1", "content": "[]"}])  # fmt: skip

	def test_a_vendor_error_carries_its_status(self):
		error = type("RateLimitError", (Exception,), {"status_code": 429})("slow down")
		with patch("litellm.completion", side_effect=error), self.assertRaises(ProviderHTTPError) as caught:
			LiteLLMProvider().chat([{"role": "user", "content": "Hi"}], model="openai/gpt-4o-mini", max_tokens=5)
		self.assertEqual(caught.exception.status_code, 429)

	def test_an_unknown_price_is_not_zero(self):
		response, _ = self.call("chat", [{"role": "user", "content": "Hi"}], model="custom/x", max_tokens=5, cost=None)
		self.assertIsNone(response.raw_response["cost_usd"])
		self.assertEqual(LiteLLMProvider().fetch_models(), [])  # models are Flow Models, not discovered here
