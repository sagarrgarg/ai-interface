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
- [ ] 6. IN PROGRESS: patches/v2_0/move_providers_to_flow.py WRITTEN (uncommitted; list it under [pre_model_sync] in
      patches.txt; remove from patches.txt + delete files: create_default_provider_types, create_default_providers,
      sarvam_chat_path_v1, assistant_defaults, health_check_defaults). Then delete doctype folders ai_provider,
      ai_provider_model, ai_provider_type, ai_chat_conversation, ai_chat_message; api/assistant.py; public/js/assistant.js,
      public/css/assistant.css; hooks.py app_include_js/css, has_permission + permission_query for AI Chat Conversation,
      scheduler clear_old_conversations; providers/anthropic_provider.py; AI Settings fields enable_assistant,
      assistant_show_query (keep assistant_max_doctypes / assistant_denied_doctypes: query_engine reads them);
      claude_code_provider.py header "disabled; to bring back: …". Migrate frappe.localhost, run suite. Remove AI Provider, AI Provider Model, AI Provider Type, AI Chat Conversation, AI Chat Message,
      `api/assistant.py`, `providers/anthropic_provider.py`, `providers/openai_compatible.py`, the provider resolver;
      keep `providers/claude_code_provider.py` disabled (header: how to turn it back on). Migration patch (AI Provider
      with key → Flow Provider / Models; Claude Code listed as not migrated). Dashboard on the call log's vendor/model.
- [ ] 7. excom: test helpers (Flow Model fixture, scripted LiteLLM) and references to removed doctypes.
- [ ] 8. Full suites ai_interface + excom on frappe.localhost; CLAUDE.md + handbook architecture updated; commit both
      repos (not pushed until the owner says).
