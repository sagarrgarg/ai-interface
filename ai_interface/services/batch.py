"""Batches: many requests at once, answered in the background (2026-12-14, AI Interface on Frappe Flow).

For work nobody is waiting on: overnight research, first drafts for tomorrow, summaries,
evaluations. Not for replies to customers.

    from ai_interface.services import batch

    name = batch.submit(
        [{"key": lead.name, "prompt": text_for(lead), "reference_doctype": "Lead", "reference_name": lead.name}
         for lead in leads],
        system=[{"text": PERSONA, "cache": True}],
        output_schema=PROFILE_SCHEMA,
        calling_app="excom",
        action="profile_company",
        on_complete="excom.excom_ai.engine.night.batch_done",
    )

    # later, in on_complete(batch_name) or anywhere:
    for item in batch.results(name):
        item.key, item.status, item.data, item.text, item.error, item.log

How it works:
- Budget check and routing as for any call; the first Flow Model of the chain serves the whole batch (no fallback
  mid-batch).
- One AI Call Log per request (status Queued, `batch`, `batch_key`).
- A background job (long queue) answers the requests one by one through LiteLLM on that model; each log gets its
  answer, tokens and cost (LiteLLM's price); JSON answers are checked against the batch's schema. Then `on_complete` is
  called and the user gets an `ai_batch_complete` realtime event. (Vendor batch APIs and their discount are not used:
  every vendor is reached through LiteLLM, one request at a time.)
- `poll_open_batches` (every 5 minutes) only marks a batch failed when its job never finished within the stale hours.

Answers are stored even when logging is off, because they are the result the caller is waiting
for. Once `on_complete` has run, the logging, redaction and retention rules apply to them as to
any log. Without `on_complete`, read them with `results()` before the retention period ends.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime

from ai_interface.providers.base import CompletionRequest, ProviderRefusal
from ai_interface.providers.litellm_provider import LiteLLMProvider
from ai_interface.services import ai_client, budget, flow_models, privacy, router
from ai_interface.services.chat import _parse_json, _system_blocks

STALE_HOURS = 30


def submit(
	requests: list[dict],
	*,
	calling_app: str,
	action: str | None = None,
	system=None,
	output_schema: dict | None = None,
	effort: str | None = None,
	cache_ttl: str = "5m",
	provider: str | None = None,
	model: str | None = None,
	needs: list | None = None,
	function_type: str = "Generation",
	max_tokens: int | None = None,
	budget_scope: str | None = None,
	budget_caps: dict | None = None,
	on_complete: str | None = None,
	user: str | None = None,
) -> str:
	"""Submit requests as one batch, answered by a background job; returns the AI Batch name.

	Each request: {"key", "prompt" or "messages", optional "system" (replaces the shared one),
	"reference_doctype", "reference_name"}. `key` is the caller's own id for the request.
	"""
	if not requests:
		frappe.throw(_("A batch needs at least one request."))
	settings = frappe.get_single("AI Settings")
	user = user or frappe.session.user
	shared_system = _system_blocks(system)
	budget.check(settings, calling_app, user, scope=budget_scope, caps=budget_caps)

	sample = "\n".join(
		[b["text"] for b in shared_system]
		+ [r.get("prompt") or json.dumps(r.get("messages"), default=str) for r in requests[:1]]
	)
	chain = router.build_chain(settings, provider=provider, model=model, template=None, function_type=function_type,
							   calling_app=calling_app, needs=list(needs or []), prompt=sample)  # fmt: skip
	step = chain[0]
	target = flow_models.target(step["model"])

	doc = frappe.get_doc(
		{
			"doctype": "AI Batch",
			"status": "Submitted",
			"calling_app": calling_app,
			"action": action,
			"budget_scope": budget_scope,
			"provider": step["provider"],
			"model": step["model"],
			"user": user,
			"total": len(requests),
			"output_schema": json.dumps(output_schema) if output_schema else None,
			"on_complete": on_complete,
			"submitted_on": now_datetime(),
		}
	).insert(ignore_permissions=True)

	items, max_tokens = [], int(max_tokens or settings.max_output_tokens or 16000)
	base_currency = ai_client._base_currency(settings)
	for r in requests:
		messages = r.get("messages") or [{"role": "user", "content": r.get("prompt") or ""}]
		blocks = _system_blocks(r["system"]) if r.get("system") else shared_system
		log = ai_client._create_call_log(
			settings,
			status="Queued",
			function_type=function_type,
			calling_app=calling_app,
			provider=step["provider"],
			model=step["model"],
			user=user,
			is_sync=0,
			reference_doctype=r.get("reference_doctype"),
			reference_name=r.get("reference_name"),
			module=ai_client._module_for_doctype(r["reference_doctype"]) if r.get("reference_doctype") else None,
			action=action,
			budget_scope=budget_scope,
			batch=doc.name,
			batch_key=str(r.get("key") or ""),
			input_text="\n\n".join([b["text"] for b in blocks] + [json.dumps(messages, default=str)]),
			currency=target.currency,
			base_currency=base_currency,
		)
		items.append({"log": log.name, "messages": messages, "system": blocks})

	frappe.enqueue("ai_interface.services.batch.run", queue="long", timeout=STALE_HOURS * 3600, batch=doc.name,
				   items=items, max_tokens=max_tokens, effort=effort, cache_ttl=cache_ttl,
				   enqueue_after_commit=True)  # fmt: skip
	frappe.db.commit()
	return doc.name


def run(batch: str, items: list[dict], max_tokens: int, effort: str | None = None, cache_ttl: str = "5m"):
	"""The background job: answer each request of the batch on its Flow Model, store it, then call back."""
	doc = frappe.get_doc("AI Batch", batch)
	if doc.status != "Submitted":
		return
	settings = frappe.get_single("AI Settings")
	target = flow_models.target(doc.model)
	credential, auth_type = target.get_credential()
	adapter = LiteLLMProvider()
	schema = json.loads(doc.output_schema) if doc.output_schema else None
	rate = ai_client._exchange_rate(target, ai_client._base_currency())
	ok = failed = 0
	total_cost = 0.0
	for item in items:
		if frappe.db.get_value("AI Batch", batch, "status") != "Submitted":
			break  # cancelled meanwhile
		request = CompletionRequest(messages=item["messages"], model=target.model_id, max_tokens=max_tokens,
									system=item["system"], output_schema=schema, effort=effort, cache_ttl=cache_ttl)  # fmt: skip
		try:
			outcome = adapter.complete(request, credential=credential, auth_type=auth_type,
									   api_base_url=target.api_base_url, timeout=settings.api_call_timeout or 120)  # fmt: skip
		except Exception as e:
			failed += 1
			frappe.db.set_value("AI Call Log", item["log"], {
				"status": "Failed",
				"error_type": "Refused" if isinstance(e, ProviderRefusal) else ai_client._classify_error(e),
				"error_message": str(e)[:2000],
			}, update_modified=False)  # fmt: skip
			frappe.db.commit()
			continue
		cost = ai_client._cost(outcome)
		problem = _parse_json(outcome.content, schema)[1] if schema else None
		values = {
			"status": "Failed" if problem else "Completed",
			"model": doc.model,
			"output_text": outcome.content,  # delivered to the caller first; policy applies after
			"input_tokens": outcome.input_tokens,
			"output_tokens": outcome.output_tokens,
			"cache_read_tokens": outcome.cache_read_tokens,
			"cache_write_tokens": outcome.cache_write_tokens,
			"stop_reason": outcome.stop_reason,
			"cost": cost,
			"currency": target.currency,
			"exchange_rate": rate,
			"base_cost": cost * rate,
		}
		if problem:
			values.update({"error_type": "Invalid Response", "error_message": f"Not valid for the schema: {problem}"})
			failed += 1
		else:
			ok += 1
		total_cost += cost * rate
		frappe.db.set_value("AI Call Log", item["log"], values, update_modified=False)
		frappe.db.commit()
	_finish(doc, ok, failed, total_cost)


def _finish(doc, ok: int, failed: int, total_cost: float):
	if frappe.db.get_value("AI Batch", doc.name, "status") != "Submitted":
		return
	doc.db_set({"status": "Ended", "succeeded": ok, "failed": failed, "ended_on": now_datetime(), "base_cost": total_cost})
	frappe.db.commit()
	if doc.on_complete:
		try:
			frappe.get_attr(doc.on_complete)(doc.name)
			_apply_policy(doc)  # delivered: from now on the usual logging rules apply
		except Exception:
			frappe.log_error(title=f"AI batch callback failed: {doc.on_complete}", message=frappe.get_traceback())
	frappe.publish_realtime("ai_batch_complete", {"batch": doc.name, "succeeded": ok, "failed": failed}, user=doc.user)
	frappe.db.commit()


def poll_open_batches():
	"""Scheduled: a batch whose job never finished within the stale hours is marked failed."""
	for name in frappe.get_all("AI Batch", {"status": "Submitted"}, pluck="name"):
		poll(name)


def poll(name: str) -> str:
	"""The batch's status; a batch still open after the stale hours is marked failed."""
	doc = frappe.get_doc("AI Batch", name)
	if doc.status != "Submitted":
		return doc.status
	doc.db_set("last_polled_on", now_datetime())
	if doc.submitted_on and now_datetime() > add_to_date(doc.submitted_on, hours=STALE_HOURS):
		_fail(doc, _("No result after {0} hours.").format(STALE_HOURS))
		return "Failed"
	frappe.db.commit()
	return "Submitted"


