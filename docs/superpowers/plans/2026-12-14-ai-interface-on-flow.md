# AI Interface on Frappe Flow — plan (2026-12-14)

Spec: docs/superpowers/specs/2026-12-14-ai-interface-on-flow-design.md. Bench: Frappe 16.65 (Flow), LiteLLM 1.103.2.
Test site: frappe.localhost (only site with ai_interface + excom); set `allow_tests` true only while testing, then back
to false (edit sites/frappe.localhost/site_config.json). Redis 13000 / 11000 must be running (no `bench start`).
Executor: the coordinator alone (owner: "continue without sub agents").

Shape: the routing chain stays (caller → template → routing rules → AI Settings, capability filter, fallbacks), but
each entry is a **Flow Model** (`{"provider": <vendor>, "model": <Flow Model name>}`); one adapter
`providers/litellm_provider.py` serves every entry with `litellm.completion` on `frappe.flow.lib.model.model_config()`
+ `litellm_route()`; capabilities from `litellm.supports_vision / supports_function_calling / get_model_info`
(unknown → allowed); cost from `litellm.completion_cost` (USD), base cost converted as today.

## Steps (commit after each, tests green)

- [x] 1. (8be21ad) `providers/litellm_provider.py` (chat, vision, complete: system blocks, JSON schema, tools, cache hints) +
      `services/flow_models.py` (target(model) → credentials, vendor, capabilities, cost) with tests (litellm mocked).
- [x] 2. (61e531d) Router on Flow Models: AI Settings `default_model` / `vision_model` / `small_model` (Link Flow Model); AI
      Routing Rule `model` → Link Flow Model (provider field removed); AI Prompt Template `model_override` → Link Flow
      Model (provider_override removed). Tests: test_router rewritten on Flow Models.
- [x] 3. (4aaba15, a582629) services and tests on Flow Models — ai_suite 73 OK on frappe.localhost. Order from here:
      6 → 7 → 4 → 5 → 8.
- [ ] 4. Budgets on Flow Runs (`doc_events` "Flow Run": before_insert refuse over cap; on_update record cost);
      privacy opt-in purge of Flow Session Message text.
- [ ] 5. `ai_tools` hook → Flow tools adapter (`flow_tools` entries generated for each app tool).
- [x] 6. Done: AI Provider / Provider Model / Provider Type / Chat Conversation / Chat Message doctypes, the desk
      assistant (api, js, css, rate_limit), anthropic adapter and 5 seeding patches removed; patches/v2_0/
      move_providers_to_flow (pre_model_sync) moves keyed providers' enabled models to Flow and logs what it did not
      move; Frappe's orphan removal drops the DocType records, tables stay. claude_code_provider kept, disabled, with a
      header on bringing it back. frappe.localhost migrated; suite 61 OK. No unit test for the patch (old tables only
      on old sites) — verified on frappe.localhost's real old data. NEXT: 7 (excom), then 4, 5, 8.
- [ ] 7. IN PROGRESS (excom, uncommitted): setup_guide/_provider + test-run, excom_ads/connections, builder/brief.ai_ready
      now read AI Settings.default_model + Flow Model/Provider. Frappe 16.65 refuses new users on `.invalid`: excom
      service_user.DOMAIN -> "ai-agents.example", DOMAINS keeps old ".invalid", LIKE "%@ai-agents.%" used in
      needs_you.py + mail.py; test_ai_records asserts .example. excom_ai modules: 20 OK; FAILING (check if caused by
      us): test_templates.test_the_code_checks ("a real customer" — data?), test_voice
      test_a_turn_that_outlives_the_call_does_not_bring_it_back, test_writer FIXED (excom 2bd: cleanup order, ERPNext 16.63). excom committed 5263d54 + b529fb0 (writer fix).
      OPEN, not AI (AI mocked / no AI in path): test_templates.test_the_code_checks ("a real customer": _real_values
      finds the customer in console but check_body returns [] inside the test — look for a patch in the test class);
      test_voice.test_a_turn_that_outlives_the_call_does_not_bring_it_back (runner.ai patched; DoesNotExistError no
      longer raised after the call ended — Frappe 16.65 cache?). NEXT: excom/excom/tests (test_core_flows: AI
      Provider refs), then steps 4, 5, 8; allow_tests back to False on frappe.localhost at the end. Then excom/excom/tests (test_core_flows uses AI Provider).
- [ ] 7. excom: test helpers (Flow Model fixture, scripted LiteLLM) and references to removed doctypes.
- [ ] 8. Full suites ai_interface + excom on frappe.localhost; CLAUDE.md + handbook architecture updated; commit both
      repos (not pushed until the owner says).

## Status 2026-12-14 (all steps done)

- 4 done (d7ed1ea): services/flow_spend (caps before a Flow Run, cost to AI Call Log), opt-in Flow chat purge.
- 5 done (6b3eeca): flow_tools.py — app_tools / read_app_tool / act_app_tool (confirmed); Flow synced them.
- 7 done: excom 5263d54, b529fb0, 1f5ff7d, 23d185b. excom_ai 23/23 modules OK; thread suites OK with a temporary
  WhatsApp seed (removed after). Full excom run: only the known baseline left (test_ads_bills 22, test_role_tiers 2,
  test_auto_ack 1).
- 8 done: ai_interface 72/72 on frappe.localhost; CLAUDE.md rewritten for Flow; allow_tests back to false.
