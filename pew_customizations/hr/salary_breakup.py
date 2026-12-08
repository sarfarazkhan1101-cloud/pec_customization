"""Earnings & Deductions: the proposed salary breakup that an Appointment Letter shows the candidate.

For presentation only. Nothing here creates, reads or changes a Salary Structure, Salary Structure
Assignment, Salary Slip, Payroll Entry or Employee; Salary Components are only picked from (a Link).

- PEW Salary Breakup Detail (a child doctype of this app): component and amount. The same tab, with an
  Earnings and a Deductions table and three read-only totals, is added to Job Applicant and to
  Appointment Letter.
- Job Applicant holds the breakup (the source of truth). HR may edit it there as well.
- Appointment Letter: choosing an applicant loads that applicant's breakup (public/js/salary_breakup.js).
  Saving the letter writes its breakup to the applicant, but only when that save changed the breakup,
  or when a new or re-linked letter has rows. A letter saved for any other reason (a new date, say)
  never overwrites the applicant's figures. A saved letter whose rows differ from its applicant's (the
  applicant was edited, or another letter changed it) says so and offers to load them.
- Totals are worked out again on every save of either doctype. Rows are checked only when the save
  changes them, so HRMS's own saves of a Job Applicant (status updates from Job Offer and Interview)
  never fail on an old breakup.

Fields for a print format (on Job Applicant; the letter has the same ones):
  pew_earnings, pew_deductions        rows with salary_component and amount
  pew_total_earnings, pew_total_deductions, pew_net_salary
The letter alone also has pew_salary_base (Base): for reference only, in no total, never copied.

Custom Fields are created from code (after_migrate), not exported as fixtures, as in job_application.py:
a fixture for a doctype that does not exist would stop `bench migrate` on a site without HRMS.
"""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import flt

CHILD_DOCTYPE = "PEW Salary Breakup Detail"

# table fieldname -> the Salary Component type its rows must have
TABLES = {"pew_earnings": "Earning", "pew_deductions": "Deduction"}


def _base_fields():
	# Appointment Letter only: a Base figure above the tables, for reference. It is in no total, and
	# nothing reads it or copies it to the Job Applicant.
	return [
		{
			"fieldname": "pew_salary_base",
			"label": "Base",
			"fieldtype": "Currency",
			"options": "currency",
			"non_negative": 1,
			"description": "For reference only: not included in the totals.",
			"insert_after": "pew_salary_breakup_tab",
		},
		{
			"fieldname": "pew_salary_base_column",
			"fieldtype": "Column Break",
			"insert_after": "pew_salary_base",
		},
		{
			"fieldname": "pew_salary_tables_section",
			"fieldtype": "Section Break",
			"insert_after": "pew_salary_base_column",
		},
	]


def _breakup_fields(insert_after, with_base=False):
	# Earnings left and Deductions right, totals below: the layout of the Salary Slip's tab
	base = _base_fields() if with_base else []
	return [
		{
			"fieldname": "pew_salary_breakup_tab",
			"label": "Earnings & Deductions",
			"fieldtype": "Tab Break",
			"insert_after": insert_after,
		},
		*base,
		{
			"fieldname": "pew_earnings",
			"label": "Earnings",
			"fieldtype": "Table",
			"options": CHILD_DOCTYPE,
			"insert_after": base[-1]["fieldname"] if base else "pew_salary_breakup_tab",
		},
		{
			"fieldname": "pew_salary_breakup_column",
			"fieldtype": "Column Break",
			"insert_after": "pew_earnings",
		},
		{
			"fieldname": "pew_deductions",
			"label": "Deductions",
			"fieldtype": "Table",
			"options": CHILD_DOCTYPE,
			"insert_after": "pew_salary_breakup_column",
		},
		{
			"fieldname": "pew_salary_totals_section",
			"label": "Totals",
			"fieldtype": "Section Break",
			"insert_after": "pew_deductions",
		},
		{
			"fieldname": "pew_total_earnings",
			"label": "Gross Salary (Total Earnings)",
			"fieldtype": "Currency",
			"options": "currency",
			"read_only": 1,
			"insert_after": "pew_salary_totals_section",
		},
		{
			"fieldname": "pew_salary_totals_column",
			"fieldtype": "Column Break",
			"insert_after": "pew_total_earnings",
		},
		{
			"fieldname": "pew_total_deductions",
			"label": "Total Deductions",
			"fieldtype": "Currency",
			"options": "currency",
			"read_only": 1,
			"insert_after": "pew_salary_totals_column",
		},
		{
			"fieldname": "pew_salary_totals_column_2",
			"fieldtype": "Column Break",
			"insert_after": "pew_total_deductions",
		},
		{
			"fieldname": "pew_net_salary",
			"label": "Net Salary",
			"fieldtype": "Currency",
			"options": "currency",
			"read_only": 1,
			"bold": 1,
			"insert_after": "pew_salary_totals_column_2",
		},
	]


