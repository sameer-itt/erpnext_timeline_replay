# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import json
from collections import defaultdict

import frappe
import frappe.permissions
from frappe import _
from frappe.utils import cstr, get_datetime, strip_html

from frappe_timeline_replay.services.config_service import (
	EXCLUDED_DOCTYPES,
	chunk_list,
	get_enabled_doctypes_map,
	get_event_mappings,
	get_settings,
	has_read_permission,
)
from frappe_timeline_replay.services.journey_service import make_node_id, parse_node_id

SOURCE_SORT_PRIORITY = {
	"Timeline Audit Event": 5,
	"Document": 10,
	"Version": 20,
	"Comment": 30,
	"Activity Log": 40,
}

EVENT_TYPE_SORT_PRIORITY = {
	"Submitted": 1,
	"Created": 2,
	"Amended": 2,
	"Updated": 3,
	"Comment": 4,
	"Workflow": 4,
	"Activity": 5,
	"Cancelled": 6,
}

DOCSTATUS_LABELS = {0: "Draft", 1: "Submitted", 2: "Cancelled", "0": "Draft", "1": "Submitted", "2": "Cancelled"}

ROW_CONTEXT_FIELDS = (
	"item_code",
	"item_name",
	"reference_doctype",
	"reference_name",
	"qty",
	"rate",
	"amount",
	"allocated_amount",
)


def collect_journey_events(
	node_identifiers: list[str],
	filters: dict | None = None,
	preauthorized_nodes: dict[str, dict] | None = None,
) -> dict:
	"""Collect, permission-check, normalize, and sort historical events for authorized nodes."""
	filters = frappe._dict(filters or {})
	settings = get_settings()
	if not settings.enabled:
		frappe.throw(_("Interactive Timeline Replay is currently disabled."))

	enabled_map = get_enabled_doctypes_map()
	event_mappings = get_event_mappings()

	# Re-validate permissions server-side for every requested node unless pre-verified in the same request
	authorized_by_dt = defaultdict(list)
	preloaded_doc_rows = defaultdict(dict)
	if preauthorized_nodes is not None:
		for nid in node_identifiers or []:
			if not nid or nid.startswith("RESTRICTED::") or nid not in preauthorized_nodes:
				continue
			dt, name = parse_node_id(nid)
			if dt in EXCLUDED_DOCTYPES or dt not in enabled_map:
				continue
			if name not in authorized_by_dt[dt]:
				authorized_by_dt[dt].append(name)
				preloaded_doc_rows[dt][name] = preauthorized_nodes[nid]
	else:
		candidates_by_dt = defaultdict(list)
		for nid in node_identifiers or []:
			if not nid or nid.startswith("RESTRICTED::"):
				continue
			dt, name = parse_node_id(nid)
			if dt in EXCLUDED_DOCTYPES or dt not in enabled_map:
				continue
			if name not in candidates_by_dt[dt]:
				candidates_by_dt[dt].append(name)

		for dt, cand_names in candidates_by_dt.items():
			existing = set()
			for chunk in chunk_list(cand_names):
				existing.update(frappe.get_all(dt, filters={"name": ("in", chunk)}, pluck="name"))
			for name in cand_names:
				if name in existing and has_read_permission(dt, name):
					authorized_by_dt[dt].append(name)

	if not authorized_by_dt:
		return {
			"events": [],
			"node_completeness": {},
			"completeness_summary": {
				"total_nodes": 0,
				"complete_nodes": 0,
				"incomplete_nodes": 0,
				"has_incomplete_history": False,
			},
			"facets": {"doctypes": [], "actors": [], "event_types": []},
			"truncated": False,
		}

	doc_pairs = [(dt, dn) for dt, names in authorized_by_dt.items() for dn in names]
	authorized_pair_set = set(doc_pairs)

	# Cross-DocType batched fetches: 4 queries total instead of 4 per DocType
	audit_events_by_pair = _batch_fetch_audit_events_multi(doc_pairs)
	versions_by_pair = _batch_fetch_versions_multi(doc_pairs)
	comments_by_pair = (
		_batch_fetch_comments_multi(doc_pairs)
		if (settings.include_comments or settings.include_workflow_logs)
		else {}
	)
	activities_by_pair = (
		_batch_fetch_activity_logs_multi(doc_pairs) if settings.include_activity_log else {}
	)

	# Collect child tables referenced by row_changed diffs so we skip querying untouched child tables
	needed_row_ctx_tables = _extract_row_changed_table_fields(audit_events_by_pair, versions_by_pair)

	meta_by_dt = {dt: frappe.get_meta(dt) for dt in authorized_by_dt}
	doc_rows_by_dt = {}
	for dt, names in authorized_by_dt.items():
		if preauthorized_nodes is not None:
			doc_rows_by_dt[dt] = preloaded_doc_rows[dt]
		else:
			doc_rows_by_dt[dt] = _batch_fetch_doc_lifecycle_fields(dt, names, meta_by_dt[dt])

	child_versions_by_pair, row_context_by_name = _batch_fetch_child_versions_and_context_multi(
		authorized_by_dt, meta_by_dt, needed_row_ctx_tables
	)

	all_events = []
	node_completeness = {}

	for dt, names in authorized_by_dt.items():
		meta = meta_by_dt[dt]
		permitted_fields = set(meta.get_permitted_fieldnames(permission_type="read"))
		child_permitted_cache = {}
		doc_rows = doc_rows_by_dt[dt]

		for dn in names:
			doc_row = doc_rows.get(dn)
			if not doc_row:
				continue
			nid = make_node_id(dt, dn)
			pair = (dt, dn)

			doc_events, completeness = _build_events_for_document(
				doctype=dt,
				name=dn,
				meta=meta,
				doc_row=doc_row,
				audit_events=audit_events_by_pair.get(pair, []),
				versions=versions_by_pair.get(pair, []),
				child_versions=child_versions_by_pair.get(pair, []),
				row_context_by_name=row_context_by_name,
				comments=comments_by_pair.get(pair, []),
				activities=activities_by_pair.get(pair, []),
				permitted_fields=permitted_fields,
				child_permitted_cache=child_permitted_cache,
				event_mappings=event_mappings,
				settings=settings,
				authorized_pair_set=authorized_pair_set,
			)
			node_completeness[nid] = completeness
			all_events.extend(doc_events)

	_attach_trigger_affected_summaries(all_events, preauthorized_pairs=authorized_pair_set)

	# Sort chronologically with deterministic causal tie-breaking
	all_events.sort(key=_event_sort_key)

	# Compute facets before applying filters so filter dropdowns reflect the full journey
	facets = {
		"doctypes": sorted({e["source_doctype"] for e in all_events}),
		"actors": sorted({e["actor"] for e in all_events if e.get("actor")}),
		"event_types": sorted({e["event_type"] for e in all_events}),
	}

	filtered_events = _apply_event_filters(all_events, filters)

	truncated = False
	if len(filtered_events) > settings.max_events:
		filtered_events = filtered_events[: settings.max_events]
		truncated = True

	incomplete_nodes = [c for c in node_completeness.values() if c["status"] != "complete_tracking"]
	return {
		"events": filtered_events,
		"node_completeness": node_completeness,
		"completeness_summary": {
			"total_nodes": len(node_completeness),
			"complete_nodes": len(node_completeness) - len(incomplete_nodes),
			"incomplete_nodes": len(incomplete_nodes),
			"has_incomplete_history": bool(incomplete_nodes),
		},
		"facets": facets,
		"total_matching_events": len(filtered_events),
		"truncated": truncated,
	}


