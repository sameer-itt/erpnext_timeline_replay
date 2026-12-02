# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class TimelineRelationshipRule(Document):
	def validate(self):
		if self.link_type in ("Child Table Link", "Child Table Dynamic Link") and not self.source_child_table:
			frappe.throw(_("Source Child Table is required for child-table relationship rules."))
		if self.link_type == "Child Table Dynamic Link" and not self.dynamic_doctype_field:
			frappe.throw(_("Dynamic DocType Field is required for dynamic link rules."))

	def on_update(self):
		frappe.clear_cache()
