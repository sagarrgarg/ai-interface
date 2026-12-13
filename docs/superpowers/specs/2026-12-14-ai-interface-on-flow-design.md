# AI Interface on Frappe Flow — design (2026-12-14)

Owner: "I want as much redundant components reduced as possible, but still giving apps all features access even
Vision, I will like Frappe to have the upperhand." Decisions: upgrade the bench to Frappe v16.65 (Flow); providers by
API key through Flow, the Claude subscription (Claude Code) code kept in the repo but switched off ("commented for
future purposes"); prompt templates and evals kept (coordinator's call: excom uses templates, evals guard answers
when a model is swapped). Supersedes the provider / routing / site-assistant parts of docs/ai_interface_handbook.md.

## What Frappe Flow already gives (v16.65, `frappe/flow`, harness `frappe-flow` 0.1.30, LiteLLM 1.103.2)

Flow Provider (11 vendors + OpenAI-compatible + LiteLLM proxy; API key), Flow Model (model id, key, base, roles),
agents (`flow_agents` hook, `frappe.flow.Agent`), tools (`@tool`, `flow_tools` hook, confirmation, background), skills
(`<app>/skills/<name>/SKILL.md`), sub-agents, memory, knowledge bases (RAG), triggers (schedule / doc events),
approvals, sessions and messages, Flow Run (tool calls, usage, feedback), the chat page `/flow`, and the launcher panel
on Desk and on every app-screen route (`add_to_apps_screen`) with `window.flow.open({session})` and
`api.create_session(agent=…)`. `frappe.flow.lib.model.model_config(model)` + `litellm_route()` exist "for calling
LiteLLM here, outside the flow server".

What it does not give: money budgets (only a token budget per agent), redaction / purge of stored text, a one-shot
call API (generate, vision, JSON) for app code, prompt templates, evals, batches, cost in rupees.

## Target

| Concern | Owner after the change |
|---|---|
| Providers, models, keys, model permissions | **Flow** (Flow Provider, Flow Model). AI Provider, AI Provider Model, AI Provider Type, AI Routing Rule are removed |
| Agents, tools, skills, chat UI, sessions, run log, triggers, approvals, RAG | **Flow**. AI Interface's site assistant (`api/assistant.py`, AI Chat Conversation / Message) is removed; apps' `ai_tools` are registered as Flow tools |
| One-shot calls for app code: `generate`, `vision.extract`, `chat.run` (tools, JSON, caching), `query_engine` | **AI Interface**, same function names and arguments, executed with LiteLLM on a Flow Model (`model_config` + `litellm_route`) |
| Capability routing (vision / tools / JSON / context size) | AI Interface: AI Settings names a Flow Model per capability (default, vision, small); caller override → template override → settings |
| Money budgets, rate limits, cost in two currencies | AI Interface: checked before every one-shot call, and on Flow Run creation (`doc_events` before_insert refuses a run over its cap); cost recorded from Flow Run usage on update |
| Call log, redaction, purge | AI Interface's AI Call Log for one-shot calls only (Flow Run is the log of agent runs); redaction / purge apply to the call log and, when enabled, to Flow Session Message text past the retention |
| Prompt templates, evals, batches | AI Interface, on Flow Models; a batch is a set of queued one-shot calls (vendor batch APIs dropped unless LiteLLM offers them for the model) |
| Claude subscription (Claude Code CLI) | `providers/claude_code_provider.py` kept, not imported or registered, with a header saying how to bring it back |

## Migration (patch, idempotent)

Every enabled AI Provider with an API key becomes a Flow Provider of its vendor (existing ones untouched); each of its
AI Provider Models becomes a Flow Model (`<vendor>/<model id>`); AI Settings' defaults point at them. A Claude Code
provider has no Flow equivalent: it is listed in the patch's log and AI Settings shows "connect an API key in Flow".
Then the four provider doctypes and the chat doctypes are deleted (their rows are in the site backup).

## Consumers

- **excom** (`services.chat.run` with tools, `vision.extract`, `evals`, `BudgetExceeded`, test helpers): the service
  API stays; its tests switch from `make_provider` / `make_provider_type` to a Flow Model fixture; references to the
  removed doctypes go.
- **accounts_intelligence**: the inter-company assistant (`assistant.py`) becomes a Flow agent with its tools (pair
  summary, open items, related-party transactions, draft e-mail); a new **GST Assistant** agent gets read-only GST
  tools (verdict, Needs you, issues, compare, reconciliation statements, suppliers, calendar, breakup) plus the
  `skills/` already shipped; the SPA's own chat (`Chat.tsx`) goes, an "Ask AI" button starts a session on the page's
  agent (`create_session`) and opens it in Flow's panel (`window.flow.open`). Write actions stay out of the agents.

## Running it

`bench flow-server setup` / `start` (shared daemon; under Supervisor in production: `flow_server_manager:
supervisor`, program `bench flow-server serve`). The owner adds a Flow Provider (API key) and Flow Models once.
Tests never call a vendor: LiteLLM and the flow server are mocked.

## Not in scope

Moving excom's own agents (AI Agent etc.) onto Flow agents; Grove (Frappe Cloud's key).
