# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

from collections import defaultdict, deque

import frappe
import frappe.permissions
from frappe import _

from frappe_timeline_replay.services.config_service import (
	EXCLUDED_DOCTYPES,
	chunk_list,
	get_enabled_doctypes_map,
	get_relationship_rules,
	get_settings,
	has_read_permission,
)

P2P_REF_DOCTYPES = frozenset(
	{
		"Material Request",
		"Request for Quotation",
		"Supplier Quotation",
		"Purchase Order",
		"Purchase Receipt",
		"Purchase Invoice",
	}
)

O2C_REF_DOCTYPES = frozenset(
	{
		"Quotation",
		"Sales Order",
		"Delivery Note",
		"Sales Invoice",
	}
)


def make_node_id(doctype: str, name: str) -> str:
	return f"{doctype}::{name}"


def parse_node_id(node_id: str) -> tuple[str, str]:
	if "::" not in (node_id or ""):
		frappe.throw(_("Invalid node identifier: {0}").format(node_id))
	dt, name = node_id.split("::", 1)
	return dt, name


def build_journey(doctype: str, name: str, options: dict | None = None) -> dict:
	"""Discover connected P2P/O2C documents from a starting transaction and return graph payload."""
	options = frappe._dict(options or {})
	settings = get_settings()
	if not settings.enabled:
		frappe.throw(_("Interactive Timeline Replay is currently disabled."))

	enabled_map = get_enabled_doctypes_map()
	if doctype in EXCLUDED_DOCTYPES or doctype not in enabled_map:
		frappe.throw(
			_("DocType {0} is not configured for Interactive Timeline Replay.").format(doctype),
			frappe.ValidationError,
		)

	if not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(doctype, name), frappe.DoesNotExistError)

	# Enforce read permission (Role, User Permissions, Company restrictions) on starting document
	start_doc = frappe.get_lazy_doc(doctype, name) if hasattr(frappe, "get_lazy_doc") else frappe.get_doc(doctype, name)
	start_doc.check_permission("read")

	scope = (options.get("scope") or "all").lower()
	if scope not in ("all", "upstream", "downstream"):
		scope = "all"

	max_depth = min(
		settings.max_traversal_depth,
		int(options.get("max_depth") or settings.max_traversal_depth),
	)
	max_nodes = min(
		settings.max_nodes,
		int(options.get("max_nodes") or settings.max_nodes),
	)

	workflow_family = _resolve_workflow_family(doctype, name, enabled_map)
	rules = get_relationship_rules(workflow_family="Both")

	rules_by_source = defaultdict(list)
	rules_by_target = defaultdict(list)
	for rule in rules:
		rules_by_source[rule.source_doctype].append(rule)
		rules_by_target[rule.target_doctype].append(rule)

	start_id = make_node_id(doctype, name)
	nodes_by_id = {}
	edges_by_key = {}
	restricted_placeholders = {}
	truncation_reasons = set()

	# Fetch starting document summary
	start_meta_rows = _fetch_doc_summaries(doctype, [name], enabled_map)
	if start_id not in start_meta_rows:
		frappe.throw(_("Unable to load starting document {0} {1}.").format(doctype, name))

	nodes_by_id[start_id] = {
		**start_meta_rows[start_id],
		"is_start": True,
		"depth": 0,
		"relation_to_start": "start",
	}

	# BFS queue items: (doctype, name, depth)
	# Keep negative lookup caches across BFS levels so missing/restricted docs are checked once
	visited = {(doctype, name)}
	unauthorized_keys = set()
	missing_keys = set()
	frontier = [(doctype, name, 0)]

	while frontier:
		next_candidates = []  # (from_dt, from_name, nbr_dt, nbr_name, edge_info, nbr_depth)
		frontier_by_dt = defaultdict(list)
		depth_by_node = {}
		for dt, dn, depth in frontier:
			if depth >= max_depth:
				truncation_reasons.add("max_depth_reached")
				continue
			frontier_by_dt[dt].append(dn)
			depth_by_node[(dt, dn)] = depth

		if not frontier_by_dt:
			break

		for dt, docnames in frontier_by_dt.items():
			# 1. Traverse Upstream (current node is rule.source_doctype -> finds rule.target_doctype)
			if scope in ("all", "upstream"):
				for rule in rules_by_source.get(dt, []):
					if rule.direction not in ("Upstream", "Both"):
						continue
					rule_max_depth = int(rule.max_traversal_depth or 0)
					eligible_names = [
						dn
						for dn in docnames
						if not rule_max_depth or depth_by_node[(dt, dn)] < rule_max_depth
					]
					if not eligible_names:
						if rule_max_depth:
							truncation_reasons.add("max_depth_reached")
						continue

					discovered = _query_upstream_targets(rule, eligible_names)
					for src_name, target_name in discovered:
						if not target_name:
							continue
						nbr_dt = rule.target_doctype
						if nbr_dt not in enabled_map or nbr_dt in EXCLUDED_DOCTYPES:
							continue
						nbr_depth = depth_by_node[(dt, src_name)] + 1
						edge_info = _build_edge_info(
							from_dt=nbr_dt,
							from_name=target_name,
							to_dt=dt,
							to_name=src_name,
							rule=rule,
						)
						next_candidates.append((dt, src_name, nbr_dt, target_name, edge_info, nbr_depth))

			# 2. Traverse Downstream (current node is rule.target_doctype -> finds rule.source_doctype)
			if scope in ("all", "downstream"):
				for rule in rules_by_target.get(dt, []):
					if rule.direction not in ("Downstream", "Both"):
						continue
					rule_max_depth = int(rule.max_traversal_depth or 0)
					eligible_names = [
						dn
						for dn in docnames
						if not rule_max_depth or depth_by_node[(dt, dn)] < rule_max_depth
					]
					if not eligible_names:
						if rule_max_depth:
							truncation_reasons.add("max_depth_reached")
						continue

					discovered = _query_downstream_sources(rule, eligible_names)
					for target_name, src_name in discovered:
						if not src_name:
							continue
						nbr_dt = rule.source_doctype
						if nbr_dt not in enabled_map or nbr_dt in EXCLUDED_DOCTYPES:
							continue
						nbr_depth = depth_by_node[(dt, target_name)] + 1
						edge_info = _build_edge_info(
							from_dt=dt,
							from_name=target_name,
							to_dt=nbr_dt,
							to_name=src_name,
							rule=rule,
						)
						next_candidates.append((dt, target_name, nbr_dt, src_name, edge_info, nbr_depth))

		if not next_candidates:
			break

		# Group newly discovered candidate nodes for batched existence + permission checks
		unseen_by_dt = defaultdict(set)
		for _cur_dt, _cur_name, nbr_dt, nbr_name, _edge_info, _nbr_depth in next_candidates:
			key = (nbr_dt, nbr_name)
			if key not in visited and key not in unauthorized_keys and key not in missing_keys:
				unseen_by_dt[nbr_dt].add(nbr_name)

		authorized_summaries = {}

		for nbr_dt, nbr_names in unseen_by_dt.items():
			existing_map = _fetch_doc_summaries(nbr_dt, list(nbr_names), enabled_map)
			for nbr_name in nbr_names:
				nid = make_node_id(nbr_dt, nbr_name)
				if nid not in existing_map:
					missing_keys.add((nbr_dt, nbr_name))
					continue
				if _user_can_read(nbr_dt, nbr_name):
					authorized_summaries[(nbr_dt, nbr_name)] = existing_map[nid]
				else:
					unauthorized_keys.add((nbr_dt, nbr_name))

		next_frontier = []
		for cur_dt, cur_name, nbr_dt, nbr_name, edge_info, nbr_depth in next_candidates:
			key = (nbr_dt, nbr_name)
			if key in missing_keys:
				continue

			if key in unauthorized_keys:
				if settings.inaccessible_node_policy == "Restricted Placeholder":
					truncation_reasons.add("restricted_placeholders_shown")
					ph_id = _ensure_restricted_placeholder(
						restricted_placeholders,
						cur_dt,
						cur_name,
						nbr_dt,
						nbr_name,
						nbr_depth,
						edge_info,
						edges_by_key,
					)
				else:
					truncation_reasons.add("restricted_nodes_omitted")
				continue

			# Authorized existing node
			if key not in visited:
				if len(nodes_by_id) >= max_nodes:
					truncation_reasons.add("max_nodes_reached")
					continue
				visited.add(key)
				summary = authorized_summaries.get(key)
				if not summary:
					continue
				nid = summary["node_id"]
				nodes_by_id[nid] = {
					**summary,
					"is_start": False,
					"depth": nbr_depth,
					"relation_to_start": scope,
				}
				next_frontier.append((nbr_dt, nbr_name, nbr_depth))

			# Add edge only if both endpoints are in authorized nodes_by_id
			from_id = edge_info["from_node"]
			to_id = edge_info["to_node"]
			if from_id in nodes_by_id and to_id in nodes_by_id:
				edge_key = (from_id, to_id, edge_info["rule_name"])
				if edge_key not in edges_by_key:
					edges_by_key[edge_key] = edge_info

		frontier = next_frontier

	nodes = sorted(
		nodes_by_id.values(),
		key=lambda n: (n.get("stage_order", 99), n.get("transaction_date") or "", n.get("creation") or "", n["name"]),
	)
	if restricted_placeholders:
		nodes.extend(restricted_placeholders.values())

	edges = sorted(
		edges_by_key.values(),
		key=lambda e: (e.get("display_priority", 99), e["from_node"], e["to_node"]),
	)

	return {
		"start_node": start_id,
		"workflow_family": workflow_family,
		"scope": scope,
		"nodes": nodes,
		"edges": edges,
		"limits": {
			"max_depth": max_depth,
			"max_nodes": max_nodes,
			"node_count": len(nodes_by_id),
			"edge_count": len(edges),
			"is_partial": bool(truncation_reasons),
			"truncation_reasons": sorted(truncation_reasons),
			"inaccessible_node_policy": settings.inaccessible_node_policy,
		},
	}