def get_event_detail(doctype: str, name: str, event_id: str) -> dict:
	"""Return full detail, field changes, child changes, and honest state context for one event."""
	settings = get_settings()
	if not settings.enabled:
		frappe.throw(_("Interactive Timeline Replay is currently disabled."))

	enabled_map = get_enabled_doctypes_map()
	if doctype in EXCLUDED_DOCTYPES or doctype not in enabled_map:
		frappe.throw(_("DocType {0} is not configured for Interactive Timeline Replay.").format(doctype))

	if not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(doctype, name), frappe.DoesNotExistError)

	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")

	nid = make_node_id(doctype, name)
	result = collect_journey_events([nid])
	events = result["events"]
	completeness = result["node_completeness"].get(nid, {})

	selected = next((e for e in events if e["event_id"] == event_id), None)
	if not selected:
		frappe.throw(_("Event {0} not found for {1} {2}.").format(event_id, doctype, name), frappe.DoesNotExistError)

	meta = frappe.get_meta(doctype)
	permitted_fields = set(meta.get_permitted_fieldnames(permission_type="read"))

	technical_detail = None
	affected_linked_documents = []
	preloaded_audit_snapshot = None
	triggered_by = (selected.get("metadata") or {}).get("triggered_by")
	src_rec = selected.get("source_record") or {}
	if src_rec.get("doctype") == "Version":
		raw_data = frappe.db.get_value("Version", src_rec["name"], "data")
		if raw_data:
			try:
				technical_detail = json.loads(raw_data)
			except Exception:
				technical_detail = raw_data
	elif src_rec.get("doctype") == "Timeline Audit Event":
		raw_row = frappe.db.get_value(
			"Timeline Audit Event",
			src_rec["name"],
			[
				"event_type",
				"sequence_no",
				"event_timestamp",
				"actor",
				"trigger_doctype",
				"trigger_docname",
				"trigger_event",
				"changes_data",
				"snapshot_data",
			],
			as_dict=True,
		)
		if raw_row:
			try:
				raw_row["changes_data"] = json.loads(raw_row.get("changes_data") or "{}")
			except Exception:
				pass
			try:
				parsed_snap = json.loads(raw_row.get("snapshot_data") or "{}")
				raw_row["snapshot_data"] = parsed_snap
				if raw_row.get("snapshot_data") is not None and parsed_snap:
					preloaded_audit_snapshot = parsed_snap
			except Exception:
				pass
			technical_detail = raw_row

		affected_linked_documents = _get_affected_linked_documents(
			trigger_event_name=src_rec["name"],
			trig_doctype=doctype,
			trig_docname=name,
		)

	# Compute honest state-at-this-time analysis (reusing preloaded snapshot to avoid a duplicate DB read)
	state_analysis = _compute_honest_state_analysis(
		doc=doc,
		meta=meta,
		permitted_fields=permitted_fields,
		events=events,
		selected_event=selected,
		completeness=completeness,
		preloaded_audit_snapshot=preloaded_audit_snapshot,
	)

	return {
		"event": selected,
		"completeness": completeness,
		"state_analysis": state_analysis,
		"affected_linked_documents": affected_linked_documents,
		"triggered_by": triggered_by,
		"technical_detail": technical_detail,
	}


def _can_read_linked_doc(doctype: str, name: str, cache: dict | None = None) -> bool:
	if not doctype or not name:
		return False
	key = (doctype, name)
	if cache is not None and key in cache:
		return cache[key]
	allowed = False
	try:
		if frappe.db.exists(doctype, name):
			allowed = has_read_permission(doctype, name)
	except Exception:
		allowed = False
	if cache is not None:
		cache[key] = allowed
	return allowed


def _attach_trigger_affected_summaries(events: list[dict], preauthorized_pairs: set | None = None):
	"""Annotate triggering audit events with permission-checked summary of affected linked documents."""
	audit_names = [
		(e.get("source_record") or {}).get("name")
		for e in events
		if (e.get("source_record") or {}).get("doctype") == "Timeline Audit Event"
		and (e.get("source_record") or {}).get("name")
	]
	if not audit_names or not frappe.db.table_exists("Timeline Audit Event"):
		return

	linked_rows = []
	for chunk in chunk_list(audit_names):
		linked_rows.extend(
			frappe.get_all(
				"Timeline Audit Event",
				filters={"trigger_event": ("in", chunk)},
				fields=["name", "ref_doctype", "docname", "event_type", "event_timestamp", "trigger_event"],
				order_by="event_timestamp asc, sequence_no asc, creation asc",
			)
		)
	if not linked_rows:
		return

	perm_cache = {pair: True for pair in (preauthorized_pairs or ())}
	by_trigger = defaultdict(list)
	for row in linked_rows:
		if not _can_read_linked_doc(row["ref_doctype"], row["docname"], perm_cache):
			continue
		by_trigger[row["trigger_event"]].append(
			{
				"event_id": f"Audit::{row['name']}",
				"doctype": row["ref_doctype"],
				"name": row["docname"],
				"node_id": make_node_id(row["ref_doctype"], row["docname"]),
				"event_type": row.get("event_type") or "Updated",
				"event_timestamp": str(row["event_timestamp"]) if row.get("event_timestamp") else None,
			}
		)

	for ev in events:
		src_rec = ev.get("source_record") or {}
		if src_rec.get("doctype") == "Timeline Audit Event":
			affected = by_trigger.get(src_rec.get("name")) or []
			if affected:
				ev.setdefault("metadata", {})
				ev["metadata"]["affected_linked_docs"] = affected
				ev["metadata"]["affected_linked_count"] = len(affected)


def _get_affected_linked_documents(trigger_event_name: str, trig_doctype: str, trig_docname: str) -> list[dict]:
	"""Return full permission-checked diffs for all linked documents updated by a triggering event."""
	if not trigger_event_name or not frappe.db.table_exists("Timeline Audit Event"):
		return []

	rows = frappe.get_all(
		"Timeline Audit Event",
		filters={"trigger_event": trigger_event_name},
		fields=[
			"name",
			"ref_doctype",
			"docname",
			"event_type",
			"sequence_no",
			"event_timestamp",
			"actor",
			"changes_data",
		],
		order_by="event_timestamp asc, sequence_no asc, creation asc",
	)
	if not rows:
		return []

	perm_cache = {}
	meta_cache = {}
	perm_fields_cache = {}
	child_permitted_cache = {}
	out = []

	for row in rows:
		ldt = row["ref_doctype"]
		ldn = row["docname"]
		if not _can_read_linked_doc(ldt, ldn, perm_cache):
			continue

		if ldt not in meta_cache:
			meta_cache[ldt] = frappe.get_meta(ldt)
			perm_fields_cache[ldt] = set(meta_cache[ldt].get_permitted_fieldnames(permission_type="read"))

		lmeta = meta_cache[ldt]
		lperm = perm_fields_cache[ldt]
		lts = str(row["event_timestamp"]) if row.get("event_timestamp") else None
		lactor = row.get("actor") or None
		try:
			diff_dict = json.loads(row.get("changes_data") or "{}")
		except Exception:
			diff_dict = {}

		parsed = _parse_diff_dict(
			doctype=ldt,
			meta=lmeta,
			data=diff_dict,
			actor=lactor,
			ts=lts,
			permitted_fields=lperm,
			child_permitted_cache=child_permitted_cache,
			row_context_by_name={},
		)
		out.append(
			{
				"event_id": f"Audit::{row['name']}",
				"doctype": ldt,
				"name": ldn,
				"node_id": make_node_id(ldt, ldn),
				"event_type": row.get("event_type") or "Updated",
				"event_timestamp": lts,
				"actor": lactor,
				"trigger_doctype": trig_doctype,
				"trigger_docname": trig_docname,
				"changes": parsed["changes"],
				"child_changes": parsed["child_changes"],
			}
		)

	return out


def _query_by_doc_pairs(
	table_name: str,
	dt_col: str,
	name_col: str,
	fields_sql: str,
	pairs: list[tuple[str, str]],
	order_by_sql: str,
) -> list[dict]:
	"""Run a chunked, ANSI-SQL tuple-IN query across mixed (doctype, name) pairs."""
	if not pairs:
		return []
	results = []
	for chunk in chunk_list(pairs, 500):
		placeholders = ", ".join(["(%s, %s)"] * len(chunk))
		params = [val for pair in chunk for val in pair]
		sql = f"""
			SELECT {fields_sql}
			FROM `{table_name}`
			WHERE ({dt_col}, {name_col}) IN ({placeholders})
			ORDER BY {order_by_sql}
		"""
		results.extend(frappe.db.sql(sql, params, as_dict=True))
	return results


def _batch_fetch_doc_lifecycle_fields(doctype: str, names: list[str], meta) -> dict[str, dict]:
	fields = ["name", "owner", "creation", "modified", "modified_by", "docstatus"]
	if meta.has_field("amended_from"):
		fields.append("amended_from")
	if meta.has_field("status"):
		fields.append("status")
	out = {}
	for chunk in chunk_list(names):
		rows = frappe.get_all(doctype, filters={"name": ("in", chunk)}, fields=fields)
		for r in rows:
			out[r["name"]] = r
	return out


def _batch_fetch_audit_events_multi(doc_pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list]:
	"""Fetch audit events for all journey docs without transferring giant snapshot_data JSON blobs."""
	grouped = defaultdict(list)
	if not doc_pairs or not frappe.db.table_exists("Timeline Audit Event"):
		return grouped
	rows = _query_by_doc_pairs(
		table_name="tabTimeline Audit Event",
		dt_col="ref_doctype",
		name_col="docname",
		fields_sql=(
			"`name`, `ref_doctype`, `docname`, `event_type`, `sequence_no`, "
			"`event_timestamp`, `actor`, `trigger_doctype`, `trigger_docname`, "
			"`trigger_event`, `changes_data`, "
			"CASE WHEN `snapshot_data` IS NOT NULL AND `snapshot_data` != '' THEN 1 ELSE 0 END AS `has_snapshot`"
		),
		pairs=doc_pairs,
		order_by_sql="`sequence_no` asc, `event_timestamp` asc, `creation` asc",
	)
	for r in rows:
		grouped[(r["ref_doctype"], r["docname"])].append(r)
	return grouped


