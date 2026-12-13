app_name = "ai_interface"
app_title = "Ai Interface"
app_publisher = "Sagar Ratan Garg"
app_description = "AI Interface for other apps"
app_email = "sagar1ratan1garg1@gmail.com"
app_license = "mit"

required_apps = ["frappe", "erpnext"]

# Patches never run on a fresh install: these seed what a new site needs (provider types, roles, defaults)
after_install = "ai_interface.install.after_install"
after_migrate = "ai_interface.install.after_migrate"

export_python_type_annotations = True

default_log_clearing_doctypes = {
	"AI Call Log": 90,
}

# The desk assistant and its conversations are Frappe Flow's (its launcher, sessions and agents) since 2026-12-14.

# Frappe Flow's runs are capped and costed like every other AI call (services/flow_spend.py).
doc_events = {
	"Flow Run": {
		"before_insert": "ai_interface.services.flow_spend.before_run",
		"on_update": "ai_interface.services.flow_spend.record",
	},
}

# Apps' ai_tools for Frappe Flow's agents (flow_tools.py).
flow_tools = [
	"ai_interface.flow_tools.app_tools",
	"ai_interface.flow_tools.read_app_tool",
	"ai_interface.flow_tools.act_app_tool",
]

# Apps declare the callables their eval sets may run (services/evals.py):
# ai_eval_targets = ["myapp.evals.classify_reply", "myapp.evals.*"]

scheduler_events = {
	"cron": {
		# Collect batches the provider has finished (services/batch.py).
		"*/5 * * * *": [
			"ai_interface.services.batch.poll_open_batches",
		],
	},
	"daily": [
		# Empty prompt and answer text past its retention; rows and cost stay (services/privacy.py).
		"ai_interface.services.privacy.purge_payloads",
	],
}
