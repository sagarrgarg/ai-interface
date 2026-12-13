"""The adapter every call goes through (2026-12-14, AI Interface on Frappe Flow).

Every model is a Frappe Flow Model and every one is served by the LiteLLM adapter (providers/litellm_provider.py),
whatever its vendor. A test may put a scripted adapter in its place with `frappe.flags.ai_interface_adapter` (a dotted
path to a BaseProvider subclass), so routing, fallback, budgets, logging and cost run for real and only the vendor is
fake. The Claude subscription adapter (claude_code_provider.py) is kept in the repo but not used.
"""

import frappe

from ai_interface.providers.base import BaseProvider


def adapter() -> BaseProvider:
	"""The adapter for any Flow Model: LiteLLM, or a test's scripted one."""
	path = frappe.flags.get("ai_interface_adapter")
	if path:
		return frappe.get_attr(path)()
	from ai_interface.providers.litellm_provider import LiteLLMProvider

	return LiteLLMProvider()