def _batch_fetch_versions_multi(doc_pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list]:
	grouped = defaultdict(list)
	if not doc_pairs:
		return grouped
	rows = _query_by_doc_pairs(
		table_name="tabVersion",
		dt_col="ref_doctype",
		name_col="docname",
		fields_sql="`name`, `ref_doctype`, `docname`, `owner`, `creation`, `data`",
		pairs=doc_pairs,
		order_by_sql="`creation` asc, `name` asc",
	)
	for r in rows:
		grouped[(r["ref_doctype"], r["docname"])].append(r)
	return grouped


def _extract_row_changed_table_fields(
	audit_events_by_pair: dict, versions_by_pair: dict
) -> dict[str, set[str]]:
	"""Pre-scan parent diff payloads to discover child tables that actually need row context."""
	needed = defaultdict(set)
	for (dt, _dn), rows in versions_by_pair.items():
		for ver in rows:
			raw = ver.get("data")
			if not raw or "row_changed" not in raw:
				continue
			try:
				payload = json.loads(raw)
			except Exception:
				continue
			for item in payload.get("row_changed") or []:
				if isinstance(item, (list, tuple)) and item:
					needed[dt].add(item[0])

	for (dt, _dn), rows in audit_events_by_pair.items():
		for tae in rows:
			raw = tae.get("changes_data")
			if not raw or "row_changed" not in raw:
				continue
			try:
				payload = json.loads(raw)
			except Exception:
				continue
			for item in payload.get("row_changed") or []:
				if isinstance(item, (list, tuple)) and item:
					needed[dt].add(item[0])
	return needed


def _batch_fetch_child_versions_and_context_multi(
	authorized_by_dt: dict[str, list[str]],
	meta_by_dt: dict,
	needed_row_ctx_tables: dict[str, set[str]],
) -> tuple[dict[tuple[str, str], list], dict[str, dict]]:
	"""Fetch only child tables with track_changes or referenced row_changed diffs, batching child Versions into one query."""
	child_versions_by_pair = defaultdict(list)
	row_context_by_name = {}
	child_ver_lookup = {}  # (child_dt, child_name) -> (parent_dt, parent_name, table_field, table_label)

	for parent_doctype, parent_names in authorized_by_dt.items():
		if not parent_names:
			continue
		meta = meta_by_dt[parent_doctype]
		needed_tables = needed_row_ctx_tables.get(parent_doctype, set())

		for table_df in meta.get_table_fields():
			child_dt = table_df.options
			if not child_dt:
				continue
			child_meta = frappe.get_meta(child_dt)
			has_track = bool(int(child_meta.track_changes or 0))
			needs_ctx = table_df.fieldname in needed_tables
			if not has_track and not needs_ctx:
				continue

			context_fields = [f for f in ROW_CONTEXT_FIELDS if child_meta.has_field(f)]
			fetch_fields = ["name", "parent", "idx", *context_fields]
			child_rows = []
			for chunk in chunk_list(parent_names):
				child_rows.extend(
					frappe.get_all(
						child_dt,
						filters={"parent": ("in", chunk), "parenttype": parent_doctype},
						fields=fetch_fields,
					)
				)
			if not child_rows:
				continue

			table_label = _(table_df.label) if table_df.label else table_df.fieldname
			for cr in child_rows:
				parts = [f"{k}: {cr[k]}" for k in context_fields if cr.get(k) not in (None, "")]
				row_context_by_name[cr["name"]] = {
					"idx": cr.get("idx"),
					"context": ", ".join(parts[:4]),
					"table_field": table_df.fieldname,
					"table_label": table_label,
					"child_doctype": child_dt,
				}
				if has_track:
					child_ver_lookup[(child_dt, cr["name"])] = (
						parent_doctype,
						cr["parent"],
						table_df.fieldname,
						table_label,
					)

	if child_ver_lookup:
		child_pairs = list(child_ver_lookup.keys())
		ver_rows = _query_by_doc_pairs(
			table_name="tabVersion",
			dt_col="ref_doctype",
			name_col="docname",
			fields_sql="`name`, `ref_doctype`, `docname`, `owner`, `creation`, `data`",
			pairs=child_pairs,
			order_by_sql="`creation` asc, `name` asc",
		)
		for vr in ver_rows:
			info = child_ver_lookup.get((vr["ref_doctype"], vr["docname"]))
			if info:
				parent_dt, parent_name, table_field, table_label = info
				child_versions_by_pair[(parent_dt, parent_name)].append(
					{
						**vr,
						"_table_field": table_field,
						"_table_label": table_label,
					}
				)

	return child_versions_by_pair, row_context_by_name


def _batch_fetch_comments_multi(doc_pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list]:
	grouped = defaultdict(list)
	if not doc_pairs:
		return grouped
	rows = _query_by_doc_pairs(
		table_name="tabComment",
		dt_col="reference_doctype",
		name_col="reference_name",
		fields_sql=(
			"`name`, `reference_doctype`, `reference_name`, `owner`, `creation`, "
			"`comment_type`, `comment_by`, `subject`, `content`"
		),
		pairs=doc_pairs,
		order_by_sql="`creation` asc, `name` asc",
	)
	for r in rows:
		grouped[(r["reference_doctype"], r["reference_name"])].append(r)
	return grouped


def _batch_fetch_activity_logs_multi(doc_pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list]:
	grouped = defaultdict(list)
	if not doc_pairs:
		return grouped
	rows = _query_by_doc_pairs(
		table_name="tabActivity Log",
		dt_col="reference_doctype",
		name_col="reference_name",
		fields_sql=(
			"`name`, `reference_doctype`, `reference_name`, `owner`, `user`, "
			"`creation`, `subject`, `operation`, `status`"
		),
		pairs=doc_pairs,
		order_by_sql="`creation` asc, `name` asc",
	)
	for r in rows:
		grouped[(r["reference_doctype"], r["reference_name"])].append(r)
	return grouped


