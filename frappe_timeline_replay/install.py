# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import frappe

from frappe_timeline_replay.services.config_service import DEFAULT_SUPPORTED_DOCTYPES

DEFAULT_RELATIONSHIP_RULES = [
	# --- Purchase-to-Pay (P2P) ---
	{
		"rule_name": "P2P: Request for Quotation from Material Request",
		"workflow_family": "P2P",
		"source_doctype": "Request for Quotation",
		"target_doctype": "Material Request",
		"relationship_label": "Quoted From MR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "material_request",
		"target_field": "material_request_item",
		"direction": "Both",
		"display_priority": 10,
	},
	{
		"rule_name": "P2P: Supplier Quotation from Request for Quotation",
		"workflow_family": "P2P",
		"source_doctype": "Supplier Quotation",
		"target_doctype": "Request for Quotation",
		"relationship_label": "Quoted Against RFQ",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "request_for_quotation",
		"target_field": "request_for_quotation_item",
		"direction": "Both",
		"display_priority": 20,
	},
	{
		"rule_name": "P2P: Supplier Quotation from Material Request",
		"workflow_family": "P2P",
		"source_doctype": "Supplier Quotation",
		"target_doctype": "Material Request",
		"relationship_label": "Quoted From MR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "material_request",
		"target_field": "material_request_item",
		"direction": "Both",
		"display_priority": 25,
	},
	{
		"rule_name": "P2P: Purchase Order from Supplier Quotation (Items)",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Order",
		"target_doctype": "Supplier Quotation",
		"relationship_label": "Ordered From SQ",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "supplier_quotation",
		"target_field": "supplier_quotation_item",
		"direction": "Both",
		"display_priority": 30,
	},
	{
		"rule_name": "P2P: Purchase Order from Supplier Quotation (Header)",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Order",
		"target_doctype": "Supplier Quotation",
		"relationship_label": "Ordered From SQ",
		"link_type": "Header Link",
		"source_field": "ref_sq",
		"direction": "Both",
		"display_priority": 32,
	},
	{
		"rule_name": "P2P: Purchase Order from Material Request",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Order",
		"target_doctype": "Material Request",
		"relationship_label": "Ordered From MR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "material_request",
		"target_field": "material_request_item",
		"direction": "Both",
		"display_priority": 35,
	},
	{
		"rule_name": "P2P: Purchase Receipt from Purchase Order",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Receipt",
		"target_doctype": "Purchase Order",
		"relationship_label": "Received Against",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "purchase_order",
		"target_field": "purchase_order_item",
		"direction": "Both",
		"display_priority": 40,
	},
	{
		"rule_name": "P2P: Purchase Receipt from Material Request",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Receipt",
		"target_doctype": "Material Request",
		"relationship_label": "Received Against MR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "material_request",
		"target_field": "material_request_item",
		"direction": "Both",
		"display_priority": 45,
	},
	{
		"rule_name": "P2P: Purchase Invoice from Purchase Receipt",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Invoice",
		"target_doctype": "Purchase Receipt",
		"relationship_label": "Invoiced From",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "purchase_receipt",
		"target_field": "pr_detail",
		"direction": "Both",
		"display_priority": 50,
	},
	{
		"rule_name": "P2P: Purchase Invoice from Purchase Order",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Invoice",
		"target_doctype": "Purchase Order",
		"relationship_label": "Invoiced From PO",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "purchase_order",
		"target_field": "po_detail",
		"direction": "Both",
		"display_priority": 55,
	},
	{
		"rule_name": "P2P: Purchase Receipt from Purchase Invoice",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Receipt",
		"target_doctype": "Purchase Invoice",
		"relationship_label": "Received Against PI",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "purchase_invoice",
		"target_field": "purchase_invoice_item",
		"direction": "Both",
		"display_priority": 58,
	},
	{
		"rule_name": "P2P: Payment Entry for Purchase Invoice",
		"workflow_family": "P2P",
		"source_doctype": "Payment Entry",
		"target_doctype": "Purchase Invoice",
		"relationship_label": "Paid Against",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "references",
		"source_field": "reference_name",
		"dynamic_doctype_field": "reference_doctype",
		"direction": "Both",
		"display_priority": 60,
	},
	{
		"rule_name": "P2P: Payment Entry for Purchase Order",
		"workflow_family": "P2P",
		"source_doctype": "Payment Entry",
		"target_doctype": "Purchase Order",
		"relationship_label": "Advance Paid Against",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "references",
		"source_field": "reference_name",
		"dynamic_doctype_field": "reference_doctype",
		"direction": "Both",
		"display_priority": 65,
	},
	# --- Order-to-Cash (O2C) ---
	{
		"rule_name": "O2C: Sales Order from Quotation",
		"workflow_family": "O2C",
		"source_doctype": "Sales Order",
		"target_doctype": "Quotation",
		"relationship_label": "Ordered From Quotation",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "prevdoc_docname",
		"target_field": "quotation_item",
		"direction": "Both",
		"display_priority": 10,
	},
	{
		"rule_name": "O2C: Delivery Note from Sales Order",
		"workflow_family": "O2C",
		"source_doctype": "Delivery Note",
		"target_doctype": "Sales Order",
		"relationship_label": "Delivered Against",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "against_sales_order",
		"target_field": "so_detail",
		"direction": "Both",
		"display_priority": 20,
	},
	{
		"rule_name": "O2C: Delivery Note from Sales Invoice",
		"workflow_family": "O2C",
		"source_doctype": "Delivery Note",
		"target_doctype": "Sales Invoice",
		"relationship_label": "Delivered Against SI",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "against_sales_invoice",
		"target_field": "si_detail",
		"direction": "Both",
		"display_priority": 25,
	},
	{
		"rule_name": "O2C: Sales Invoice from Delivery Note",
		"workflow_family": "O2C",
		"source_doctype": "Sales Invoice",
		"target_doctype": "Delivery Note",
		"relationship_label": "Invoiced From",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "delivery_note",
		"target_field": "dn_detail",
		"direction": "Both",
		"display_priority": 30,
	},
	{
		"rule_name": "O2C: Sales Invoice from Sales Order",
		"workflow_family": "O2C",
		"source_doctype": "Sales Invoice",
		"target_doctype": "Sales Order",
		"relationship_label": "Invoiced From SO",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "sales_order",
		"target_field": "so_detail",
		"direction": "Both",
		"display_priority": 35,
	},
	{
		"rule_name": "O2C: Payment Entry for Sales Invoice",
		"workflow_family": "O2C",
		"source_doctype": "Payment Entry",
		"target_doctype": "Sales Invoice",
		"relationship_label": "Paid Against",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "references",
		"source_field": "reference_name",
		"dynamic_doctype_field": "reference_doctype",
		"direction": "Both",
		"display_priority": 40,
	},
	{
		"rule_name": "O2C: Payment Entry for Sales Order",
		"workflow_family": "O2C",
		"source_doctype": "Payment Entry",
		"target_doctype": "Sales Order",
		"relationship_label": "Advance Paid Against",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "references",
		"source_field": "reference_name",
		"dynamic_doctype_field": "reference_doctype",
		"direction": "Both",
		"display_priority": 45,
	},
	# --- Returns (within P2P and O2C only) ---
	{
		"rule_name": "P2P: Purchase Receipt Return",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Receipt",
		"target_doctype": "Purchase Receipt",
		"relationship_label": "Return Against",
		"link_type": "Header Link",
		"source_field": "return_against",
		"direction": "Both",
		"display_priority": 70,
	},
	{
		"rule_name": "P2P: Purchase Invoice Debit/Return Note",
		"workflow_family": "P2P",
		"source_doctype": "Purchase Invoice",
		"target_doctype": "Purchase Invoice",
		"relationship_label": "Debit/Return Against",
		"link_type": "Header Link",
		"source_field": "return_against",
		"direction": "Both",
		"display_priority": 71,
	},
	{
		"rule_name": "O2C: Delivery Note Return",
		"workflow_family": "O2C",
		"source_doctype": "Delivery Note",
		"target_doctype": "Delivery Note",
		"relationship_label": "Return Against",
		"link_type": "Header Link",
		"source_field": "return_against",
		"direction": "Both",
		"display_priority": 72,
	},
	{
		"rule_name": "O2C: Sales Invoice Credit/Return Note",
		"workflow_family": "O2C",
		"source_doctype": "Sales Invoice",
		"target_doctype": "Sales Invoice",
		"relationship_label": "Credit/Return Against",
		"link_type": "Header Link",
		"source_field": "return_against",
		"direction": "Both",
		"display_priority": 73,
	},
	# --- Amendments (within P2P and O2C only) ---
	*[
		{
			"rule_name": f"{family}: {dt} Amendment",
			"workflow_family": family,
			"source_doctype": dt,
			"target_doctype": dt,
			"relationship_label": "Amended From",
			"link_type": "Amendment",
			"source_field": "amended_from",
			"direction": "Both",
			"display_priority": 80,
		}
		for family, dt in [
			("P2P", "Material Request"),
			("P2P", "Request for Quotation"),
			("P2P", "Supplier Quotation"),
			("P2P", "Purchase Order"),
			("P2P", "Purchase Receipt"),
			("P2P", "Purchase Invoice"),
			("O2C", "Quotation"),
			("O2C", "Sales Order"),
			("O2C", "Delivery Note"),
			("O2C", "Sales Invoice"),
			("Shared", "Payment Entry"),
		]
	],
]

