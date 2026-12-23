# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import inspect

import frappe
import frappe.permissions

_HAS_PERM_PARAMS = inspect.signature(frappe.permissions.has_permission).parameters
_HAS_PRINT_LOGS = "print_logs" in _HAS_PERM_PARAMS
_HAS_RAISE_EXCEPTION = "raise_exception" in _HAS_PERM_PARAMS


def has_read_permission(doctype: str, name: str) -> bool:
	"""Check document read permission compatibly across Frappe v15 and v16."""
	kwargs = {"doc": name}
	if _HAS_PRINT_LOGS:
		kwargs["print_logs"] = False
	elif _HAS_RAISE_EXCEPTION:
		kwargs["raise_exception"] = False
	return bool(frappe.permissions.has_permission(doctype, "read", **kwargs))


def chunk_list(items, size: int = 500):
	"""Yield fixed-size chunks to keep SQL IN clauses bounded on large historical datasets."""
	seq = list(items)
	for i in range(0, len(seq), size):
		yield seq[i : i + size]

EXCLUDED_DOCTYPES = frozenset(
	{
		"Lead",
		"Opportunity",
		"POS Invoice",
		"Pick List",
		"Project",
		"Timesheet",
		"Subscription",
	}
)

DEFAULT_SUPPORTED_DOCTYPES = [
	# --- Procure-to-Pay (P2P) ---
	{"doctype_name": "Material Request", "workflow_family": "P2P", "stage_order": 10, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Request for Quotation", "workflow_family": "P2P", "stage_order": 20, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Supplier Quotation", "workflow_family": "P2P", "stage_order": 30, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Purchase Order", "workflow_family": "P2P", "stage_order": 40, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Purchase Receipt", "workflow_family": "P2P", "stage_order": 50, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Stock Entry", "workflow_family": "Both", "stage_order": 55, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Landed Cost Voucher", "workflow_family": "P2P", "stage_order": 58, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Purchase Invoice", "workflow_family": "P2P", "stage_order": 60, "enabled": 1, "allow_replay_action": 1},
	# --- Order-to-Cash (O2C) ---
	{"doctype_name": "Quotation", "workflow_family": "O2C", "stage_order": 10, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Sales Order", "workflow_family": "O2C", "stage_order": 20, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Delivery Note", "workflow_family": "O2C", "stage_order": 30, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Sales Invoice", "workflow_family": "O2C", "stage_order": 40, "enabled": 1, "allow_replay_action": 1},
	# --- Manufacturing ---
	{"doctype_name": "Production Plan", "workflow_family": "Manufacturing", "stage_order": 25, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Work Order", "workflow_family": "Manufacturing", "stage_order": 35, "enabled": 1, "allow_replay_action": 1},
	{"doctype_name": "Job Card", "workflow_family": "Manufacturing", "stage_order": 45, "enabled": 1, "allow_replay_action": 1},
	# --- Shared Settlement ---
	{"doctype_name": "Payment Entry", "workflow_family": "Both", "stage_order": 70, "enabled": 1, "allow_replay_action": 1},
]


def get_settings():
	"""Return effective Timeline Replay Settings as a dict-like object."""
	if not frappe.db.table_exists("Singles"):
		return frappe._dict(
			enabled=1,
			max_traversal_depth=8,
			max_nodes=50,
			max_events=500,
			inaccessible_node_policy="Hide",
			include_comments=1,
			include_activity_log=1,
			include_workflow_logs=1,
			enabled_doctypes=[],
		)
	settings = frappe.get_cached_doc("Timeline Replay Settings")
	return frappe._dict(
		enabled=int(settings.enabled if settings.enabled is not None else 1),
		max_traversal_depth=max(1, int(settings.max_traversal_depth or 8)),
		max_nodes=max(1, int(settings.max_nodes or 50)),
		max_events=max(1, int(settings.max_events or 500)),
		inaccessible_node_policy=settings.inaccessible_node_policy or "Hide",
		include_comments=int(settings.include_comments if settings.include_comments is not None else 1),
		include_activity_log=int(settings.include_activity_log if settings.include_activity_log is not None else 1),
		include_workflow_logs=int(settings.include_workflow_logs if settings.include_workflow_logs is not None else 1),
		enabled_doctypes=[
			frappe._dict(
				doctype_name=row.doctype_name,
				workflow_family=row.workflow_family,
				stage_order=int(row.stage_order or 10),
				enabled=int(row.enabled or 0),
				allow_replay_action=int(row.allow_replay_action or 0),
			)
			for row in (settings.enabled_doctypes or [])
		],
	)


def get_enabled_doctypes_map():
	"""Return {doctype: config_row} for all enabled supported DocTypes."""
	settings = get_settings()
	if not settings.enabled:
		return {}
	return {
		row.doctype_name: row
		for row in settings.enabled_doctypes
		if row.enabled and row.doctype_name and row.doctype_name not in EXCLUDED_DOCTYPES
	}


def get_replay_action_doctypes():
	"""Return sorted list of DocTypes where the 'Replay Journey' form action should appear."""
	return sorted(
		dt for dt, cfg in get_enabled_doctypes_map().items() if cfg.allow_replay_action
	)


def get_relationship_rules(workflow_family=None):
	"""Return enabled Timeline Relationship Rule rows ordered by display_priority."""
	if not frappe.db.table_exists("Timeline Relationship Rule"):
		return []

	filters = {"traversal_enabled": 1}
	rules = frappe.get_all(
		"Timeline Relationship Rule",
		filters=filters,
		fields=[
			"name",
			"rule_name",
			"workflow_family",
			"source_doctype",
			"target_doctype",
			"relationship_label",
			"link_type",
			"source_child_table",
			"source_field",
			"dynamic_doctype_field",
			"target_field",
			"direction",
			"traversal_enabled",
			"max_traversal_depth",
			"display_priority",
		],
		order_by="display_priority asc, rule_name asc",
	)

	enabled_dts = set(get_enabled_doctypes_map().keys())
	filtered = []
	for rule in rules:
		if rule.source_doctype in EXCLUDED_DOCTYPES or rule.target_doctype in EXCLUDED_DOCTYPES:
			continue
		if enabled_dts and (rule.source_doctype not in enabled_dts or rule.target_doctype not in enabled_dts):
			continue
		if workflow_family and workflow_family != "Both":
			if rule.workflow_family not in (workflow_family, "Shared"):
				continue
		filtered.append(rule)
	return filtered


def get_event_mappings():
	"""Return {(source_record_type, source_action): normalized_event_type}."""
	if not frappe.db.table_exists("Timeline Event Mapping"):
		return {}
	rows = frappe.get_all(
		"Timeline Event Mapping",
		filters={"enabled": 1},
		fields=["source_record_type", "source_action", "normalized_event_type"],
		order_by="priority asc",
	)
	mapping = {}
	for row in rows:
		key = (row.source_record_type, row.source_action)
		mapping.setdefault(key, row.normalized_event_type)
	return mapping