def _build_events_for_document(
	doctype: str,
	name: str,
	meta,
	doc_row: dict,
	audit_events: list,
	versions: list,
	child_versions: list,
	row_context_by_name: dict,
	comments: list,
	activities: list,
	permitted_fields: set,
	child_permitted_cache: dict,
	event_mappings: dict,
	settings,
	authorized_pair_set: set | None = None,
) -> tuple[list[dict], dict]:
	nid = make_node_id(doctype, name)
	events = []
	track_changes_enabled = bool(int(meta.track_changes or 0))
	docstatus = int(doc_row.get("docstatus") or 0)
	amended_from = doc_row.get("amended_from")
	creation_ts = str(doc_row["creation"]) if doc_row.get("creation") else None
	owner = doc_row.get("owner") or None
	mod_ts = str(doc_row["modified"]) if doc_row.get("modified") else None
	mod_actor = doc_row.get("modified_by") or None

	# 1. Inspect Timeline Audit Events (captured on_submit / on_update_after_submit / on_cancel)
	audit_submit_rows = [a for a in audit_events if a.get("event_type") == "Submitted"]
	audit_update_rows = [a for a in audit_events if a.get("event_type") == "Updated"]
	audit_cancel_rows = [a for a in audit_events if a.get("event_type") == "Cancelled"]
	has_submit_audit = bool(audit_submit_rows)
	has_cancel_audit = bool(audit_cancel_rows)

	# 2. Parse parent Version events to check submit/cancel/update presence
	parsed_versions = []
	has_submit_version = False
	has_cancel_version = False
	has_insert_version = False
	version_submit_ts = None
	submit_ver_idx = None

	for idx, ver in enumerate(versions):
		ver_ts = str(ver["creation"]) if ver.get("creation") else None
		ver_actor = ver.get("owner") or None
		parsed = _parse_version_record(
			doctype=doctype,
			meta=meta,
			ver=ver,
			permitted_fields=permitted_fields,
			child_permitted_cache=child_permitted_cache,
			row_context_by_name=row_context_by_name,
		)
		if parsed["is_insert"]:
			has_insert_version = True
		if parsed["became_submitted"]:
			has_submit_version = True
			if version_submit_ts is None:
				version_submit_ts = ver_ts
				submit_ver_idx = idx
		if parsed["became_cancelled"]:
			has_cancel_version = True
		parsed_versions.append((ver, ver_ts, ver_actor, parsed))

	# Determine submission timestamp for submitted docs (Submission MUST be first event)
	actual_submit_ts = None
	if has_submit_audit:
		actual_submit_ts = str(audit_submit_rows[0]["event_timestamp"])
	elif has_submit_version:
		actual_submit_ts = version_submit_ts

	# For Draft documents (docstatus == 0), Creation / Amendment is the first event
	if docstatus == 0:
		if amended_from:
			events.append(
				_make_event(
					event_id=f"Lifecycle::{doctype}::{name}::Amended",
					source_doctype=doctype,
					source_name=name,
					node_id=nid,
					event_type=_map_event_type(event_mappings, "Document Lifecycle", "Amended", "Amended"),
					event_timestamp=creation_ts,
					timestamp_status="recorded" if creation_ts else "unavailable",
					actor=owner,
					actor_status="recorded" if owner else "unavailable",
					summary=_("Amended from {0}").format(amended_from),
					changes=[
						{
							"field": "amended_from",
							"label": _("Amended From"),
							"old_value": None,
							"new_value": amended_from,
							"changed_by": owner,
							"changed_at": creation_ts,
							"restricted": False,
							"is_coercion_noise": False,
						}
					],
					source_record={"doctype": "Document", "name": name},
					confidence="complete" if (creation_ts and owner) else "partial",
					confidence_reason=_("Explicitly recorded in document creation and amendment metadata."),
				)
			)
		else:
			events.append(
				_make_event(
					event_id=f"Lifecycle::{doctype}::{name}::Created",
					source_doctype=doctype,
					source_name=name,
					node_id=nid,
					event_type=_map_event_type(event_mappings, "Document Lifecycle", "Created", "Created"),
					event_timestamp=creation_ts,
					timestamp_status="recorded" if creation_ts else "unavailable",
					actor=owner,
					actor_status="recorded" if owner else "unavailable",
					summary=_("Document created"),
					changes=[],
					source_record={"doctype": "Document", "name": name},
					confidence="complete" if (creation_ts and owner) else "partial",
					confidence_reason=_("Explicitly recorded in document creation metadata."),
				)
			)

	# 3. Emit Timeline Audit Events (actual submission + sequential post-submit updates + cancel)
	trigger_perm_cache = {pair: True for pair in (authorized_pair_set or ())}
	for tae in audit_events:
		tae_ts = str(tae["event_timestamp"]) if tae.get("event_timestamp") else None
		tae_actor = tae.get("actor") or None
		raw_action = tae.get("event_type") or "Updated"
		try:
			diff_dict = json.loads(tae.get("changes_data") or "{}")
		except Exception:
			diff_dict = {}
		parsed_diff = _parse_diff_dict(
			doctype=doctype,
			meta=meta,
			data=diff_dict,
			actor=tae_actor,
			ts=tae_ts,
			permitted_fields=permitted_fields,
			child_permitted_cache=child_permitted_cache,
			row_context_by_name=row_context_by_name,
		)

		triggered_by = None
		trig_dt = tae.get("trigger_doctype")
		trig_dn = tae.get("trigger_docname")
		trig_ev = tae.get("trigger_event")
		if trig_dt and trig_dn:
			if _can_read_linked_doc(trig_dt, trig_dn, trigger_perm_cache):
				triggered_by = {
					"doctype": trig_dt,
					"name": trig_dn,
					"node_id": make_node_id(trig_dt, trig_dn),
					"event_id": f"Audit::{trig_ev}" if trig_ev else None,
					"restricted": False,
				}
			else:
				triggered_by = {
					"doctype": "Restricted Document",
					"name": "Restricted Linked Document",
					"node_id": None,
					"event_id": None,
					"restricted": True,
				}

		if raw_action == "Submitted":
			summary = (
				_("Document submitted (amended from {0})").format(amended_from)
				if amended_from
				else _("Document submitted — initial state captured")
			)
		elif raw_action == "Cancelled":
			summary = _("Document cancelled")
		else:
			summary = _build_version_summary(
				"Updated", parsed_diff["changes"], parsed_diff["child_changes"], {}
			)

		ev_meta = {
			"has_snapshot": bool(tae.get("has_snapshot") if "has_snapshot" in tae else tae.get("snapshot_data")),
			"sequence_no": tae.get("sequence_no"),
		}
		if triggered_by:
			ev_meta["triggered_by"] = triggered_by

		events.append(
			_make_event(
				event_id=f"Audit::{tae['name']}",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=_map_event_type(event_mappings, "Document Lifecycle", raw_action, raw_action),
				event_timestamp=tae_ts,
				timestamp_status="recorded" if tae_ts else "unavailable",
				actor=tae_actor,
				actor_status="recorded" if tae_actor else "unavailable",
				summary=summary,
				changes=parsed_diff["changes"],
				child_changes=parsed_diff["child_changes"],
				source_record={
					"doctype": "Timeline Audit Event",
					"name": tae["name"],
					"sequence_no": int(tae.get("sequence_no") or 1),
				},
				confidence="complete" if (tae_ts and tae_actor) else "partial",
				confidence_reason=_("Explicitly recorded in Timeline Audit Event ({0}, sequence #{1}).").format(
					tae["name"], tae.get("sequence_no") or 1
				),
				metadata=ev_meta,
			)
		)

	# 4. Emit Version events (skipping duplicates covered by TAE and pre-submit draft noise on submitted docs)
	parent_update_events = []
	for ver_idx, (ver, ver_ts, ver_actor, parsed) in enumerate(parsed_versions):
		if parsed["became_submitted"]:
			if has_submit_audit:
				continue
			raw_action = "Submitted"
		elif parsed["became_cancelled"]:
			if has_cancel_audit:
				continue
			raw_action = "Cancelled"
		elif parsed["is_insert"]:
			if docstatus >= 1:
				continue
			raw_action = "Created"
		else:
			# On submitted documents, skip pre-submit Draft edits so Submission is strictly the first event
			if docstatus >= 1:
				if submit_ver_idx is not None and ver_idx <= submit_ver_idx:
					continue
				if actual_submit_ts and ver_ts and _ts_diff_seconds(ver_ts, actual_submit_ts) < 0:
					continue
			# Skip Version Updated if already captured by Timeline Audit Event within 3 seconds
			if _matches_audit_event(ver_ts, ver_actor, audit_update_rows):
				continue
			raw_action = "Updated"

		event_type = _map_event_type(event_mappings, "Version", raw_action, raw_action)
		summary = _build_version_summary(raw_action, parsed["changes"], parsed["child_changes"], parsed["metadata"])
		if raw_action == "Submitted" and amended_from:
			summary = _("Document submitted (amended from {0})").format(amended_from)

		ev = _make_event(
			event_id=f"Version::{ver['name']}",
			source_doctype=doctype,
			source_name=name,
			node_id=nid,
			event_type=event_type,
			event_timestamp=ver_ts,
			timestamp_status="recorded" if ver_ts else "unavailable",
			actor=ver_actor,
			actor_status="recorded" if ver_actor else "unavailable",
			summary=summary,
			changes=parsed["changes"],
			child_changes=parsed["child_changes"],
			source_record={"doctype": "Version", "name": ver["name"]},
			confidence="complete" if (ver_ts and ver_actor) else "partial",
			confidence_reason=_("Explicitly recorded in Version audit log ({0}).").format(ver["name"]),
			metadata=parsed["metadata"],
		)
		events.append(ev)
		if raw_action == "Updated":
			parent_update_events.append(ev)

	# 4b. Standalone Child-Row Version events: merge into nearby parent Update event or emit standalone
	for cver in child_versions:
		c_ts = str(cver["creation"]) if cver.get("creation") else None
		c_actor = cver.get("owner") or None
		if docstatus >= 1 and actual_submit_ts and c_ts and _ts_diff_seconds(c_ts, actual_submit_ts) < 0:
			continue
		if _matches_audit_event(c_ts, c_actor, audit_update_rows):
			continue
		child_event = _parse_child_version_record(
			parent_doctype=doctype,
			cver=cver,
			child_permitted_cache=child_permitted_cache,
			row_context_by_name=row_context_by_name,
		)
		if not child_event:
			continue

		# Merge into parent Updated Version within 2s by same actor if one exists
		merged_into = _find_nearby_parent_event(c_ts, c_actor, parent_update_events, window_seconds=2.5)
		if merged_into:
			_merge_child_changes_into_event(merged_into, child_event["child_changes"])
			continue

		events.append(
			_make_event(
				event_id=f"Version::{cver['name']}",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=_map_event_type(event_mappings, "Version", "Updated", "Updated"),
				event_timestamp=c_ts,
				timestamp_status="recorded" if c_ts else "unavailable",
				actor=c_actor,
				actor_status="recorded" if c_actor else "unavailable",
				summary=child_event["summary"],
				changes=[],
				child_changes=child_event["child_changes"],
				source_record={
					"doctype": "Version",
					"name": cver["name"],
					"child_doctype": cver["ref_doctype"],
					"child_name": cver["docname"],
				},
				confidence="complete" if (c_ts and c_actor) else "partial",
				confidence_reason=_("Explicitly recorded in child-table Version audit log ({0}).").format(
					cver["name"]
				),
				metadata=child_event["metadata"],
			)
		)

	# 5. Inferred submission ONLY when no actual submission event exists (neither TAE nor Version)
	inferred_submit_ts = None
	if docstatus >= 1 and not has_submit_audit and not has_submit_version:
		# Use earliest initial-status Comment near creation, or creation timestamp (NEVER doc.modified,
		# which gets overwritten by downstream transactions and breaks chronological order)
		initial_label_ts = _find_initial_submit_comment_ts(comments, creation_ts)
		inferred_submit_ts = initial_label_ts or creation_ts
		inferred_actor = owner if (docstatus == 1 or creation_ts == inferred_submit_ts) else mod_actor
		inferred_reason = (
			_(
				"Inferred from current docstatus (Submitted): Track Changes was disabled on {0} when this document was submitted, so no Version/Audit submission record exists. Initial submission time is anchored to document creation/initial status timestamp."
			).format(doctype)
			if not track_changes_enabled
			else _(
				"Inferred from current docstatus (Submitted): No matching Version or Audit record was found for submission (change tracking may have been enabled partway through or records removed)."
			)
		)
		events.append(
			_make_event(
				event_id=f"Lifecycle::{doctype}::{name}::SubmittedInferred",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=_map_event_type(event_mappings, "Document Lifecycle", "Submitted", "Submitted"),
				event_timestamp=inferred_submit_ts,
				timestamp_status="inferred" if inferred_submit_ts else "unavailable",
				actor=inferred_actor,
				actor_status="inferred" if inferred_actor else "unavailable",
				summary=_("Submitted (inferred from current docstatus; no Version record captured)"),
				changes=[],
				source_record={"doctype": "Document", "name": name},
				confidence="inferred",
				confidence_reason=inferred_reason,
			)
		)
		actual_submit_ts = inferred_submit_ts

	# 6. Comment / Workflow / Info events (suppress submit-time Label comment coinciding with Submitted)
	for c in comments:
		ctype = c.get("comment_type") or "Comment"
		if ctype == "Like":
			continue
		if ctype == "Workflow" and not settings.include_workflow_logs:
			continue
		if ctype != "Workflow" and not settings.include_comments:
			continue

		c_ts = str(c["creation"]) if c.get("creation") else None
		if (
			ctype == "Label"
			and docstatus >= 1
			and actual_submit_ts
			and c_ts
			and abs(_ts_diff_seconds(c_ts, actual_submit_ts)) <= 3.0
		):
			# Suppress redundant submit-time status label coinciding with the Submitted event
			continue

		c_actor = c.get("owner") or c.get("comment_by") or None
		event_type = _map_event_type(event_mappings, "Comment", ctype, "Comment" if ctype == "Comment" else "Activity")
		text_content = strip_html(cstr(c.get("content") or "")).strip()
		if len(text_content) > 220:
			text_content = text_content[:217] + "..."
		summary = text_content or c.get("subject") or f"{ctype}"

		events.append(
			_make_event(
				event_id=f"Comment::{c['name']}",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=event_type,
				event_timestamp=c_ts,
				timestamp_status="recorded" if c_ts else "unavailable",
				actor=c_actor,
				actor_status="recorded" if c_actor else "unavailable",
				summary=summary,
				changes=[],
				source_record={"doctype": "Comment", "name": c["name"], "sub_type": ctype},
				confidence="complete" if (c_ts and c_actor) else "partial",
				confidence_reason=_("Explicitly recorded as a {0} entry ({1}).").format(ctype, c["name"]),
			)
		)

	# 7. Activity Log events
	for act in activities:
		a_ts = str(act["creation"]) if act.get("creation") else None
		a_actor = act.get("user") or act.get("owner") or None
		action = act.get("operation") or act.get("status") or "*"
		event_type = _map_event_type(event_mappings, "Activity Log", action, None)
		if not event_type:
			event_type = _map_event_type(event_mappings, "Activity Log", "*", "Activity")
		summary = strip_html(cstr(act.get("subject") or act.get("operation") or _("Activity recorded"))).strip()
		events.append(
			_make_event(
				event_id=f"ActivityLog::{act['name']}",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=event_type,
				event_timestamp=a_ts,
				timestamp_status="recorded" if a_ts else "unavailable",
				actor=a_actor,
				actor_status="recorded" if a_actor else "unavailable",
				summary=summary,
				changes=[],
				source_record={"doctype": "Activity Log", "name": act["name"]},
				confidence="complete" if (a_ts and a_actor) else "partial",
				confidence_reason=_("Explicitly recorded in Activity Log ({0}).").format(act["name"]),
			)
		)

	# 8. Inferred cancellation ONLY when no actual cancellation event exists
	if docstatus == 2 and not has_cancel_audit and not has_cancel_version:
		inferred_reason = (
			_(
				"Inferred from current docstatus (Cancelled): Track Changes is disabled on {0}, so no Version audit record was created when cancelled. Timestamp and actor are approximated from the document's modified metadata."
			).format(doctype)
			if not track_changes_enabled
			else _(
				"Inferred from current docstatus (Cancelled): No matching Version record was found for cancellation (change tracking may have been enabled partway through or Version records removed). Timestamp and actor are approximated from modified metadata."
			)
		)
		events.append(
			_make_event(
				event_id=f"Lifecycle::{doctype}::{name}::CancelledInferred",
				source_doctype=doctype,
				source_name=name,
				node_id=nid,
				event_type=_map_event_type(event_mappings, "Document Lifecycle", "Cancelled", "Cancelled"),
				event_timestamp=mod_ts,
				timestamp_status="inferred" if mod_ts else "unavailable",
				actor=mod_actor,
				actor_status="inferred" if mod_actor else "unavailable",
				summary=_("Cancelled (inferred from current docstatus; no Version record captured)"),
				changes=[],
				source_record={"doctype": "Document", "name": name},
				confidence="inferred",
				confidence_reason=inferred_reason,
			)
		)

	# Guarantee per-document invariant: for submitted docs, Submitted is ALWAYS the first event
	if docstatus >= 1:
		_enforce_submit_first_for_document(events)

	completeness = _assess_node_completeness(
		doctype=doctype,
		meta=meta,
		doc_row=doc_row,
		versions=versions,
		has_submit_audit=has_submit_audit,
		has_cancel_audit=has_cancel_audit,
		has_submit_version=has_submit_version,
		has_cancel_version=has_cancel_version,
		has_insert_version=has_insert_version,
	)

	return events, completeness