DEFAULT_EVENT_MAPPINGS = [
	{"mapping_name": "Version: Created", "source_record_type": "Version", "source_action": "Created", "normalized_event_type": "Created", "priority": 10},
	{"mapping_name": "Version: Updated", "source_record_type": "Version", "source_action": "Updated", "normalized_event_type": "Updated", "priority": 20},
	{"mapping_name": "Version: Submitted", "source_record_type": "Version", "source_action": "Submitted", "normalized_event_type": "Submitted", "priority": 30},
	{"mapping_name": "Version: Cancelled", "source_record_type": "Version", "source_action": "Cancelled", "normalized_event_type": "Cancelled", "priority": 40},
	{"mapping_name": "Comment: Comment", "source_record_type": "Comment", "source_action": "Comment", "normalized_event_type": "Comment", "priority": 10},
	{"mapping_name": "Comment: Workflow", "source_record_type": "Comment", "source_action": "Workflow", "normalized_event_type": "Workflow", "priority": 20},
	{"mapping_name": "Comment: Info", "source_record_type": "Comment", "source_action": "Info", "normalized_event_type": "Activity", "priority": 30},
	{"mapping_name": "Comment: Edit", "source_record_type": "Comment", "source_action": "Edit", "normalized_event_type": "Updated", "priority": 40},
	{"mapping_name": "Comment: Assigned", "source_record_type": "Comment", "source_action": "Assigned", "normalized_event_type": "Activity", "priority": 50},
	{"mapping_name": "Comment: Assignment Completed", "source_record_type": "Comment", "source_action": "Assignment Completed", "normalized_event_type": "Activity", "priority": 55},
	{"mapping_name": "Comment: Attachment", "source_record_type": "Comment", "source_action": "Attachment", "normalized_event_type": "Activity", "priority": 60},
	{"mapping_name": "Comment: Attachment Removed", "source_record_type": "Comment", "source_action": "Attachment Removed", "normalized_event_type": "Activity", "priority": 65},
	{"mapping_name": "Comment: Shared", "source_record_type": "Comment", "source_action": "Shared", "normalized_event_type": "Activity", "priority": 70},
	{"mapping_name": "Comment: Unshared", "source_record_type": "Comment", "source_action": "Unshared", "normalized_event_type": "Activity", "priority": 75},
	{"mapping_name": "Comment: Relinked", "source_record_type": "Comment", "source_action": "Relinked", "normalized_event_type": "Activity", "priority": 80},
	{"mapping_name": "Activity Log: Default", "source_record_type": "Activity Log", "source_action": "*", "normalized_event_type": "Activity", "priority": 90},
	{"mapping_name": "Lifecycle: Created", "source_record_type": "Document Lifecycle", "source_action": "Created", "normalized_event_type": "Created", "priority": 10},
	{"mapping_name": "Lifecycle: Amended", "source_record_type": "Document Lifecycle", "source_action": "Amended", "normalized_event_type": "Amended", "priority": 20},
	{"mapping_name": "Lifecycle: Submitted", "source_record_type": "Document Lifecycle", "source_action": "Submitted", "normalized_event_type": "Submitted", "priority": 30},
	{"mapping_name": "Lifecycle: Cancelled", "source_record_type": "Document Lifecycle", "source_action": "Cancelled", "normalized_event_type": "Cancelled", "priority": 40},
]