def _resolve_workflow_family(doctype: str, name: str, enabled_map: dict) -> str:
	cfg = enabled_map.get(doctype)
	if cfg and cfg.workflow_family in ("P2P", "O2C", "Manufacturing"):
		return cfg.workflow_family

	if doctype == "Payment Entry":
		refs = frappe.get_all(
			"Payment Entry Reference",
			filters={"parent": name, "parenttype": "Payment Entry"},
			pluck="reference_doctype",
		)
		has_p2p = any(r in P2P_REF_DOCTYPES for r in refs)
		has_o2c = any(r in O2C_REF_DOCTYPES for r in refs)
		if has_p2p and not has_o2c:
			return "P2P"
		if has_o2c and not has_p2p:
			return "O2C"
		if has_p2p and has_o2c:
			return "Both"
		# Fallback to party_type
		party_type = frappe.db.get_value("Payment Entry", name, "party_type")
		if party_type == "Supplier":
			return "P2P"
		if party_type == "Customer":
			return "O2C"
	return "Both"


def _user_can_read(doctype: str, name: str) -> bool:
	try:
		return has_read_permission(doctype, name)
	except frappe.DoesNotExistError:
		return False


def _ensure_restricted_placeholder(
	placeholders: dict,
	cur_dt: str,
	cur_name: str,
	nbr_dt: str,
	nbr_name: str,
	nbr_depth: int,
	edge_info: dict,
	edges_by_key: dict,
) -> str:
	# Never expose real document name/metadata in placeholder node!
	opaque_key = frappe.generate_hash(f"{nbr_dt}::{nbr_name}", length=10)
	ph_id = f"RESTRICTED::{opaque_key}"
	if ph_id not in placeholders:
		placeholders[ph_id] = {
			"node_id": ph_id,
			"doctype": "Restricted Document",
			"name": "Restricted Linked Document",
			"display_title": _("Restricted Linked Document"),
			"status": "Restricted",
			"docstatus": None,
			"is_restricted": True,
			"is_start": False,
			"depth": nbr_depth,
			"stage_order": 999,
			"history_status": "restricted",
		}
	cur_id = make_node_id(cur_dt, cur_name)
	orig_nbr_id = make_node_id(nbr_dt, nbr_name)
	from_id = ph_id if edge_info["from_node"] == orig_nbr_id else cur_id
	to_id = ph_id if edge_info["to_node"] == orig_nbr_id else cur_id
	edge_key = (from_id, to_id, edge_info["rule_name"])
	if edge_key not in edges_by_key:
		edges_by_key[edge_key] = {
			**edge_info,
			"from_node": from_id,
			"to_node": to_id,
			"is_restricted": True,
		}
	return ph_id