def _ts_diff_seconds(ts_a: str | None, ts_b: str | None) -> float:
	if not ts_a or not ts_b:
		return 999999.0
	try:
		return (get_datetime(ts_a) - get_datetime(ts_b)).total_seconds()
	except Exception:
		return 999999.0


def _matches_audit_event(ts: str | None, actor: str | None, audit_rows: list) -> bool:
	if not ts or not audit_rows:
		return False
	for a in audit_rows:
		a_ts = str(a["event_timestamp"]) if a.get("event_timestamp") else None
		a_actor = a.get("actor")
		if (not actor or not a_actor or actor == a_actor) and abs(_ts_diff_seconds(ts, a_ts)) <= 3.0:
			return True
	return False


def _find_nearby_parent_event(ts: str | None, actor: str | None, parent_events: list, window_seconds: float = 2.5):
	if not ts or not parent_events:
		return None
	for pev in parent_events:
		p_ts = pev.get("event_timestamp")
		p_actor = pev.get("actor")
		if (not actor or not p_actor or actor == p_actor) and abs(_ts_diff_seconds(ts, p_ts)) <= window_seconds:
			return pev
	return None


def _merge_child_changes_into_event(parent_ev: dict, extra_child_changes: dict):
	target_rows = parent_ev["child_changes"]["row_changed"]
	for new_rc in extra_child_changes.get("row_changed") or []:
		existing = next(
			(
				r
				for r in target_rows
				if r["table_field"] == new_rc["table_field"] and r["row_name"] == new_rc["row_name"]
			),
			None,
		)
		if existing:
			existing_fields = {c["field"] for c in existing["changes"]}
			for c in new_rc["changes"]:
				if c["field"] not in existing_fields:
					existing["changes"].insert(0, c)
					existing_fields.add(c["field"])
		else:
			target_rows.append(new_rc)


def _find_initial_submit_comment_ts(comments: list, creation_ts: str | None) -> str | None:
	for c in comments:
		if (c.get("comment_type") or "") == "Label" and c.get("creation"):
			c_ts = str(c["creation"])
			if not creation_ts or abs(_ts_diff_seconds(c_ts, creation_ts)) <= 10.0:
				return c_ts
	return None


def _enforce_submit_first_for_document(events: list[dict]):
	submit_ev = next((e for e in events if e["event_type"] == "Submitted"), None)
	if not submit_ev:
		return
	sub_ts = submit_ev.get("event_timestamp")
	for ev in events:
		if ev is submit_ev:
			continue
		ev_ts = ev.get("event_timestamp")
		if sub_ts and ev_ts and ev_ts < sub_ts:
			# Ensure any concurrent submit-time events don't precede Submitted
			ev["event_timestamp"] = sub_ts


