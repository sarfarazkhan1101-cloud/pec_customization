"""PEW's additions to the Frappe HR PWA (/hrms): the Client Site Visit checkbox, and no location
request for internal employees.

The PWA is a prebuilt Vue bundle with no extension points, so instead of changing HRMS, an
`after_request` hook adds one <script> tag to the page's HTML. The script (public/js/
hrms_client_site_visit.js):

- asks `client_site_visit_allowed` before showing the checkbox and only sends the flag; what the flag
  allows is decided on the server (hr/employee_checkin.py). If an HRMS update changes the check-in
  sheet so the script cannot find it, the checkbox is simply not shown and the office radius keeps
  applying.
- sends the app's settings request to `get_hr_settings` below instead of HRMS's, so the app does not
  ask an internal employee for a location. Only the app is affected: the desk (HR's Employee Checkin
  form and list) still calls HRMS's own method and shows locations. If this request fails, the script
  falls back to HRMS's; the server rules apply either way.
"""

import os

import frappe

from pew_customizations.hr.employee_checkin import is_allowed, location_required

SCRIPT = "js/hrms_client_site_visit.js"


def add_client_site_script(response=None, request=None):
	if not (response and request) or (request.path != "/hrms" and not request.path.startswith("/hrms/")):
		return
	if response.status_code != 200 or response.mimetype != "text/html" or response.direct_passthrough:
		return

	html = response.get_data(as_text=True)
	if SCRIPT in html or "</body>" not in html:
		return
	head, body_end, tail = html.rpartition("</body>")
	response.set_data(f"{head}{_script_tag()}\n{body_end}{tail}")


def _script_tag():
	# the file's mtime changes with each deploy that changes it, so browsers and nginx fetch it again
	version = int(os.path.getmtime(frappe.get_app_path("pew_customizations", "public", SCRIPT)))
	return f'<script src="/assets/pew_customizations/{SCRIPT}?v={version}"></script>'


@frappe.whitelist(methods=["GET"])
def client_site_visit_allowed() -> bool:
	"""Whether the logged-in employee may tick Client Site Visit (Employee "Allow Client Site Visit")."""
	return is_allowed(_current_employee())


@frappe.whitelist()
def get_hr_settings() -> dict:
	"""HRMS's settings for the app (`hrms.api.get_hr_settings`), with "Allow Geolocation Tracking" off
	for an internal employee, so the app neither asks for nor shows a location."""
	from hrms.api import get_hr_settings as hrms_get_hr_settings

	settings = hrms_get_hr_settings()
	if settings.get("allow_geolocation_tracking"):
		employee = _current_employee()
		if employee and not location_required(employee):
			settings["allow_geolocation_tracking"] = 0
	return settings


def _current_employee():
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"})
