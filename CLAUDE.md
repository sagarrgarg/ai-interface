# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

AI Interface — the AI infrastructure layer for the Frappe bench. Provides white-labeled functions (vision extraction, text generation, NL→data queries) that any app in the bench can import and call without knowing which AI provider is underneath.

Part of frappe-bench-new (`/home/ubuntu/frappe-bench-new/`), site `erpnextkgopl.local`, port 8001.
Required apps: `frappe`, `erpnext`.

## Commands

```bash
# Run bench (from bench root, not app dir)
cd /home/ubuntu/frappe-bench-new && bench start

# Migrate after doctype changes
bench --site erpnextkgopl.local migrate

# Clear cache
bench --site erpnextkgopl.local clear-cache

# Console (interactive Python with frappe context)
bench --site erpnextkgopl.local console

# Lint and format
ruff check ai_interface/ && ruff format ai_interface/

# Run tests for this app
bench --site erpnextkgopl.local run-tests --app ai_interface

# Run a single test
bench --site erpnextkgopl.local run-tests --module ai_interface.ai_interface.doctype.<doctype_name>.test_<doctype_name>

# Pre-commit (ruff + eslint + prettier)
pre-commit run --all-files
```

## Code Style

- **Python**: ruff — tabs, 110 char lines, double quotes, Python 3.10+ target
- **JS**: eslint + prettier — tabs, `frappe` globals assumed
- **JSON**: spaces (indent 2)
- Pre-commit hooks enforce all of the above

## Architecture (on Frappe Flow since 2026-12-14)

Frappe Flow (Frappe ≥ 16.65) is the AI platform: Flow Provider holds each vendor's API key, Flow Model names a model,
LiteLLM reaches every vendor, and Flow's launcher, sessions and agents are the chat. AI Interface is the thin layer
apps call for what Flow does not do: typed one-shot calls (generate, vision, query, chat.run with JSON schema and
tools, batch), the audit log, routing rules, budgets, privacy and evals.

```
ai_interface/
  providers/
    base.py               # BaseProvider, CompletionRequest, ProviderResponse, ProviderHTTPError
    litellm_provider.py   # the one adapter: litellm.completion, cost from litellm.completion_cost (USD)
    claude_code_provider.py  # DISABLED (Claude subscription via CLI), kept for later; see its header
    __init__.py           # adapter(): LiteLLMProvider (a test may install a scripted one)
  services/
    flow_models.py        # Flow Model -> call target (model_id, key, base URL); capability check by LiteLLM catalog
    router.py             # chain of Flow Models: caller -> template -> routing rules -> AI Settings default (+ vision model)
    ai_client.py, generator.py, vision.py, query_engine.py, chat.py, batch.py (background job), evals.py,
    privacy.py (retention purge; opt-in purge of Flow chat text), budget.py
    flow_spend.py         # Flow Runs: refused over a blocking cap; cost written once to AI Call Log
  flow_tools.py           # apps' ai_tools for Flow agents: app_tools, read_app_tool, act_app_tool (confirmed)
  ai_interface/doctype/   # AI Settings, AI Routing Rule, AI Prompt Template, AI Call Log, AI Batch,
                          # AI App Budget/Policy, AI Scope Budget, AI Eval Set/Case/Run/Result
  patches/v2_0/move_providers_to_flow.py  # old AI Providers -> Flow Providers/Models (logged)
```

## Key Design Decisions

- **Keys and models live in Frappe Flow**, never here: add a Flow Provider (API key) and Flow Models, then pick
  AI Settings' default (and vision) model. Routing rules and templates name Flow Models.
- **Cost** is LiteLLM's price in USD on each call (`cost`), converted once at call time into AI Settings' base currency
  (`base_cost`, rate snapshotted). A rate that cannot be resolved stores 0, never 1.0. A model LiteLLM cannot price
  costs 0. Flow Runs are costed the same way (services/flow_spend.py).
- **Errors classify by HTTP status**, not vendor text.
- **Not supported through LiteLLM**: vendor server tools (e.g. Anthropic web_search) are refused clearly; the vendor
  batch discount is gone (batches run as a background job).
- **Consumer pattern**: `from ai_interface.services.generator import generate` — never import from `providers/`.

## Consumer Integration Example

```python
# Async (default)
from ai_interface.services.generator import generate
log_name = generate(template="email_draft", context={...}, calling_app="excom")

# Sync
text = generate(prompt="Summarize this", sync=True, calling_app="excom")

# Vision
from ai_interface.services.vision import extract
log_name = extract(file_url="/files/invoice.pdf", calling_app="docpulse")

# Query
from ai_interface.services.query_engine import query
log_name = query("How many customers placed orders this month?", calling_app="insightly")
```