def _build_edge_info(from_dt: str, from_name: str, to_dt: str, to_name: str, rule) -> dict:
	provenance = (
		f"{rule.source_doctype}.{rule.source_child_table}.{rule.source_field}"
		if rule.source_child_table
		else f"{rule.source_doctype}.{rule.source_field}"
	)
	edge_kind = "flow"
	if rule.link_type == "Amendment" or rule.source_field == "amended_from":
		edge_kind = "amendment"
	elif rule.source_field == "return_against":
		edge_kind = "return"

	return {
		"from_node": make_node_id(from_dt, from_name),
		"to_node": make_node_id(to_dt, to_name),
		"label": rule.relationship_label,
		"rule_name": rule.rule_name,
		"provenance": provenance,
		"edge_kind": edge_kind,
		"workflow_family": rule.workflow_family,
		"display_priority": int(rule.display_priority or 10),
	}


def _get_child_doctype(parent_doctype: str, child_table_fieldname: str) -> str | None:
	meta = frappe.get_meta(parent_doctype)
	df = meta.get_field(child_table_fieldname)
	if df and df.fieldtype in ("Table", "Table MultiSelect"):
		return df.options
	return None


def _query_upstream_targets(rule, docnames: list[str]) -> list[tuple[str, str]]:
	"""Given source_doctype docnames, return [(source_name, target_name), ...]."""
	if not docnames:
		return []

	src_dt = rule.source_doctype
	src_field = rule.source_field

	if rule.link_type in ("Header Link", "Amendment"):
		meta = frappe.get_meta(src_dt)
		if not meta.has_field(src_field):
			return []
		out = []
		for chunk in chunk_list(docnames):
			rows = frappe.get_all(
				src_dt,
				filters={"name": ("in", chunk), src_field: ("is", "set")},
				fields=["name", src_field],
			)
			out.extend((r["name"], r[src_field]) for r in rows if r.get(src_field))
		return out

	if rule.link_type in ("Child Table Link", "Child Table Dynamic Link"):
		child_dt = _get_child_doctype(src_dt, rule.source_child_table)
		if not child_dt:
			return []
		child_meta = frappe.get_meta(child_dt)
		if not child_meta.has_field(src_field):
			return []
		dyn_field = rule.dynamic_doctype_field
		if rule.link_type == "Child Table Dynamic Link" and (not dyn_field or not child_meta.has_field(dyn_field)):
			return []
		out = []
		for chunk in chunk_list(docnames):
			filters = {
				"parent": ("in", chunk),
				"parenttype": src_dt,
				src_field: ("is", "set"),
			}
			if rule.link_type == "Child Table Dynamic Link":
				filters[dyn_field] = rule.target_doctype
			rows = frappe.get_all(
				child_dt,
				filters=filters,
				fields=["parent", src_field],
				distinct=True,
			)
			out.extend((r["parent"], r[src_field]) for r in rows if r.get(src_field))
		return out

	return []


