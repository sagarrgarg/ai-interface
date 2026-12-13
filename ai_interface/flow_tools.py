"""Apps' AI tools (the `ai_tools` hook) for Frappe Flow's agents (2026-12-14).

Flow calls a tool back by its import path, and an `ai_tools` entry is a spec built at run time (a dict with a `run`
callable), so they reach Flow through three generic tools instead of one each: `app_tools` lists what this user may
use, `read_app_tool` runs a read tool, `act_app_tool` runs any other tier and Flow asks the person first. Each runs as
the session's user and keeps the tool's own `permitted` check.
"""

import json

import frappe
from frappe import _
from frappe.flow import ToolContext, tool

from ai_interface.services import chat

LIMIT = 20000  # characters of a tool's answer handed back, as chat.run does


def _spec(name: str) -> dict:
	hooks = chat.registered_tools()
	if name not in hooks:
		frappe.throw(_("No app offers an AI tool named {0}. Call app_tools for the list.").format(name))
	spec = frappe.get_attr(hooks[name])()
	permitted = spec.get("permitted")
	if callable(permitted) and not permitted(frappe.session.user):
		frappe.throw(_("{0} may not use the AI tool {1}").format(frappe.session.user, name), frappe.PermissionError)
	return spec


def _run(spec: dict, arguments: dict | None) -> str:
	result = spec["run"](arguments or {}, frappe._dict(user=frappe.session.user, calling_app="flow", action=spec["name"]))
	return (result if isinstance(result, str) else json.dumps(result, default=str))[:LIMIT]


@tool(display_template="Looking at the tools apps offer")
def app_tools(*, ctx: ToolContext) -> list:
	"""The tools other apps on this site offer AI: name, tier (read, or one that changes something), description and
	the input each takes. Run a read tool with read_app_tool and any other with act_app_tool."""
	out = []
	for name in sorted(chat.registered_tools()):
		try:
			spec = _spec(name)
		except Exception:
			continue  # not this user's, or broken: not offered
		out.append({"name": name, "tier": spec.get("tier", "read"), "description": spec.get("description", ""),
					"input": spec.get("input_schema") or {"type": "object", "properties": {}}})  # fmt: skip
	return out


@tool(display_template="Using an app's read tool")
def read_app_tool(name: str, arguments: dict | None = None, *, ctx: ToolContext) -> str:
	"""Run an app's read tool (tier read) from app_tools with its input as arguments; returns its answer."""
	spec = _spec(name)
	if spec.get("tier", "read") != "read":
		frappe.throw(_("{0} changes something: use act_app_tool, which asks the person first.").format(name))
	return _run(spec, arguments)


@tool(requires_confirmation=True, display_template="Using an app's tool that changes something")
def act_app_tool(name: str, arguments: dict | None = None, *, ctx: ToolContext) -> str:
	"""Run an app's tool that changes something (any tier) from app_tools with its input as arguments, once the person
	has approved; returns its answer."""
	return _run(_spec(name), arguments)