def _assess_node_completeness(
	doctype: str,
	meta,
	doc_row: dict,
	versions: list,
	has_submit_audit: bool,
	has_cancel_audit: bool,
	has_submit_version: bool,
	has_cancel_version: bool,
	has_insert_version: bool,
) -> dict:
	track_changes_enabled = bool(int(meta.track_changes or 0))
	docstatus = int(doc_row.get("docstatus") or 0)
	version_count = len(versions)
	has_submit = has_submit_audit or has_submit_version
	has_cancel = has_cancel_audit or has_cancel_version

	modified_after_create = False
	if doc_row.get("creation") and doc_row.get("modified"):
		try:
			delta = (get_datetime(doc_row["modified"]) - get_datetime(doc_row["creation"])).total_seconds()
			modified_after_create = delta > 2.0
		except Exception:
			modified_after_create = False

	if has_submit_audit and (docstatus != 2 or has_cancel):
		status = "complete_tracking"
		message = _("Timeline audit tracking captured submission and post-submit updates for {0}.").format(
			doctype
		)
	elif not track_changes_enabled and version_count == 0 and not has_submit_audit:
		status = "tracking_disabled"
		message = _(
			"Change tracking (Version) is disabled on {0}. Only document metadata, comments, and activity logs are available."
		).format(doctype)
	elif (docstatus >= 1 and not has_submit) or (docstatus == 2 and not has_cancel):
		status = "partial_history"
		message = _(
			"Version history is incomplete for {0} {1}: lifecycle transitions exist without matching Version records (tracking may have been enabled partway through or records removed)."
		).format(doctype, doc_row["name"])
	elif version_count == 0 and modified_after_create and not has_submit_audit:
		status = "partial_history"
		message = _(
			"Document was modified after creation, but no Version change records exist for the modifications."
		)
	else:
		status = "complete_tracking"
		message = _("Version tracking is active for {0}.").format(doctype)

	return {
		"doctype": doctype,
		"name": doc_row["name"],
		"track_changes_enabled": track_changes_enabled,
		"version_count": version_count,
		"status": status,
		"message": message,
		"can_derive_field_state": status == "complete_tracking",
	}


def _is_zero_null_coercion(old_val, new_val) -> bool:
	zero_vals = (0, 0.0, "0", "0.0")
	empty_vals = (None, "")
	return (old_val in zero_vals and new_val in empty_vals) or (
		old_val in empty_vals and new_val in zero_vals
	)


def _parse_version_record(
	doctype: str,
	meta,
	ver: dict,
	permitted_fields: set,
	child_permitted_cache: dict,
	row_context_by_name: dict | None = None,
) -> dict:
	ver_ts = str(ver["creation"]) if ver.get("creation") else None
	ver_actor = ver.get("owner") or None
	try:
		data = json.loads(ver.get("data") or "{}")
	except Exception:
		data = {}

	return _parse_diff_dict(
		doctype=doctype,
		meta=meta,
		data=data,
		actor=ver_actor,
		ts=ver_ts,
		permitted_fields=permitted_fields,
		child_permitted_cache=child_permitted_cache,
		row_context_by_name=row_context_by_name,
	)


def _parse_diff_dict(
	doctype: str,
	meta,
	data: dict,
	actor: str | None,
	ts: str | None,
	permitted_fields: set,
	child_permitted_cache: dict,
	row_context_by_name: dict | None = None,
) -> dict:
	data = data or {}
	ver_ts = ts
	ver_actor = actor
	row_context_by_name = row_context_by_name or {}

	is_insert = bool(data.get("updater_reference") and "changed" not in data and "creation" in data)
	became_submitted = False
	became_cancelled = False

	changes = []
	for item in data.get("changed") or []:
		if not isinstance(item, (list, tuple)) or len(item) < 3:
			continue
		fieldname, old_val, new_val = item[0], item[1], item[2]
		if fieldname == "docstatus":
			if cstr(old_val) == "0" and cstr(new_val) == "1":
				became_submitted = True
			elif cstr(new_val) == "2":
				became_cancelled = True
			changes.append(
				{
					"field": "docstatus",
					"label": _("Document Status"),
					"old_value": DOCSTATUS_LABELS.get(old_val, cstr(old_val)),
					"new_value": DOCSTATUS_LABELS.get(new_val, cstr(new_val)),
					"changed_by": ver_actor,
					"changed_at": ver_ts,
					"restricted": False,
					"is_coercion_noise": False,
				}
			)
			continue

		if fieldname == "name":
			changes.append(
				{
					"field": "name",
					"label": _("Document ID"),
					"old_value": old_val,
					"new_value": new_val,
					"changed_by": ver_actor,
					"changed_at": ver_ts,
					"restricted": False,
					"is_coercion_noise": False,
				}
			)
			continue

		df = meta.get_field(fieldname)
		label = _(df.label) if (df and df.label) else fieldname
		is_restricted = (fieldname not in permitted_fields) or (df and df.fieldtype == "Password")
		if is_restricted:
			changes.append(
				{
					"field": fieldname,
					"label": label,
					"old_value": "[Restricted]",
					"new_value": "[Restricted]",
					"changed_by": ver_actor,
					"changed_at": ver_ts,
					"restricted": True,
					"is_coercion_noise": False,
				}
			)
		else:
			changes.append(
				{
					"field": fieldname,
					"label": label,
					"old_value": old_val,
					"new_value": new_val,
					"changed_by": ver_actor,
					"changed_at": ver_ts,
					"restricted": False,
					"is_coercion_noise": _is_zero_null_coercion(old_val, new_val),
				}
			)

	# Sort meaningful changes before Frappe zero/null normalization entries
	changes.sort(key=lambda c: (1 if c.get("is_coercion_noise") else 0))

	child_changes = {"added": [], "removed": [], "row_changed": []}

	for action_key in ("added", "removed"):
		for item in data.get(action_key) or []:
			if not isinstance(item, (list, tuple)) or len(item) < 2:
				continue
			table_fieldname, row_dict = item[0], item[1] or {}
			table_df = meta.get_field(table_fieldname)
			table_label = _(table_df.label) if (table_df and table_df.label) else table_fieldname
			child_dt = table_df.options if table_df else None
			child_perm = _get_child_permitted_fields(doctype, child_dt, child_permitted_cache)

			summary_fields = _extract_child_row_summary(row_dict, child_dt, child_perm)
			child_changes[action_key].append(
				{
					"table_field": table_fieldname,
					"table_label": table_label,
					"row_name": row_dict.get("name"),
					"row_index": row_dict.get("idx"),
					"row_context": _format_row_context(row_dict, child_perm),
					"fields": summary_fields,
				}
			)

	for item in data.get("row_changed") or []:
		# Frappe v16 version.py appends: (table_fieldname, row_index, row_name, diff.changed)
		if not isinstance(item, (list, tuple)) or len(item) < 4:
			continue
		table_fieldname = item[0]
		# Support both (table, idx, row_name, changes) and legacy (table, row_name, idx, changes)
		if isinstance(item[1], int):
			row_index, row_name = item[1] + 1, item[2]
		else:
			row_name, row_index = item[1], (item[2] + 1 if isinstance(item[2], int) else item[2])
		raw_row_diffs = item[3] or []

		table_df = meta.get_field(table_fieldname)
		table_label = _(table_df.label) if (table_df and table_df.label) else table_fieldname
		child_dt = table_df.options if table_df else None
		child_meta = frappe.get_meta(child_dt) if child_dt else None
		child_perm = _get_child_permitted_fields(doctype, child_dt, child_permitted_cache)

		cell_changes = []
		for diff in raw_row_diffs:
			if not isinstance(diff, (list, tuple)) or len(diff) < 3:
				continue
			cfn, old_v, new_v = diff[0], diff[1], diff[2]
			cdf = child_meta.get_field(cfn) if child_meta else None
			clabel = _(cdf.label) if (cdf and cdf.label) else cfn
			is_restricted = bool(child_perm is not None and cfn not in child_perm) or bool(
				cdf and cdf.fieldtype == "Password"
			)
			cell_changes.append(
				{
					"field": cfn,
					"label": clabel,
					"old_value": "[Restricted]" if is_restricted else old_v,
					"new_value": "[Restricted]" if is_restricted else new_v,
					"restricted": is_restricted,
					"is_coercion_noise": False if is_restricted else _is_zero_null_coercion(old_v, new_v),
				}
			)

		cell_changes.sort(key=lambda c: (1 if c.get("is_coercion_noise") else 0))
		ctx_info = row_context_by_name.get(row_name) or {}

		child_changes["row_changed"].append(
			{
				"table_field": table_fieldname,
				"table_label": table_label,
				"row_index": row_index,
				"row_name": row_name,
				"row_context": ctx_info.get("context") or "",
				"changes": cell_changes,
			}
		)

	metadata = {}
	for key in ("updater_reference", "data_import", "impersonated_by", "audit_user"):
		if data.get(key):
			metadata[key] = data[key]

	return {
		"is_insert": is_insert,
		"became_submitted": became_submitted,
		"became_cancelled": became_cancelled,
		"changes": changes,
		"child_changes": child_changes,
		"metadata": metadata,
	}


