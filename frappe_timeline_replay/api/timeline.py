# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _

from frappe_timeline_replay.services.config_service import (
	get_enabled_doctypes_map,
	get_relationship_rules,
	get_replay_action_doctypes,
	get_settings,
)
from frappe_timeline_replay.services.history_service import (
	collect_journey_events,
	get_event_detail as _get_event_detail,
)
from frappe_timeline_replay.services.journey_service import build_journey


def _parse_arg(val, default):
	if val is None or val == "":
		return default
	if isinstance(val, str):
		return json.loads(val)
	return val


@frappe.whitelist()
def get_journey(doctype: str, name: str, options: str | dict | None = None) -> dict:
	"""Build and return permission-checked P2P/O2C document journey graph."""
	parsed_options = _parse_arg(options, {})
	return build_journey(doctype, name, parsed_options)


@frappe.whitelist()
def get_journey_events(nodes: str | list, filters: str | dict | None = None) -> dict:
	"""Return permission-checked, normalized, chronologically sorted events for discovered nodes."""
	parsed_nodes = _parse_arg(nodes, [])
	parsed_filters = _parse_arg(filters, {})
	return collect_journey_events(parsed_nodes, parsed_filters)


@frappe.whitelist()
def get_event_detail(doctype: str, name: str, event_id: str) -> dict:
	"""Return detail, formatted field/child changes, and honest state context for a selected event."""
	return _get_event_detail(doctype, name, event_id)


@frappe.whitelist()
def get_relationship_config(doctype: str | None = None) -> dict:
	"""Return effective settings, enabled starting DocTypes, and active relationship rules."""
	settings = get_settings()
	enabled_map = get_enabled_doctypes_map()
	rules = get_relationship_rules()
	if doctype:
		rules = [r for r in rules if r.source_doctype == doctype or r.target_doctype == doctype]
	return {
		"settings": settings,
		"enabled_doctypes": list(enabled_map.values()),
		"replay_action_doctypes": get_replay_action_doctypes(),
		"rules": rules,
	}


@frappe.whitelist()
def get_replay_journey(
	doctype: str,
	name: str,
	options: str | dict | None = None,
	filters: str | dict | None = None,
) -> dict:
	"""Combined endpoint returning journey graph + normalized events with completeness metadata."""
	parsed_options = _parse_arg(options, {})
	parsed_filters = _parse_arg(filters, {})

	journey = build_journey(doctype, name, parsed_options)
	preauthorized = {n["node_id"]: n for n in journey["nodes"] if not n.get("is_restricted")}
	node_ids = list(preauthorized.keys())
	history = collect_journey_events(node_ids, parsed_filters, preauthorized_nodes=preauthorized)

	# Attach per-node completeness onto graph nodes for direct visual badges
	completeness_map = history.get("node_completeness", {})
	for node in journey["nodes"]:
		if node.get("is_restricted"):
			continue
		comp = completeness_map.get(node["node_id"])
		if comp:
			node["completeness"] = comp

	return {
		"journey": journey,
		"history": history,
	}


@frappe.whitelist()
def get_supported_doctypes() -> list[dict]:
	"""Return configured starting DocTypes sorted by workflow family and stage."""
	enabled_map = get_enabled_doctypes_map()
	return sorted(
		enabled_map.values(),
		key=lambda r: (r.workflow_family, r.stage_order, r.doctype_name),
	)
