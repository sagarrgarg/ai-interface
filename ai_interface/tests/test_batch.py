"""Batches (2026-12-14, on Frappe Flow): submit makes one queued log per request and a background job answers them
on the chosen Flow Model; answers land on the right rows, JSON is checked, the callback runs once, a cancelled batch
stops, a batch whose job never finished is failed after the stale hours. The job is run inline; the vendor is a
scripted adapter that answers by the request's prompt."""

from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from ai_interface.providers.base import ProviderRefusal, ProviderResponse
from ai_interface.services import batch
from ai_interface.tests.test_chat import ScriptedAdapter
from ai_interface.tests.utils import PREFIX, cleanup, make_provider, make_provider_type

APP = f"{PREFIX}batch"
P_BATCH = f"{PREFIX} Batch Model"
SCHEMA = {"type": "object", "properties": {"fit": {"type": "integer"}}, "required": ["fit"]}


class ByPrompt(ScriptedAdapter):
	"""Answers each request by its prompt (a response, or an exception to raise)."""

	answers: ClassVar[dict] = {}

	def complete(self, request, credential="", auth_type="API Key", api_base_url="", timeout=120):
		item = ByPrompt.answers[request.messages[-1]["content"]]
		if isinstance(item, Exception):
			raise item
		return item


def reply(text, cost=0.002):
	return ProviderResponse(content=text, input_tokens=1000, output_tokens=100, model="m-1", stop_reason="end_turn",
							raw_response={"cost_usd": cost})  # fmt: skip


DONE = []


def on_done(name):
	DONE.append(name)


class TestBatch(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cleanup()
		make_provider(P_BATCH, models=[{"model_id": "m-1"}])
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		cleanup()
		super().tearDownClass()

	def setUp(self):
		make_provider_type(adapter_path="ai_interface.tests.test_batch.ByPrompt")
		DONE.clear()
		ByPrompt.answers = {"profile A": reply('{"fit": 80}'), "profile B": reply("not json"),
							"profile C": ProviderRefusal("declined"), "profile D": reply('{"fit": 10}')}  # fmt: skip

	def submit(self, run=True):
		requests = [{"key": "lead-1", "prompt": "profile A", "reference_doctype": "User", "reference_name": "Administrator"},
					{"key": "lead-2", "prompt": "profile B"}, {"key": "lead-3", "prompt": "profile C"},
					{"key": "lead-4", "prompt": "profile D"}]  # fmt: skip
		jobs = []
		with patch("frappe.enqueue", side_effect=lambda method, **kw: jobs.append(kw)):
			name = batch.submit(requests, system=[{"text": "You research buyers.", "cache": True}], output_schema=SCHEMA,
								calling_app=APP, action="profile_company", provider=P_BATCH,
								on_complete="ai_interface.tests.test_batch.on_done", budget_scope="Excom Agent:QA")  # fmt: skip
		self.assertEqual(len(jobs), 1)
		if run:
			job = {k: v for k, v in jobs[0].items() if k not in ("queue", "timeout", "enqueue_after_commit")}
			batch.run(**job)
		return name, jobs[0]

	def test_a_batch_from_submission_to_callback(self):
		name, job = self.submit(run=False)
		doc = frappe.get_doc("AI Batch", name)
		self.assertEqual((doc.status, doc.total, doc.model), ("Submitted", 4, P_BATCH))
		self.assertEqual(job["items"][0]["system"], [{"text": "You research buyers.", "cache": True}])
		logs = frappe.get_all("AI Call Log", {"batch": name}, ["status", "budget_scope"])
		self.assertEqual({(l.status, l.budget_scope) for l in logs}, {("Queued", "Excom Agent:QA")})
		self.assertEqual(batch.poll(name), "Submitted", "the job has not run yet")

		batch.run(**{k: v for k, v in job.items() if k not in ("queue", "timeout", "enqueue_after_commit")})
		doc.reload()
		self.assertEqual((doc.status, doc.succeeded, doc.failed), ("Ended", 2, 2))
		self.assertEqual(DONE, [name])
		by_key = {r.key: r for r in batch.results(name)}
		self.assertEqual(by_key["lead-1"].data, {"fit": 80})
		self.assertEqual(by_key["lead-1"].reference_name, "Administrator")
		self.assertEqual(by_key["lead-2"].status, "Failed")  # not valid for the schema
		self.assertEqual(frappe.db.get_value("AI Call Log", by_key["lead-3"].log, "error_type"), "Refused")
		self.assertAlmostEqual(frappe.db.get_value("AI Call Log", by_key["lead-1"].log, "cost"), 0.002, places=6)
		self.assertAlmostEqual(doc.base_cost, 0.006, places=6, msg="the three answered requests (an invalid answer is billed too)")

	def test_cancel_stops_the_job(self):
		name, job = self.submit(run=False)
		self.assertEqual(batch.cancel(name), "Cancelled")
		batch.run(**{k: v for k, v in job.items() if k not in ("queue", "timeout", "enqueue_after_commit")})
		self.assertEqual(frappe.db.get_value("AI Batch", name, "status"), "Cancelled")
		self.assertEqual(DONE, [])

	def test_a_batch_whose_job_never_finished_is_failed(self):
		name, _job = self.submit(run=False)
		frappe.db.set_value("AI Batch", name, "submitted_on", add_to_date(now_datetime(), hours=-(batch.STALE_HOURS + 1)))
		self.assertEqual(batch.poll(name), "Failed")
		self.assertTrue(all(r.status == "Failed" for r in batch.results(name)))