def _parse_child_version_record(
	parent_doctype: str,
	cver: dict,
	child_permitted_cache: dict,
	row_context_by_name: dict,
) -> dict | None:
	try:
		data = json.loads(cver.get("data") or "{}")
	except Exception:
		return None

	raw_changed = data.get("changed") or []
	if not raw_changed:
		return None

	child_dt = cver["ref_doctype"]
	row_name = cver["docname"]
	child_meta = frappe.get_meta(child_dt)
	child_perm = _get_child_permitted_fields(parent_doctype, child_dt, child_permitted_cache)

	cell_changes = []
	for item in raw_changed:
		if not isinstance(item, (list, tuple)) or len(item) < 3:
			continue
		cfn, old_v, new_v = item[0], item[1], item[2]
		cdf = child_meta.get_field(cfn)
		clabel = _(cdf.label) if (cdf and cdf.label) else cfn
		is_restricted = bool(child_perm is not None and cfn not in child_perm) or bool(
			cdf and cdf.fieldtype == "Password"
		)
		cell_changes.append(
			{
				"field": cfn,
				"label": clabel,
				"old_value": "[Restricted]" if is_restricted else old_v,
				"new_value": "[Restricted]" if is_restricted else new_v,
				"restricted": is_restricted,
				"is_coercion_noise": False if is_restricted else _is_zero_null_coercion(old_v, new_v),
			}
		)

	if not cell_changes:
		return None

	ctx_info = row_context_by_name.get(row_name) or {}
	table_field = cver.get("_table_field") or ctx_info.get("table_field") or "items"
	table_label = cver.get("_table_label") or ctx_info.get("table_label") or child_dt
	row_index = ctx_info.get("idx") or "-"
	row_ctx = ctx_info.get("context") or ""

	labels = [c["label"] for c in cell_changes[:3]]
	more = f" (+{len(cell_changes) - 3})" if len(cell_changes) > 3 else ""
	summary = _("{0} Row #{1} changed: {2}{3}").format(table_label, row_index, ", ".join(labels), more)

	metadata = {}
	for key in ("updater_reference", "data_import", "impersonated_by", "audit_user"):
		if data.get(key):
			metadata[key] = data[key]

	return {
		"summary": summary,
		"child_changes": {
			"added": [],
			"removed": [],
			"row_changed": [
				{
					"table_field": table_field,
					"table_label": table_label,
					"row_index": row_index,
					"row_name": row_name,
					"row_context": row_ctx,
					"changes": cell_changes,
				}
			],
		},
		"metadata": metadata,
	}


def _get_child_permitted_fields(parent_dt: str, child_dt: str | None, cache: dict) -> set | None:
	if not child_dt:
		return None
	if child_dt not in cache:
		cmeta = frappe.get_meta(child_dt)
		cache[child_dt] = set(cmeta.get_permitted_fieldnames(permission_type="read", parenttype=parent_dt))
	return cache[child_dt]


def _extract_child_row_summary(row_dict: dict, child_dt: str | None, child_perm: set | None) -> list[dict]:
	cmeta = frappe.get_meta(child_dt) if child_dt else None
	out = []
	for key in ROW_CONTEXT_FIELDS:
		if key not in row_dict or row_dict[key] in (None, ""):
			continue
		if child_perm is not None and key not in child_perm:
			continue
		cdf = cmeta.get_field(key) if cmeta else None
		out.append(
			{
				"field": key,
				"label": _(cdf.label) if (cdf and cdf.label) else key,
				"value": row_dict[key],
			}
		)
	return out


def _format_row_context(row_dict: dict, child_perm: set | None) -> str:
	parts = []
	for key in ("item_code", "reference_doctype", "reference_name", "qty", "rate", "amount", "allocated_amount"):
		if key in row_dict and row_dict[key] not in (None, ""):
			if child_perm is None or key in child_perm:
				parts.append(f"{key}: {row_dict[key]}")
	return ", ".join(parts)


def _build_version_summary(action: str, changes: list, child_changes: dict, metadata: dict) -> str:
	if action == "Submitted":
		return _("Document submitted")
	if action == "Cancelled":
		return _("Document cancelled")
	if action == "Created":
		return _("Document created via {0}").format(
			(metadata.get("updater_reference") or {}).get("label") or _("system updater")
		)

	parts = []
	meaningful = [c for c in changes if not c.get("is_coercion_noise")]
	display_list = meaningful or changes
	if display_list:
		labels = [c["label"] for c in display_list[:3]]
		more = f" (+{len(display_list) - 3})" if len(display_list) > 3 else ""
		parts.append(_("Changed: {0}{1}").format(", ".join(labels), more))
	if child_changes["added"]:
		parts.append(_("{0} row(s) added").format(len(child_changes["added"])))
	if child_changes["removed"]:
		parts.append(_("{0} row(s) removed").format(len(child_changes["removed"])))
	if child_changes["row_changed"]:
		parts.append(_("{0} row(s) modified").format(len(child_changes["row_changed"])))
	return "; ".join(parts) or _("Document updated")


def _map_event_type(event_mappings: dict, source_type: str, action: str, default: str | None) -> str | None:
	return event_mappings.get((source_type, action), default)


def _make_event(
	event_id: str,
	source_doctype: str,
	source_name: str,
	node_id: str,
	event_type: str,
	event_timestamp: str | None,
	timestamp_status: str,
	actor: str | None,
	actor_status: str,
	summary: str,
	changes: list,
	source_record: dict,
	confidence: str,
	confidence_reason: str | None = None,
	child_changes: dict | None = None,
	metadata: dict | None = None,
) -> dict:
	return {
		"event_id": event_id,
		"source_doctype": source_doctype,
		"source_name": source_name,
		"node_id": node_id,
		"event_type": event_type,
		"event_timestamp": event_timestamp,
		"timestamp_status": timestamp_status,
		"actor": actor,
		"actor_status": actor_status,
		"summary": summary,
		"changes": changes or [],
		"child_changes": child_changes or {"added": [], "removed": [], "row_changed": []},
		"source_record": source_record,
		"confidence": confidence,
		"confidence_reason": confidence_reason or "",
		"metadata": metadata or {},
	}


def _event_sort_key(event: dict):
	ts = event.get("event_timestamp") or "9999-12-31 23:59:59"
	meta = event.get("metadata") or {}
	is_triggered = 1 if meta.get("triggered_by") else 0
	src_dt = (event.get("source_record") or {}).get("doctype") or "Activity Log"
	src_prio = SOURCE_SORT_PRIORITY.get(src_dt, 99)
	ev_prio = EVENT_TYPE_SORT_PRIORITY.get(event.get("event_type"), 99)
	seq_no = int(meta.get("sequence_no") or 0)
	return (ts, is_triggered, ev_prio, seq_no, src_prio, event.get("event_id") or "")


def _apply_event_filters(events: list[dict], filters: dict) -> list[dict]:
	node_id = filters.get("node_id")
	doctype = filters.get("doctype")
	actor = filters.get("actor")
	event_type = filters.get("event_type")
	from_date = filters.get("from_date")
	to_date = filters.get("to_date")
	search = (filters.get("search") or "").strip().lower()

	out = []
	for ev in events:
		if node_id and ev["node_id"] != node_id:
			continue
		if doctype and ev["source_doctype"] != doctype:
			continue
		if actor and ev.get("actor") != actor:
			continue
		if event_type and ev["event_type"] != event_type:
			continue
		if from_date and (not ev.get("event_timestamp") or ev["event_timestamp"][:10] < str(from_date)[:10]):
			continue
		if to_date and (not ev.get("event_timestamp") or ev["event_timestamp"][:10] > str(to_date)[:10]):
			continue
		if search:
			haystack = " ".join(
				[
					ev.get("source_doctype") or "",
					ev.get("source_name") or "",
					ev.get("event_type") or "",
					ev.get("actor") or "",
					ev.get("summary") or "",
				]
			).lower()
			if search not in haystack:
				continue
		out.append(ev)
	return out