def _query_downstream_sources(rule, target_docnames: list[str]) -> list[tuple[str, str]]:
	"""Given target_doctype docnames, return [(target_name, source_name), ...]."""
	if not target_docnames:
		return []

	src_dt = rule.source_doctype
	src_field = rule.source_field

	if rule.link_type in ("Header Link", "Amendment"):
		meta = frappe.get_meta(src_dt)
		if not meta.has_field(src_field):
			return []
		out = []
		for chunk in chunk_list(target_docnames):
			rows = frappe.get_all(
				src_dt,
				filters={src_field: ("in", chunk)},
				fields=["name", src_field],
			)
			out.extend((r[src_field], r["name"]) for r in rows if r.get(src_field))
		return out

	if rule.link_type in ("Child Table Link", "Child Table Dynamic Link"):
		child_dt = _get_child_doctype(src_dt, rule.source_child_table)
		if not child_dt:
			return []
		child_meta = frappe.get_meta(child_dt)
		if not child_meta.has_field(src_field):
			return []
		dyn_field = rule.dynamic_doctype_field
		if rule.link_type == "Child Table Dynamic Link" and (not dyn_field or not child_meta.has_field(dyn_field)):
			return []
		out = []
		for chunk in chunk_list(target_docnames):
			filters = {
				"parenttype": src_dt,
				src_field: ("in", chunk),
			}
			if rule.link_type == "Child Table Dynamic Link":
				filters[dyn_field] = rule.target_doctype
			rows = frappe.get_all(
				child_dt,
				filters=filters,
				fields=["parent", src_field],
				distinct=True,
			)
			out.extend((r[src_field], r["parent"]) for r in rows if r.get(src_field))
		return out

	return []


