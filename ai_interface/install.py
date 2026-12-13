"""What a new site needs from the start.

`bench install-app` marks every patch in patches.txt as already applied without running it, so records those patches
seed never reach a freshly installed site; after_install runs the same idempotent steps. Since 2026-12-14 (AI
Interface on Frappe Flow) that is the AI Manager and AI User roles only: providers, models and keys are Frappe Flow's
(Flow Provider, Flow Model), the site assistant is Flow's chat, and a model's health is Flow's concern.
"""

import frappe

from ai_interface.patches.v1_0 import create_ai_manager_role, create_ai_user_role


def after_install():
	create_ai_manager_role.execute()
	create_ai_user_role.execute()
	frappe.db.commit()


def after_migrate():
	create_ai_manager_role.execute()
	create_ai_user_role.execute()
	frappe.db.commit()