def _extract_permitted_snapshot(
	doctype: str,
	meta,
	raw_snapshot: dict,
	permitted_fields: set,
	key_fields: list[str],
	changed_fields: set,
) -> dict:
	"""Filter a Timeline Audit Event snapshot to permitted, meaningful scalar and child fields."""
	snap_scalars = raw_snapshot.get("scalars") or {}
	scalar_rows = []
	seen_scalars = set()

	ordered_fields = [
		*[f for f in key_fields if f in snap_scalars],
		*[f for f in snap_scalars if f not in key_fields],
	]
	for fn in ordered_fields:
		if fn in seen_scalars:
			continue
		if fn != "docstatus" and (not meta.has_field(fn) or fn not in permitted_fields):
			continue
		entry = snap_scalars.get(fn) or {}
		raw_val = entry.get("raw")
		disp_val = entry.get("display") if entry.get("display") not in (None, "") else raw_val
		is_meaningful = (
			fn == "docstatus"
			or fn in key_fields
			or fn in changed_fields
			or raw_val not in (None, "", 0, 0.0, "0", "0.0")
		)
		if not is_meaningful:
			continue
		seen_scalars.add(fn)
		df = meta.get_field(fn)
		scalar_rows.append(
			{
				"field": fn,
				"label": _("Document Status") if fn == "docstatus" else (_(df.label) if df and df.label else fn),
				"value": disp_val,
				"changed": fn in changed_fields,
			}
		)

	child_permitted_cache = {}
	permlevel_access = set(meta.get_permlevel_access(permission_type="read"))
	tables_out = []
	for table_fn, rows in (raw_snapshot.get("tables") or {}).items():
		table_df = meta.get_field(table_fn)
		if not table_df or table_df.permlevel not in permlevel_access:
			continue
		child_dt = table_df.options if table_df else None
		child_perm = _get_child_permitted_fields(doctype, child_dt, child_permitted_cache)
		child_meta = frappe.get_meta(child_dt) if child_dt else None
		formatted_rows = []
		for idx, r in enumerate(rows or [], start=1):
			vals = r.get("values") or {}
			fields_out = []
			for cfn, centry in vals.items():
				if child_perm is not None and cfn not in child_perm:
					continue
				c_raw = centry.get("raw")
				if c_raw in (None, "", 0, 0.0, "0", "0.0") and cfn not in ROW_CONTEXT_FIELDS:
					continue
				c_disp = centry.get("display") if centry.get("display") not in (None, "") else c_raw
				cdf = child_meta.get_field(cfn) if child_meta else None
				fields_out.append(
					{
						"field": cfn,
						"label": _(cdf.label) if (cdf and cdf.label) else cfn,
						"value": c_disp,
					}
				)
			formatted_rows.append(
				{
					"row_name": r.get("name"),
					"row_index": r.get("idx") or idx,
					"fields": fields_out,
				}
			)
		tables_out.append(
			{
				"table_field": table_fn,
				"table_label": _(table_df.label) if (table_df and table_df.label) else table_fn,
				"rows": formatted_rows,
			}
		)

	return {"scalars": scalar_rows, "tables": tables_out}


def _compute_honest_state_analysis(
	doc,
	meta,
	permitted_fields: set,
	events: list[dict],
	selected_event: dict,
	completeness: dict,
	preloaded_audit_snapshot: dict | None = None,
) -> dict:
	"""Provide honest field-state info at the cursor without inventing missing snapshots."""
	can_derive = bool(completeness.get("can_derive_field_state"))
	selected_idx = next((i for i, e in enumerate(events) if e["event_id"] == selected_event["event_id"]), -1)
	later_events = events[selected_idx + 1 :] if selected_idx >= 0 else []

	src_rec = selected_event.get("source_record") or {}
	audit_snapshot = preloaded_audit_snapshot
	if audit_snapshot is None and src_rec.get("doctype") == "Timeline Audit Event" and src_rec.get("name"):
		raw_snap = frappe.db.get_value("Timeline Audit Event", src_rec["name"], "snapshot_data")
		if raw_snap:
			try:
				audit_snapshot = json.loads(raw_snap)
			except Exception:
				audit_snapshot = None

	# Distinguish the 4 labels required by SDD 8.2:
	# recorded_change | known_event | current_value | historical_value_unavailable
	selected_field_states = []
	for ch in selected_event.get("changes") or []:
		fn = ch["field"]
		if ch.get("restricted"):
			selected_field_states.append(
				{
					"field": fn,
					"label": ch["label"],
					"classification": "historical_value_unavailable",
					"value_at_event": "[Restricted]",
					"current_value": "[Restricted]",
				}
			)
			continue

		current_val = (
			DOCSTATUS_LABELS.get(doc.docstatus, cstr(doc.docstatus))
			if fn == "docstatus"
			else (doc.get_formatted(fn) if meta.has_field(fn) and fn in permitted_fields else doc.get(fn))
		)
		selected_field_states.append(
			{
				"field": fn,
				"label": ch["label"],
				"classification": "recorded_change",
				"old_value": ch["old_value"],
				"value_at_event": ch["new_value"],
				"current_value": current_val,
			}
		)

	base_fields = [
		"status",
		"docstatus",
		"supplier",
		"customer",
		"company",
		"total_qty",
		"grand_total",
		"paid_amount",
	]
	changed_across_history = []
	for ev in events:
		for ch in ev.get("changes") or []:
			fn = ch["field"]
			if (
				not ch.get("restricted")
				and not ch.get("is_coercion_noise")
				and fn not in base_fields
				and fn not in changed_across_history
				and fn not in ("in_words", "base_in_words", "posting_time")
			):
				changed_across_history.append(fn)

	key_fields = [
		f
		for f in [*base_fields, *changed_across_history[:10]]
		if f == "docstatus" or (meta.has_field(f) and f in permitted_fields)
	]
	selected_change_by_field = {
		ch["field"]: ch
		for ch in (selected_event.get("changes") or [])
		if not ch.get("restricted")
	}

	derived_fields = {}
	captured_snapshot = None
	if audit_snapshot is not None:
		snap_scalars = audit_snapshot.get("scalars") or {}
		for fn in key_fields:
			current_val = (
				DOCSTATUS_LABELS.get(doc.docstatus, cstr(doc.docstatus))
				if fn == "docstatus"
				else doc.get_formatted(fn) if meta.has_field(fn) else doc.get(fn)
			)
			entry = snap_scalars.get(fn) or {}
			snap_val = entry.get("display") if entry.get("display") not in (None, "") else entry.get("raw")
			sel_ch = selected_change_by_field.get(fn)
			changed_here = bool(sel_ch)
			previous_val = sel_ch["old_value"] if sel_ch else snap_val
			df = meta.get_field(fn)
			derived_fields[fn] = {
				"field": fn,
				"label": _("Document Status") if fn == "docstatus" else (_(df.label) if df else fn),
				"value": snap_val,
				"previous_value": previous_val,
				"current_value": current_val,
				"changed_in_this_event": changed_here,
				"classification": "recorded_change" if changed_here else "known_event",
			}

		captured_snapshot = _extract_permitted_snapshot(
			doctype=meta.name,
			meta=meta,
			raw_snapshot=audit_snapshot,
			permitted_fields=permitted_fields,
			key_fields=key_fields,
			changed_fields=set(selected_change_by_field.keys()),
		)
	elif can_derive:
		# Derive key header snapshot backwards from Version records when Timeline Audit Event snapshot is absent
		for fn in key_fields:
			current_val = (
				DOCSTATUS_LABELS.get(doc.docstatus, cstr(doc.docstatus))
				if fn == "docstatus"
				else doc.get_formatted(fn) if meta.has_field(fn) else doc.get(fn)
			)
			derived_val = current_val
			# Walk backwards from newest to earliest event after cursor
			for ev in reversed(later_events):
				for ch in ev.get("changes") or []:
					if ch["field"] == fn and not ch.get("restricted"):
						derived_val = ch["old_value"]

			sel_ch = selected_change_by_field.get(fn)
			changed_here = bool(sel_ch)
			previous_val = sel_ch["old_value"] if sel_ch else derived_val

			df = meta.get_field(fn)
			derived_fields[fn] = {
				"field": fn,
				"label": _("Document Status") if fn == "docstatus" else (_(df.label) if df else fn),
				"value": derived_val,
				"previous_value": previous_val,
				"current_value": current_val,
				"changed_in_this_event": changed_here,
				"classification": "recorded_change"
				if (changed_here or later_events)
				else "current_value",
			}

	if audit_snapshot is not None:
		state_mode = "audit_snapshot"
		completeness_note = _(
			"Preserved immutable document snapshot captured at the time of this event (historical values are not overwritten by later updates)."
		)
	elif can_derive:
		state_mode = "derived_from_versions"
		completeness_note = _("State derived from recorded Version diffs back from current document.")
	else:
		state_mode = "partial_only"
		completeness_note = completeness.get("message")

	return {
		"state_mode": state_mode,
		"event_classification": "recorded_change"
		if (
			selected_event.get("changes")
			or src_rec.get("doctype") in ("Version", "Timeline Audit Event")
		)
		else "known_event",
		"completeness_status": completeness.get("status", "partial_history"),
		"completeness_note": completeness_note,
		"selected_field_states": selected_field_states,
		"derived_summary_fields": list(derived_fields.values()),
		"captured_snapshot": captured_snapshot,
	}