def _fetch_doc_summaries(doctype: str, names: list[str], enabled_map: dict) -> dict[str, dict]:
	"""Batch-fetch safe node summary metadata for a list of docnames of one DocType."""
	if not names:
		return {}

	meta = frappe.get_meta(doctype)
	candidate_fields = [
		"name",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
		"status",
		"company",
		"transaction_date",
		"posting_date",
		"actual_start_date",
		"planned_start_date",
		"amended_from",
		"is_return",
		"return_against",
		"supplier",
		"supplier_name",
		"customer",
		"customer_name",
		"party_type",
		"party",
		"party_name",
		"grand_total",
		"paid_amount",
		"total_taxes_and_charges",
		"total_incoming_value",
		"total_outgoing_value",
		"total_amount",
		"stock_entry_type",
		"production_item",
		"qty",
		"produced_qty",
		"for_quantity",
		"total_completed_qty",
		"operation",
		"currency",
	]
	fields = [
		f
		for f in candidate_fields
		if f in ("name", "owner", "creation", "modified", "modified_by", "docstatus") or meta.has_field(f)
	]

	rows = []
	for chunk in chunk_list(names):
		rows.extend(
			frappe.get_all(
				doctype,
				filters={"name": ("in", chunk)},
				fields=fields,
			)
		)

	cfg = enabled_map.get(doctype)
	stage_order = cfg.stage_order if cfg else 99
	track_changes = bool(int(meta.track_changes or 0))

	out = {}
	for r in rows:
		nid = make_node_id(doctype, r["name"])
		docstatus = int(r.get("docstatus") or 0)
		status = r.get("status") or _docstatus_label(docstatus)
		tx_date = (
			r.get("posting_date")
			or r.get("transaction_date")
			or r.get("actual_start_date")
			or r.get("planned_start_date")
		)
		tx_date_str = str(tx_date)[:10] if tx_date else None
		party = (
			r.get("supplier_name")
			or r.get("supplier")
			or r.get("customer_name")
			or r.get("customer")
			or r.get("party_name")
			or r.get("party")
			or r.get("stock_entry_type")
			or r.get("production_item")
			or r.get("operation")
		)
		amount = next(
			(
				r.get(f)
				for f in (
					"grand_total",
					"paid_amount",
					"total_taxes_and_charges",
					"total_incoming_value",
					"total_outgoing_value",
					"total_amount",
				)
				if r.get(f) not in (None, "")
			),
			None,
		)
		metric_label = None
		if doctype == "Work Order" and r.get("qty") is not None:
			produced = r.get("produced_qty") or 0
			metric_label = f"{produced:g} / {r.get('qty'):g} qty"
		elif doctype == "Job Card":
			completed = r.get("total_completed_qty") or 0
			total_qty = r.get("for_quantity")
			metric_label = f"{completed:g} / {total_qty:g} qty" if total_qty is not None else f"{completed:g} qty"
		out[nid] = {
			"node_id": nid,
			"doctype": doctype,
			"name": r["name"],
			"display_title": r["name"],
			"status": status,
			"docstatus": docstatus,
			"company": r.get("company"),
			"transaction_date": tx_date_str,
			"party": party,
			"amount": amount,
			"metric_label": metric_label,
			"currency": r.get("currency"),
			"is_return": bool(r.get("is_return")),
			"return_against": r.get("return_against"),
			"amended_from": r.get("amended_from"),
			"owner": r.get("owner"),
			"creation": str(r["creation"]) if r.get("creation") else None,
			"modified_by": r.get("modified_by"),
			"modified": str(r["modified"]) if r.get("modified") else None,
			"track_changes_enabled": track_changes,
			"stage_order": stage_order,
			"workflow_family": cfg.workflow_family if cfg else None,
			"is_restricted": False,
		}
	return out


def _docstatus_label(docstatus: int) -> str:
	return {0: "Draft", 1: "Submitted", 2: "Cancelled"}.get(docstatus, "Unknown")