CUSTOM_FIELDS = {
	# After the last field of each: a tab of its own at the end of the form
	"Appointment Letter": _breakup_fields("closing_notes", with_base=True),
	"Job Applicant": _breakup_fields("upper_range"),
}


def after_migrate():
	if not frappe.db.exists("DocType", "Appointment Letter"):
		return  # no HRMS on this site
	create_custom_fields(CUSTOM_FIELDS, update=True)


def get_breakup(doc):
	"""{table fieldname: [{salary_component, amount}, ...]} in row order, for comparing and copying."""
	return {
		table: [
			{"salary_component": row.salary_component, "amount": flt(row.amount, row.precision("amount"))}
			for row in doc.get(table) or []
		]
		for table in TABLES
	}


def _has_breakup_fields(doc):
	# The hooks are live as soon as the code is; the fields come with the next migrate
	return doc.meta.has_field("pew_earnings")


# Document events
# ---------------


def validate(doc, method=None):
	"""Appointment Letter and Job Applicant: check the rows if this save changed them; set the totals."""
	if not _has_breakup_fields(doc):
		return

	before = doc.get_doc_before_save()
	changed = get_breakup(before) != get_breakup(doc) if before else any(doc.get(t) for t in TABLES)
	if changed:
		for table, component_type in TABLES.items():
			_validate_rows(doc, table, component_type)

	set_totals(doc)


def _validate_rows(doc, table, component_type):
	label = _(doc.meta.get_label(table))
	seen = set()
	for row in doc.get(table):
		if not row.salary_component:
			continue  # Frappe's own mandatory check reports it

		if row.salary_component in seen:
			frappe.throw(
				_("{0} row #{1}: {2} is listed more than once.").format(
					label, row.idx, frappe.bold(row.salary_component)
				),
				title=_("Duplicate Component"),
			)
		seen.add(row.salary_component)

		actual_type = frappe.get_cached_value("Salary Component", row.salary_component, "type")
		if actual_type != component_type:
			frappe.throw(
				_("{0} row #{1}: {2} is a {3} component. Only {4} components can be listed in {0}.").format(
					label, row.idx, frappe.bold(row.salary_component), _(actual_type), _(component_type)
				),
				title=_("Wrong Component Type"),
			)


def set_totals(doc):
	earnings = sum(flt(row.amount) for row in doc.get("pew_earnings") or [])
	deductions = sum(flt(row.amount) for row in doc.get("pew_deductions") or [])
	doc.pew_total_earnings = flt(earnings, doc.precision("pew_total_earnings"))
	doc.pew_total_deductions = flt(deductions, doc.precision("pew_total_deductions"))
	doc.pew_net_salary = flt(
		doc.pew_total_earnings - doc.pew_total_deductions, doc.precision("pew_net_salary")
	)


def onload(doc, method=None):
	"""Appointment Letter: the applicant's breakup as it is now, so the form can tell when the letter's
	differs. Sent again after every save (Frappe runs onload then too)."""
	if not doc.job_applicant or not _has_breakup_fields(doc):
		return
	if not frappe.db.exists("Job Applicant", doc.job_applicant):
		return
	if not frappe.has_permission("Job Applicant", "read", doc=doc.job_applicant):
		return
	doc.set_onload("pew_applicant_breakup", get_breakup(frappe.get_doc("Job Applicant", doc.job_applicant)))


def update_job_applicant(doc, method=None):
	"""Appointment Letter, once saved: write its breakup to the applicant (see the module docstring for
	when). The rows are replaced, not added to. Saved with the user's own permissions; an error rolls
	the letter's save back too."""
	if not doc.job_applicant or not _has_breakup_fields(doc):
		return

	breakup = get_breakup(doc)
	before = doc.get_doc_before_save()
	if before and before.job_applicant == doc.job_applicant:
		if get_breakup(before) == breakup:
			return  # this save did not touch the breakup
	elif not any(breakup.values()):
		return  # a new or re-linked letter without a breakup leaves the applicant's as it is

	applicant = frappe.get_doc("Job Applicant", doc.job_applicant)
	if get_breakup(applicant) == breakup:
		return

	for table in TABLES:
		applicant.set(table, breakup[table])
	applicant.save()


@frappe.whitelist()
def get_salary_breakup(job_applicant: str) -> dict:
	"""The applicant's breakup, for a letter that has just been linked to it."""
	applicant = frappe.get_doc("Job Applicant", job_applicant)
	applicant.check_permission("read")
	return get_breakup(applicant)
