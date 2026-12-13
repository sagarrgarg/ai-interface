"""Frappe Flow runs under AI Interface's spend caps (2026-12-14).

Every Flow Run (Flow's desk launcher, an app's agent, a trigger) is refused before it starts when a cap that blocks is
reached (AI Settings: global, per app, per user; the app is "flow:<app of the agent>"), and its cost, as Flow reports
it in the run's usage (USD, priced by LiteLLM), is written once to the AI Call Log, updated in place when a paused run
goes on. So every budget, total and dashboard counts Flow's spend with the rest. No prompt or answer text is copied:
Flow keeps its own messages.
"""

import json

import frappe
from frappe.utils import cint, flt

from ai_interface.services import budget

FINISHED = {"Completed": "Completed", "Failed": "Failed", "Denied": "Failed"}


def _app(run) -> str:
	agent = frappe.db.get_value("Flow Session", run.session, "agent") if run.get("session") else None
	return f"flow:{(agent or '').partition('/')[0] if agent and '/' in agent else (agent or 'desk')}"


def before_run(run, method=None):
	"""doc_events Flow Run before_insert: refuse the run when a blocking cap is reached."""
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	budget.check(frappe.get_single("AI Settings"), calling_app=_app(run), user=run.get("owner") or frappe.session.user)


def record(run, method=None):
	"""doc_events Flow Run on_update: the finished run's tokens and cost on one AI Call Log row."""
	status = FINISHED.get(run.get("status"))
	usage = run.get("usage")
	if isinstance(usage, str):
		try:
			usage = json.loads(usage)
		except ValueError:
			usage = None
	if not status or not usage:
		return
	from ai_interface.services.ai_client import _base_currency, _exchange_rate

	base = _base_currency()
	rate = _exchange_rate(frappe._dict(currency="USD", exchange_rate=0), base)
	cost = flt(usage.get("cost"))
	model = frappe.db.get_value("Flow Session", run.session, "model") if run.get("session") else None
	values = {"status": status, "function_type": "Generation", "action": "flow_run", "calling_app": _app(run),
			  "provider": "flow", "model": model or "", "user": run.get("owner") or frappe.session.user,
			  "input_tokens": cint(usage.get("input_tokens")), "output_tokens": cint(usage.get("output_tokens")),
			  "cache_read_tokens": cint(usage.get("cache_read_tokens")), "currency": "USD", "cost": cost,
			  "base_currency": base, "exchange_rate": rate, "base_cost": cost * rate}  # fmt: skip
	name = frappe.db.get_value("AI Call Log", {"reference_doctype": "Flow Run", "reference_name": run.name}, "name")
	if name:
		frappe.db.set_value("AI Call Log", name, values, update_modified=False)
		return
	log = frappe.new_doc("AI Call Log")
	log.update({**values, "reference_doctype": "Flow Run", "reference_name": run.name})
	log.flags.ignore_links = True
	log.insert(ignore_permissions=True)