def results(name: str) -> list[frappe._dict]:
	"""Every request of a batch: key, status, text, data (parsed JSON), error, log, reference."""
	doc = frappe.get_doc("AI Batch", name)
	schema = json.loads(doc.output_schema) if doc.output_schema else None
	out = []
	for row in frappe.get_all(
		"AI Call Log",
		{"batch": name},
		[
			"name",
			"batch_key",
			"status",
			"output_text",
			"error_message",
			"reference_doctype",
			"reference_name",
		],
		order_by="creation asc",
	):
		data = _parse_json(row.output_text, schema)[0] if schema and row.status == "Completed" else None
		out.append(
			frappe._dict(
				key=row.batch_key,
				status=row.status,
				text=row.output_text,
				data=data,
				error=row.error_message,
				log=row.name,
				reference_doctype=row.reference_doctype,
				reference_name=row.reference_name,
			)
		)
	return out


@frappe.whitelist()
def cancel(name: str):
	frappe.only_for(("System Manager", "AI Manager"))
	doc = frappe.get_doc("AI Batch", name)
	if doc.status != "Submitted":
		return doc.status
	# the job stops before its next request once the batch is no longer Submitted
	_fail(doc, _("Cancelled by {0}").format(frappe.session.user), status="Cancelled")
	return "Cancelled"


