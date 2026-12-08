"""Earnings & Deductions on Appointment Letter and Job Applicant (hr/salary_breakup.py).

Drives HRMS's Appointment Letter, Job Applicant and Salary Component, so it is skipped on a site
without HRMS.

Run: CI=1 bench --site <site> run-tests --module pew_customizations.tests.test_salary_breakup
Everything is rolled back after the run.
"""

from unittest import SkipTest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from pew_customizations.hr.salary_breakup import get_salary_breakup

PREFIX = "PEW Breakup Test"

# The example given to HR for the Appointment Letter print format on production: the breakup comes
# from the linked Job Applicant
PRINT_SNIPPET = """
{%- set applicant = frappe.get_doc("Job Applicant", doc.job_applicant) -%}
{%- set currency = applicant.currency or frappe.db.get_value("Company", doc.company, "default_currency") -%}
{%- macro money(value) -%}{{ frappe.format_value(value, {"fieldtype": "Currency"}, currency=currency) }}{%- endmacro -%}
{%- if applicant.pew_earnings or applicant.pew_deductions %}
<h4>{{ _("Salary Breakup") }}</h4>
<table class="table table-bordered">
	<tr><th>{{ _("Earnings") }}</th><th class="text-right">{{ _("Amount") }}</th></tr>
	{%- for row in applicant.pew_earnings %}
	<tr><td>{{ row.salary_component }}</td><td class="text-right">{{ money(row.amount) }}</td></tr>
	{%- endfor %}
	<tr><td><b>{{ _("Gross Salary") }}</b></td><td class="text-right"><b>{{ money(applicant.pew_total_earnings) }}</b></td></tr>
	<tr><th>{{ _("Deductions") }}</th><th class="text-right">{{ _("Amount") }}</th></tr>
	{%- for row in applicant.pew_deductions %}
	<tr><td>{{ row.salary_component }}</td><td class="text-right">{{ money(row.amount) }}</td></tr>
	{%- endfor %}
	<tr><td><b>{{ _("Total Deductions") }}</b></td><td class="text-right"><b>{{ money(applicant.pew_total_deductions) }}</b></td></tr>
	<tr><td><b>{{ _("Net Salary") }}</b></td><td class="text-right"><b>{{ money(applicant.pew_net_salary) }}</b></td></tr>
</table>
{%- endif %}
"""


def rows(pairs):
	return [{"salary_component": component, "amount": amount} for component, amount in pairs]


def breakup_of(doc):
	return (
		[(r.salary_component, r.amount) for r in doc.pew_earnings],
		[(r.salary_component, r.amount) for r in doc.pew_deductions],
	)


def totals_of(doc):
	return (doc.pew_total_earnings, doc.pew_total_deductions, doc.pew_net_salary)


