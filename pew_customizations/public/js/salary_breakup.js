// Earnings & Deductions on Appointment Letter and Job Applicant (pew_customizations/hr/salary_breakup.py).
//
// This file is the form script of both doctypes, so Frappe evaluates it once for each form it opens.
// Form handlers are global and never removed, so they are registered on the first evaluation only:
// otherwise the row handlers would run twice.
frappe.provide("pew_customizations.salary_breakup");

if (!pew_customizations.salary_breakup.registered) {
	pew_customizations.salary_breakup.registered = true;

	const breakup = pew_customizations.salary_breakup;

	// table fieldname -> the Salary Component type its rows must have
	breakup.TABLES = { pew_earnings: "Earning", pew_deductions: "Deduction" };

	breakup.has_fields = (frm) => Boolean(frm.fields_dict.pew_earnings);

	breakup.set_queries = (frm) => {
		if (!breakup.has_fields(frm)) return;
		for (const [table, type] of Object.entries(breakup.TABLES)) {
			frm.set_query("salary_component", table, () => ({ filters: { type, disabled: 0 } }));
		}
	};

	breakup.update_totals = (frm) => {
		if (!breakup.has_fields(frm)) return;
		const total = (table) => (frm.doc[table] || []).reduce((sum, row) => sum + flt(row.amount), 0);
		const earnings = flt(total("pew_earnings"), precision("pew_total_earnings", frm.doc));
		const deductions = flt(total("pew_deductions"), precision("pew_total_deductions", frm.doc));
		frm.set_value({
			pew_total_earnings: earnings,
			pew_total_deductions: deductions,
			pew_net_salary: flt(earnings - deductions, precision("pew_net_salary", frm.doc)),
		});
	};

	// The form's rows in the shape the server sends (salary_breakup.get_breakup)
	breakup.of = (frm) => {
		const out = {};
		for (const table of Object.keys(breakup.TABLES)) {
			out[table] = (frm.doc[table] || []).map((row) => ({
				salary_component: row.salary_component,
				amount: flt(row.amount, precision("amount", row)),
			}));
		}
		return out;
	};

	breakup.is_empty = (data) => Object.keys(breakup.TABLES).every((t) => !(data[t] || []).length);

	breakup.load = (frm, data) => {
		for (const table of Object.keys(breakup.TABLES)) {
			frm.clear_table(table);
			for (const row of data[table] || []) {
				frm.add_child(table, row);
			}
			frm.refresh_field(table);
		}
		breakup.update_totals(frm);
	};

	// Appointment Letter: take the applicant's breakup if it has one; otherwise keep what is in the
	// letter (it is written to the applicant on save)
	breakup.load_from_applicant = (frm) => {
		if (!frm.doc.job_applicant || !breakup.has_fields(frm)) return;
		frappe
			.call({
				method: "pew_customizations.hr.salary_breakup.get_salary_breakup",
				args: { job_applicant: frm.doc.job_applicant },
			})
			.then((r) => {
				if (r.message && !breakup.is_empty(r.message)) {
					breakup.load(frm, r.message);
				}
			});
	};

	// A saved letter whose breakup differs from its applicant's says so, with a button to load it
	breakup.show_difference = (frm) => {
		const applicant = frm.doc.__onload?.pew_applicant_breakup;
		if (frm.is_new() || !applicant || !breakup.has_fields(frm)) return;
		if (JSON.stringify(applicant) === JSON.stringify(breakup.of(frm))) return;

		const $message = frm.dashboard.set_headline(
			`<div>${__("The salary breakup on Job Applicant {0} differs from this letter's.", [
				frappe.utils.escape_html(frm.doc.job_applicant),
			])}
			<button class="btn btn-xs btn-default ml-2">${__("Load from Job Applicant")}</button></div>`,
			"yellow"
		);
		$message.find("button").on("click", () => {
			breakup.load(frm, applicant);
			$message.remove();
		});
	};

	const update_totals = (frm) => breakup.update_totals(frm);
	const row_events = { amount: update_totals };
	for (const table of Object.keys(breakup.TABLES)) {
		// _delete is the grid's bulk delete (rows ticked, then Delete)
		for (const event of ["add", "remove", "delete"]) {
			row_events[`${table}_${event}`] = update_totals;
		}
	}
	frappe.ui.form.on("PEW Salary Breakup Detail", row_events);

	frappe.ui.form.on("Job Applicant", {
		setup: breakup.set_queries,
	});

	frappe.ui.form.on("Appointment Letter", {
		setup: breakup.set_queries,
		onload(frm) {
			// A new letter that already names an applicant (made from the applicant, or duplicated)
			if (frm.is_new()) breakup.load_from_applicant(frm);
		},
		job_applicant: breakup.load_from_applicant,
		refresh: breakup.show_difference,
	});
}
