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

	def test_no_provider_records_are_seeded(self):
		def count():
			return frappe.db.count("AI Provider Type") if frappe.db.exists("DocType", "AI Provider Type") else 0

		before = count()
		install.after_install()
		install.after_migrate()
		self.assertEqual(count(), before)