class TestSalaryBreakup(IntegrationTestCase):
	SHOW_TRANSACTION_COMMIT_WARNINGS = True  # everything here must be rolled back

	@classmethod
	def setUpClass(cls):
		if not frappe.db.exists("DocType", "Appointment Letter"):
			raise SkipTest("Frappe HR (hrms) is not installed on this site")
		if not frappe.get_meta("Appointment Letter").has_field("pew_earnings"):
			raise SkipTest("Run bench migrate first: the Earnings & Deductions fields are not set up")
		super().setUpClass()
		cls.enterClassContext(patch("frappe.sendmail"))

		cls.company = frappe.db.get_value("Company", {}, "name")
		cls.basic = cls.make_component("Basic", "PBTB", "Earning")
		cls.hra = cls.make_component("HRA", "PBTH", "Earning")
		cls.pt = cls.make_component("Professional Tax", "PBTP", "Deduction")
		cls.template = (
			frappe.get_doc(
				{
					"doctype": "Appointment Letter Template",
					"template_name": f"{PREFIX} Template",
					"introduction": "Welcome aboard.",
					"terms": [{"title": "Probation", "description": "Six months."}],
				}
			)
			.insert()
			.name
		)

	@staticmethod
	def make_component(name, abbr, component_type):
		return (
			frappe.get_doc(
				{
					"doctype": "Salary Component",
					"salary_component": f"{PREFIX} {name}",
					"salary_component_abbr": abbr,
					"type": component_type,
				}
			)
			.insert()
			.name
		)

	def make_applicant(self, earnings=(), deductions=()):
		key = frappe.generate_hash(length=8)
		return frappe.get_doc(
			{
				"doctype": "Job Applicant",
				"applicant_name": f"{PREFIX} {key}",
				"email_id": f"pew-breakup-{key}@example.com",
				"pew_earnings": rows(earnings),
				"pew_deductions": rows(deductions),
			}
		).insert()

	def make_letter(self, applicant, earnings=(), deductions=()):
		return frappe.get_doc(
			{
				"doctype": "Appointment Letter",
				"job_applicant": applicant,
				"company": self.company,
				"appointment_date": today(),
				"appointment_letter_template": self.template,
				"introduction": "Welcome aboard.",
				"terms": [{"title": "Probation", "description": "Six months."}],
				"pew_earnings": rows(earnings),
				"pew_deductions": rows(deductions),
			}
		).insert()

	def test_totals_follow_the_rows(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 12642), (self.hra, 5057)], [(self.pt, 208)])
		self.assertEqual(totals_of(letter), (17699, 208, 17491))

		letter.remove(letter.pew_earnings[1])
		letter.save()
		self.assertEqual(totals_of(letter), (12642, 208, 12434))

		# the same on the applicant, whose tab may be edited in the desk too
		applicant.reload()
		applicant.pew_deductions[0].amount = 300
		applicant.save()
		self.assertEqual(totals_of(applicant), (12642, 300, 12342))

	def test_base_is_for_reference_only(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 12642), (self.hra, 5057)], [(self.pt, 208)])
		letter.pew_salary_base = 50000
		letter.save()

		letter.reload()
		self.assertEqual(letter.pew_salary_base, 50000)
		self.assertEqual(totals_of(letter), (17699, 208, 17491))

		# the applicant keeps the rows and totals, and has no Base field at all
		applicant.reload()
		self.assertFalse(applicant.meta.has_field("pew_salary_base"))
		self.assertEqual(breakup_of(applicant), ([(self.basic, 12642), (self.hra, 5057)], [(self.pt, 208)]))
		self.assertEqual(totals_of(applicant), (17699, 208, 17491))

	def test_new_letter_writes_its_breakup_to_the_applicant(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 1000), (self.hra, 400)], [(self.pt, 200)])

		applicant.reload()
		self.assertEqual(breakup_of(applicant), ([(self.basic, 1000), (self.hra, 400)], [(self.pt, 200)]))
		self.assertEqual(totals_of(applicant), (1400, 200, 1200))

		# an edit replaces the applicant's rows, it does not add to them
		letter.pew_earnings[0].amount = 1100
		letter.save()
		applicant.reload()
		self.assertEqual(breakup_of(applicant), ([(self.basic, 1100), (self.hra, 400)], [(self.pt, 200)]))
		self.assertEqual(totals_of(applicant), (1500, 200, 1300))

	def test_letter_saved_without_touching_the_breakup_keeps_the_applicants(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 1000)])

		# HR changes the applicant's figures in the desk afterwards
		applicant.reload()
		applicant.pew_earnings[0].amount = 2000
		applicant.save()

		letter.reload()
		letter.appointment_date = add_days(today(), 7)
		letter.save()

		applicant.reload()
		self.assertEqual(breakup_of(applicant), ([(self.basic, 2000)], []))
		self.assertEqual(totals_of(applicant), (2000, 0, 2000))

		# and the form is told that the letter's breakup is behind the applicant's
		letter.run_method("onload")
		self.assertEqual(
			letter.get_onload().pew_applicant_breakup,
			{"pew_earnings": [{"salary_component": self.basic, "amount": 2000}], "pew_deductions": []},
		)

	def test_removing_every_row_clears_the_applicant(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 1000)], [(self.pt, 200)])

		letter.set("pew_earnings", [])
		letter.set("pew_deductions", [])
		letter.save()

		applicant.reload()
		self.assertEqual(breakup_of(applicant), ([], []))
		self.assertEqual(totals_of(applicant), (0, 0, 0))

	def test_letter_without_a_breakup_works_as_before(self):
		applicant = self.make_applicant([(self.basic, 1500)])
		letter = self.make_letter(applicant.name)
		self.assertEqual(totals_of(letter), (0, 0, 0))

		# the new letter brought no rows, so the applicant keeps its own
		applicant.reload()
		self.assertEqual(breakup_of(applicant), ([(self.basic, 1500)], []))

		html = frappe.get_print("Appointment Letter", letter.name, "Standard Appointment Letter")
		self.assertIn(applicant.applicant_name, html)
		self.assertIn("Probation", html)

	def test_relinked_letter_brings_its_breakup_to_the_new_applicant(self):
		first = self.make_applicant()
		second = self.make_applicant()
		letter = self.make_letter(first.name, [(self.basic, 1000)])

		letter.job_applicant = second.name
		letter.save()

		second.reload()
		first.reload()
		self.assertEqual(breakup_of(second), ([(self.basic, 1000)], []))
		self.assertEqual(breakup_of(first), ([(self.basic, 1000)], []))

	def test_rows_are_checked(self):
		applicant = self.make_applicant()
		with self.assertRaisesRegex(frappe.ValidationError, "more than once"):
			self.make_letter(applicant.name, [(self.basic, 1000), (self.basic, 500)])
		with self.assertRaisesRegex(frappe.ValidationError, "Deduction component"):
			self.make_letter(applicant.name, [(self.pt, 200)])
		with self.assertRaisesRegex(frappe.ValidationError, "Earning component"):
			self.make_letter(applicant.name, [], [(self.hra, 200)])
		with self.assertRaises(frappe.NonNegativeError):
			self.make_letter(applicant.name, [(self.basic, -1)])

		# on the applicant too
		applicant.append("pew_earnings", {"salary_component": self.hra, "amount": 100})
		applicant.append("pew_earnings", {"salary_component": self.hra, "amount": 100})
		self.assertRaisesRegex(frappe.ValidationError, "more than once", applicant.save)

	def test_hrms_saves_of_the_applicant_do_not_recheck_an_old_breakup(self):
		# a component of its own: the class's data is rolled back only after the last test
		bonus = self.make_component("Bonus", "PBTX", "Earning")
		applicant = self.make_applicant([(bonus, 1000)])

		# The component later becomes a deduction. HRMS's own status update (Job Offer, Interview)
		# saves the applicant with frappe.set_value; it must not fail on the old row.
		frappe.db.set_value("Salary Component", bonus, "type", "Deduction")
		self.addCleanup(frappe.clear_document_cache, "Salary Component", bonus)
		frappe.set_value("Job Applicant", applicant.name, "status", "Hold")
		self.assertEqual(frappe.db.get_value("Job Applicant", applicant.name, "status"), "Hold")

		# changing the breakup does check it
		applicant.reload()
		applicant.pew_earnings[0].amount = 1200
		self.assertRaisesRegex(frappe.ValidationError, "Deduction component", applicant.save)

	def test_reading_an_applicants_breakup_needs_permission(self):
		applicant = self.make_applicant([(self.basic, 1000)], [(self.pt, 200)])
		self.assertEqual(
			get_salary_breakup(applicant.name),
			{
				"pew_earnings": [{"salary_component": self.basic, "amount": 1000}],
				"pew_deductions": [{"salary_component": self.pt, "amount": 200}],
			},
		)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, get_salary_breakup, applicant.name)

	def test_print_snippet_shows_the_applicants_breakup(self):
		applicant = self.make_applicant()
		letter = self.make_letter(applicant.name, [(self.basic, 12642), (self.hra, 5057)], [(self.pt, 208)])

		html = frappe.render_template(PRINT_SNIPPET, {"doc": letter})
		for text in (self.basic, self.hra, self.pt, "12,642.00", "17,699.00", "208.00", "17,491.00", "₹"):
			self.assertIn(text, html)

		# nothing at all for an applicant without a breakup
		empty = self.make_letter(self.make_applicant().name)
		self.assertNotIn("Salary Breakup", frappe.render_template(PRINT_SNIPPET, {"doc": empty}))
