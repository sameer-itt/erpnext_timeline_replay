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
	# --- P2P Extensions (Landed Cost Voucher & Stock Entry) ---
	{
		"rule_name": "P2P: Landed Cost Voucher for Purchase Receipt",
		"workflow_family": "P2P",
		"source_doctype": "Landed Cost Voucher",
		"target_doctype": "Purchase Receipt",
		"relationship_label": "Landed Cost On PR",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "purchase_receipts",
		"source_field": "receipt_document",
		"dynamic_doctype_field": "receipt_document_type",
		"direction": "Both",
		"display_priority": 52,
	},
	{
		"rule_name": "P2P: Landed Cost Voucher for Purchase Invoice",
		"workflow_family": "P2P",
		"source_doctype": "Landed Cost Voucher",
		"target_doctype": "Purchase Invoice",
		"relationship_label": "Landed Cost On PI",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "purchase_receipts",
		"source_field": "receipt_document",
		"dynamic_doctype_field": "receipt_document_type",
		"direction": "Both",
		"display_priority": 53,
	},
	{
		"rule_name": "P2P: Landed Cost Voucher for Stock Entry",
		"workflow_family": "P2P",
		"source_doctype": "Landed Cost Voucher",
		"target_doctype": "Stock Entry",
		"relationship_label": "Landed Cost On SE",
		"link_type": "Child Table Dynamic Link",
		"source_child_table": "purchase_receipts",
		"source_field": "receipt_document",
		"dynamic_doctype_field": "receipt_document_type",
		"direction": "Both",
		"display_priority": 54,
	},
	{
		"rule_name": "P2P: Stock Entry from Purchase Receipt (Header)",
		"workflow_family": "P2P",
		"source_doctype": "Stock Entry",
		"target_doctype": "Purchase Receipt",
		"relationship_label": "Moved From PR",
		"link_type": "Header Link",
		"source_field": "purchase_receipt_no",
		"direction": "Both",
		"display_priority": 51,
	},
	{
		"rule_name": "P2P: Stock Entry from Purchase Receipt (Items)",
		"workflow_family": "P2P",
		"source_doctype": "Stock Entry",
		"target_doctype": "Purchase Receipt",
		"relationship_label": "Moved From PR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "reference_purchase_receipt",
		"direction": "Both",
		"display_priority": 51,
	},
	{
		"rule_name": "P2P: Stock Entry from Purchase Order",
		"workflow_family": "P2P",
		"source_doctype": "Stock Entry",
		"target_doctype": "Purchase Order",
		"relationship_label": "Moved From PO",
		"link_type": "Header Link",
		"source_field": "purchase_order",
		"direction": "Both",
		"display_priority": 48,
	},
	{
		"rule_name": "P2P: Stock Entry from Material Request",
		"workflow_family": "P2P",
		"source_doctype": "Stock Entry",
		"target_doctype": "Material Request",
		"relationship_label": "Issued From MR",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "material_request",
		"target_field": "material_request_item",
		"direction": "Both",
		"display_priority": 49,
	},
	# --- Manufacturing & Cross-Flow Bridges (Shared so SO/MR/PP/WO/JC/SE traverse seamlessly) ---
	{
		"rule_name": "MFG: Production Plan from Sales Order",
		"workflow_family": "Shared",
		"source_doctype": "Production Plan",
		"target_doctype": "Sales Order",
		"relationship_label": "Planned For SO",
		"link_type": "Child Table Link",
		"source_child_table": "sales_orders",
		"source_field": "sales_order",
		"direction": "Both",
		"display_priority": 42,
	},
	{
		"rule_name": "MFG: Material Request from Production Plan",
		"workflow_family": "Shared",
		"source_doctype": "Material Request",
		"target_doctype": "Production Plan",
		"relationship_label": "Requested By PP",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "production_plan",
		"direction": "Both",
		"display_priority": 43,
	},
	{
		"rule_name": "MFG: Material Request from Sales Order",
		"workflow_family": "Shared",
		"source_doctype": "Material Request",
		"target_doctype": "Sales Order",
		"relationship_label": "Requested For SO",
		"link_type": "Child Table Link",
		"source_child_table": "items",
		"source_field": "sales_order",
		"direction": "Both",
		"display_priority": 44,
	},
	{
		"rule_name": "MFG: Work Order from Production Plan",
		"workflow_family": "Shared",
		"source_doctype": "Work Order",
		"target_doctype": "Production Plan",
		"relationship_label": "Planned In PP",
		"link_type": "Header Link",
		"source_field": "production_plan",
		"direction": "Both",
		"display_priority": 45,
	},
	{
		"rule_name": "MFG: Work Order from Sales Order",
		"workflow_family": "Shared",
		"source_doctype": "Work Order",
		"target_doctype": "Sales Order",
		"relationship_label": "Made For SO",
		"link_type": "Header Link",
		"source_field": "sales_order",
		"direction": "Both",
		"display_priority": 46,
	},
	{
		"rule_name": "MFG: Work Order from Material Request",
		"workflow_family": "Shared",
		"source_doctype": "Work Order",
		"target_doctype": "Material Request",
		"relationship_label": "Made From MR",
		"link_type": "Header Link",
		"source_field": "material_request",
		"direction": "Both",
		"display_priority": 47,
	},
	{
		"rule_name": "MFG: Job Card from Work Order",
		"workflow_family": "Shared",
		"source_doctype": "Job Card",
		"target_doctype": "Work Order",
		"relationship_label": "Operation For WO",
		"link_type": "Header Link",
		"source_field": "work_order",
		"direction": "Both",
		"display_priority": 48,
	},
	{
		"rule_name": "MFG: Stock Entry from Work Order",
		"workflow_family": "Shared",
		"source_doctype": "Stock Entry",
		"target_doctype": "Work Order",
		"relationship_label": "Moved For WO",
		"link_type": "Header Link",
		"source_field": "work_order",
		"direction": "Both",
		"display_priority": 49,
	},
	{
		"rule_name": "MFG: Stock Entry from Job Card",
		"workflow_family": "Shared",
		"source_doctype": "Stock Entry",
		"target_doctype": "Job Card",
		"relationship_label": "Moved For JC",
		"link_type": "Header Link",
		"source_field": "job_card",
		"direction": "Both",
		"display_priority": 50,
	},
	{
		"rule_name": "MFG: Stock Entry from Stock Entry (Outgoing)",
		"workflow_family": "Shared",
		"source_doctype": "Stock Entry",
		"target_doctype": "Stock Entry",
		"relationship_label": "Transfer From SE",
		"link_type": "Header Link",
		"source_field": "outgoing_stock_entry",
		"direction": "Both",
		"display_priority": 56,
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
			("P2P", "Landed Cost Voucher"),
			("O2C", "Quotation"),
			("O2C", "Sales Order"),
			("O2C", "Delivery Note"),
			("O2C", "Sales Invoice"),
			("Manufacturing", "Production Plan"),
			("Manufacturing", "Work Order"),
			("Manufacturing", "Job Card"),
			("Shared", "Stock Entry"),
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
	changed = False
	if not settings.enabled_doctypes:
		settings.enabled = 1
		settings.max_traversal_depth = 8
		settings.max_nodes = 50
		settings.max_events = 500
		settings.inaccessible_node_policy = "Hide"
		settings.include_comments = 1
		settings.include_activity_log = 1
		settings.include_workflow_logs = 1
		changed = True
	existing_dts = {row.doctype_name for row in (settings.enabled_doctypes or [])}
	for row in DEFAULT_SUPPORTED_DOCTYPES:
		if row["doctype_name"] not in existing_dts and frappe.db.exists("DocType", row["doctype_name"]):
			settings.append("enabled_doctypes", row)
			changed = True
	if changed:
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