def _extract_doc_upstream_targets(doc, rules_by_source: dict, enabled_map: dict) -> list[tuple[str, str]]:
	"""Extract direct upstream (target_doctype, target_name) links from an in-memory document."""
	targets = []
	for rule in rules_by_source.get(doc.doctype, []):
		if rule.direction not in ("Upstream", "Both"):
			continue
		nbr_dt = rule.target_doctype
		if nbr_dt not in enabled_map or nbr_dt in EXCLUDED_DOCTYPES:
			continue
		if rule.link_type in ("Header Link", "Amendment"):
			val = doc.get(rule.source_field)
			if val:
				targets.append((nbr_dt, val))
		elif rule.link_type in ("Child Table Link", "Child Table Dynamic Link"):
			for row in doc.get(rule.source_child_table) or []:
				if rule.link_type == "Child Table Dynamic Link":
					dyn_field = rule.dynamic_doctype_field
					if not dyn_field or row.get(dyn_field) != nbr_dt:
						continue
				val = row.get(rule.source_field)
				if val:
					targets.append((nbr_dt, val))
	return targets


def discover_linked_doc_refs(
	doctype: str,
	name: str,
	doc=None,
	max_depth: int = 6,
	max_nodes: int = 50,
) -> list[tuple[str, str]]:
	"""Discover direct and indirect connected P2P/O2C (doctype, name) pairs for internal audit tracking."""
	try:
		enabled_map = get_enabled_doctypes_map()
		rules = get_relationship_rules()
	except Exception:
		return []

	if doctype in EXCLUDED_DOCTYPES or doctype not in enabled_map:
		return []

	rules_by_source = defaultdict(list)
	rules_by_target = defaultdict(list)
	for rule in rules:
		rules_by_source[rule.source_doctype].append(rule)
		rules_by_target[rule.target_doctype].append(rule)

	visited = {(doctype, name)}
	discovered_ordered = []
	frontier = [(doctype, name, 0)]

	# Seed any unsaved in-memory upstream links directly from doc at depth 1
	if doc is not None:
		for nbr_dt, nbr_name in _extract_doc_upstream_targets(doc, rules_by_source, enabled_map):
			key = (nbr_dt, nbr_name)
			if key not in visited and len(discovered_ordered) < max_nodes and frappe.db.exists(nbr_dt, nbr_name):
				visited.add(key)
				discovered_ordered.append(key)
				frontier.append((nbr_dt, nbr_name, 1))

	while frontier and len(discovered_ordered) < max_nodes:
		frontier_by_dt = defaultdict(list)
		depth_by_node = {}
		for dt, dn, depth in frontier:
			if depth >= max_depth:
				continue
			frontier_by_dt[dt].append(dn)
			depth_by_node[(dt, dn)] = depth

		if not frontier_by_dt:
			break

		next_candidates = []
		for dt, docnames in frontier_by_dt.items():
			for rule in rules_by_source.get(dt, []):
				if rule.direction not in ("Upstream", "Both"):
					continue
				nbr_dt = rule.target_doctype
				if nbr_dt not in enabled_map or nbr_dt in EXCLUDED_DOCTYPES:
					continue
				for src_name, target_name in _query_upstream_targets(rule, docnames):
					if target_name:
						next_candidates.append((nbr_dt, target_name, depth_by_node[(dt, src_name)] + 1))

			for rule in rules_by_target.get(dt, []):
				if rule.direction not in ("Downstream", "Both"):
					continue
				nbr_dt = rule.source_doctype
				if nbr_dt not in enabled_map or nbr_dt in EXCLUDED_DOCTYPES:
					continue
				for target_name, src_name in _query_downstream_sources(rule, docnames):
					if src_name:
						next_candidates.append((nbr_dt, src_name, depth_by_node[(dt, target_name)] + 1))

		next_frontier = []
		for nbr_dt, nbr_name, nbr_depth in next_candidates:
			key = (nbr_dt, nbr_name)
			if key in visited or len(discovered_ordered) >= max_nodes:
				continue
			if not frappe.db.exists(nbr_dt, nbr_name):
				continue
			visited.add(key)
			discovered_ordered.append(key)
			next_frontier.append((nbr_dt, nbr_name, nbr_depth))

		frontier = next_frontier

	return discovered_ordered