def _fail(doc, message: str, logs: list | None = None, status: str = "Failed"):
	logs = (
		logs
		if logs is not None
		else frappe.get_all("AI Call Log", {"batch": doc.name, "status": "Queued"}, pluck="name")
	)
	for log in logs:
		frappe.db.set_value(
			"AI Call Log",
			log,
			{"status": "Failed", "error_type": "Provider Error", "error_message": message},
			update_modified=False,
		)
	doc.db_set({"status": status, "error": message, "failed": len(logs), "ended_on": now_datetime()})
	frappe.db.commit()


def _apply_policy(doc):
	"""After delivery, the stored answers follow the usual logging rules."""
	settings = frappe.get_cached_doc("AI Settings")
	if not settings.enable_logging:
		frappe.db.sql("UPDATE `tabAI Call Log` SET output_text = '' WHERE batch = %s", doc.name)
	elif privacy.policy(doc.calling_app, settings).redact:
		for name, text in frappe.db.sql(
			"SELECT name, output_text FROM `tabAI Call Log` WHERE batch = %s", doc.name
		):
			frappe.db.set_value(
				"AI Call Log", name, "output_text", privacy.redact(text), update_modified=False
			)


@frappe.whitelist()
def check_now(name: str) -> str:
	"""The batch form's button: poll this batch at once instead of waiting for the scheduler."""
	frappe.only_for(("System Manager", "AI Manager"))
	return poll(name)
