"""Apps' ai_tools reach Frappe Flow agents through three generic Flow tools (ai_interface/flow_tools.py)."""

from unittest.mock import patch

import frappe
from frappe.flow import ToolContext
from frappe.tests.utils import FrappeTestCase

from ai_interface import flow_tools

CTX = ToolContext(session_id="test", agent="test", user="Administrator")
HOOKS = {"_t.lookup": "ai_interface.tests.test_flow_tools.lookup_spec",
		 "_t.update": "ai_interface.tests.test_flow_tools.update_spec",
		 "_t.secret": "ai_interface.tests.test_flow_tools.secret_spec"}  # fmt: skip


def lookup_spec():
	return {"name": "_t.lookup", "tier": "read", "description": "Look a thing up",
			"input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
			"run": lambda inp, ctx: f"found {inp.get('q')} for {ctx.user}"}  # fmt: skip


def update_spec():
	return {"name": "_t.update", "tier": "write", "description": "Change a thing", "run": lambda inp, ctx: "changed"}


def secret_spec():
	return {"name": "_t.secret", "tier": "read", "permitted": lambda user: False, "run": lambda inp, ctx: "secret"}


class TestFlowTools(FrappeTestCase):
	def setUp(self):
		patcher = patch("ai_interface.services.chat.registered_tools", return_value=HOOKS)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_the_list_shows_what_this_user_may_use(self):
		listed = {t["name"]: t for t in flow_tools.app_tools(ctx=CTX)}
		self.assertEqual(set(listed), {"_t.lookup", "_t.update"}, "a tool the user may not use is not listed")
		self.assertEqual((listed["_t.lookup"]["tier"], listed["_t.update"]["tier"]), ("read", "write"))
		self.assertIn("q", listed["_t.lookup"]["input"]["properties"])

	def test_a_read_tool_runs_as_the_user(self):
		self.assertEqual(flow_tools.read_app_tool(name="_t.lookup", arguments={"q": "x"}, ctx=CTX), "found x for Administrator")

	def test_a_tool_that_changes_things_needs_the_confirmed_tool(self):
		self.assertRaises(frappe.ValidationError, flow_tools.read_app_tool, name="_t.update", ctx=CTX)
		self.assertEqual(flow_tools.act_app_tool(name="_t.update", arguments={}, ctx=CTX), "changed")
		self.assertTrue(flow_tools.act_app_tool.requires_confirmation)
		self.assertFalse(flow_tools.read_app_tool.requires_confirmation)

	def test_unknown_and_forbidden_tools_are_refused(self):
		self.assertRaises(frappe.ValidationError, flow_tools.read_app_tool, name="nope", ctx=CTX)
		self.assertRaises(frappe.PermissionError, flow_tools.read_app_tool, name="_t.secret", ctx=CTX)

	def test_the_tools_are_registered_with_flow(self):
		self.assertTrue({"ai_interface.flow_tools.app_tools", "ai_interface.flow_tools.read_app_tool",
						 "ai_interface.flow_tools.act_app_tool"} <= set(frappe.get_hooks("flow_tools")))  # fmt: skip
