"""What a new site gets from install (2026-12-14, AI Interface on Frappe Flow): the AI Manager and AI User roles, on
install and after every migrate. Providers, models and keys are Frappe Flow's, so nothing of the kind is seeded."""

import frappe
from frappe.tests import IntegrationTestCase

from ai_interface import install


class TestInstall(IntegrationTestCase):
	def test_roles_are_made_on_install_and_after_migrate(self):
		install.after_install()
		install.after_migrate()
		for role in ("AI Manager", "AI User"):
			self.assertTrue(frappe.db.exists("Role", role), role)

	def test_no_model_is_seeded(self):
		# models and keys are Frappe Flow's (Flow Provider, Flow Model); install never makes one
		before = frappe.db.count("Flow Model")
		install.after_install()
		install.after_migrate()
		self.assertEqual(frappe.db.count("Flow Model"), before)