def after_install():
	seed_defaults()


def after_migrate():
	seed_defaults()


def seed_defaults():
	"""Idempotently populate default settings, relationship rules, and event mappings."""
	_seed_settings()
	_seed_relationship_rules()
	_seed_event_mappings()
	frappe.clear_cache()


def _seed_settings():
	if not frappe.db.table_exists("Timeline Supported DocType"):
		return
	settings = frappe.get_doc("Timeline Replay Settings")
	if not settings.enabled_doctypes:
		settings.enabled = 1
		settings.max_traversal_depth = 8
		settings.max_nodes = 50
		settings.max_events = 500
		settings.inaccessible_node_policy = "Hide"
		settings.include_comments = 1
		settings.include_activity_log = 1
		settings.include_workflow_logs = 1
		for row in DEFAULT_SUPPORTED_DOCTYPES:
			if frappe.db.exists("DocType", row["doctype_name"]):
				settings.append("enabled_doctypes", row)
		settings.save(ignore_permissions=True)


def _seed_relationship_rules():
	if not frappe.db.table_exists("Timeline Relationship Rule"):
		return
	for rule_data in DEFAULT_RELATIONSHIP_RULES:
		if not (
			frappe.db.exists("DocType", rule_data["source_doctype"])
			and frappe.db.exists("DocType", rule_data["target_doctype"])
		):
			continue
		if not frappe.db.exists("Timeline Relationship Rule", rule_data["rule_name"]):
			doc = frappe.get_doc({"doctype": "Timeline Relationship Rule", "traversal_enabled": 1, **rule_data})
			doc.insert(ignore_permissions=True)


def _seed_event_mappings():
	if not frappe.db.table_exists("Timeline Event Mapping"):
		return
	for mapping_data in DEFAULT_EVENT_MAPPINGS:
		if not frappe.db.exists("Timeline Event Mapping", mapping_data["mapping_name"]):
			doc = frappe.get_doc({"doctype": "Timeline Event Mapping", "enabled": 1, **mapping_data})
			doc.insert(ignore_permissions=True)
