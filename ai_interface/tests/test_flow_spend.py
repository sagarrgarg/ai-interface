"""Frappe Flow runs under AI Interface's caps, and their cost lands once in the AI Call Log (services/flow_spend)."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ai_interface.services import budget, flow_spend

RUN = "_T-FLOW-RUN-1"


def run(status="Completed", usage=None, session=None):
	return frappe._dict(name=RUN, session=session, status=status, owner="Administrator", usage=json.dumps(usage) if usage else None)


class TestFlowSpend(FrappeTestCase):
	def tearDown(self):
		frappe.db.delete("AI Call Log", {"reference_doctype": "Flow Run", "reference_name": RUN})
		frappe.db.commit()

	def logs(self):
		return frappe.get_all("AI Call Log", {"reference_doctype": "Flow Run", "reference_name": RUN},
							  ["status", "cost", "currency", "base_cost", "input_tokens", "output_tokens", "calling_app", "user"])  # fmt: skip

	def test_a_finished_run_is_costed_once_and_updated_in_place(self):
		flow_spend.record(run(usage={"input_tokens": 10, "output_tokens": 5, "cost": 0.5}))
		flow_spend.record(run(usage={"input_tokens": 30, "output_tokens": 9, "cost": 0.75}))  # resumed, usage grew
		(log,) = self.logs()
		self.assertEqual((log.status, log.currency, log.input_tokens, log.output_tokens), ("Completed", "USD", 30, 9))
		self.assertAlmostEqual(log.cost, 0.75, places=6)
		self.assertEqual((log.calling_app, log.user), ("flow:desk", "Administrator"))
		self.assertGreater(log.base_cost, 0)

	def test_a_running_or_unpriced_run_is_not_logged(self):
		flow_spend.record(run(status="Running", usage={"input_tokens": 1, "cost": 0.1}))
		flow_spend.record(run(usage=None))
		self.assertEqual(self.logs(), [])

	def test_a_failed_run_is_logged_as_failed(self):
		flow_spend.record(run(status="Failed", usage={"input_tokens": 3, "output_tokens": 0, "cost": 0.01}))
		self.assertEqual(self.logs()[0].status, "Failed")

	def test_a_run_is_refused_when_a_blocking_cap_is_reached(self):
		with patch.object(budget, "check", side_effect=budget.BudgetExceeded("cap reached")) as check:
			self.assertRaises(budget.BudgetExceeded, flow_spend.before_run, run(status="Running"))
		self.assertEqual(check.call_args.kwargs["calling_app"], "flow:desk")
		self.assertEqual(check.call_args.kwargs["user"], "Administrator")

	def test_flow_runs_are_hooked(self):
		hooks = frappe.get_hooks("doc_events").get("Flow Run", {})
		self.assertIn("ai_interface.services.flow_spend.before_run", hooks.get("before_insert", []))
		self.assertIn("ai_interface.services.flow_spend.record", hooks.get("on_update", []))


class TestFlowMessagePurge(FrappeTestCase):
	"""Opt-in (AI Settings: Also empty Frappe Flow messages): Flow's chat text past the payload retention is emptied."""

	def message(self, days_old):
		doc = frappe.get_doc({"doctype": "Flow Session Message", "role": "user", "content": "_T secret text", "seq": 1,
							  "parent": "_T-SESSION", "parenttype": "Flow Session", "parentfield": "messages"})  # fmt: skip
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
		frappe.db.set_value("Flow Session Message", doc.name, "creation", frappe.utils.add_days(frappe.utils.now_datetime(), -days_old), update_modified=False)
		return doc.name

	def tearDown(self):
		frappe.db.delete("Flow Session Message", {"parent": "_T-SESSION"})
		frappe.db.set_single_value("AI Settings", {"purge_flow_messages": 0})
		frappe.db.commit()

	def test_old_flow_text_is_emptied_only_when_opted_in(self):
		from ai_interface.services import privacy

		frappe.db.set_single_value("AI Settings", {"payload_retention_days": 30, "purge_flow_messages": 0})
		old, fresh = self.message(40), self.message(2)
		privacy.purge_payloads()
		self.assertEqual(frappe.db.get_value("Flow Session Message", old, "content"), "_T secret text", "not opted in")
		frappe.db.set_single_value("AI Settings", "purge_flow_messages", 1)
		privacy.purge_payloads()
		self.assertEqual(frappe.db.get_value("Flow Session Message", old, "content"), "")
		self.assertEqual(frappe.db.get_value("Flow Session Message", fresh, "content"), "_T secret text")
