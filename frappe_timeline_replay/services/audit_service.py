# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import json

import frappe
from frappe.model import no_value_fields, table_fields
from frappe.utils import cstr, now_datetime

from frappe_timeline_replay.services.config_service import EXCLUDED_DOCTYPES, get_enabled_doctypes_map
from frappe_timeline_replay.services.journey_service import discover_linked_doc_refs

IGNORED_SCALAR_FIELDS = frozenset({"modified", "modified_by", "creation", "owner", "idx"})
IGNORED_DIFF_FIELDS = frozenset(
	{"modified", "modified_by", "creation", "owner", "idx", "posting_time", "transaction_time"}
)
BLACKLISTED_FORMATTED_FIELDTYPES = frozenset({"Markdown Editor", "Text Editor", "Code", "HTML Editor"})


def _get_trigger_stack() -> list[dict]:
	stack = getattr(frappe.local, "_itr_trigger_stack", None)
	if stack is None:
		stack = []
		frappe.local._itr_trigger_stack = stack
	# Garbage-collect frames left behind by aborted saves/validations
	saving = set(frappe.flags.currently_saving or [])
	stack[:] = [f for f in stack if (f["doctype"], f["name"]) in saving]
	return stack


def _capture_linked_baselines(linked_refs: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
	"""Snapshot pre-action state for linked docs lacking an existing Timeline Audit Event."""
	pre_snapshots = {}
	for l_dt, l_dn in linked_refs:
		prev_tae = _get_latest_audit_event(l_dt, l_dn)
		if prev_tae and prev_tae.snapshot_data:
			continue
		try:
			frappe.clear_document_cache(l_dt, l_dn)
			l_doc = frappe.get_doc(l_dt, l_dn)
			pre_snapshots[(l_dt, l_dn)] = _capture_snapshot(l_doc)
		except Exception:
			continue
	return pre_snapshots


def handle_before_action(doc, method=None):
	"""Capture baseline snapshots of linked P2P/O2C documents before doc changes propagate."""
	if not _should_audit(doc):
		return
	if getattr(frappe.local, "_itr_sweeping_linked", False):
		return

	stack = _get_trigger_stack()
	existing = next((f for f in stack if f["doctype"] == doc.doctype and f["name"] == doc.name), None)
	if existing:
		return

	linked_refs = discover_linked_doc_refs(doc.doctype, doc.name, doc=doc)
	pre_snapshots = _capture_linked_baselines(linked_refs)
	stack.append(
		{
			"doctype": doc.doctype,
			"name": doc.name,
			"linked_refs": linked_refs,
			"pre_snapshots": pre_snapshots,
			"trigger_event": None,
			"recorded_linked": {},
			"child_audit_names": [],
		}
	)


def _record_or_update_linked_change(trigger_frame: dict, target_dt: str, target_name: str):
	"""Detect actual field changes on a linked document and record/update its audit event."""
	key = (target_dt, target_name)
	if key == (trigger_frame["doctype"], trigger_frame["name"]):
		return
	if not frappe.db.exists(target_dt, target_name):
		return

	try:
		frappe.clear_document_cache(target_dt, target_name)
		target_doc = frappe.get_doc(target_dt, target_name)
	except Exception:
		return

	new_snap = _capture_snapshot(target_doc)
	recorded = trigger_frame["recorded_linked"].get(key)

	if recorded:
		baseline_snap = recorded["baseline_snap"]
		diff = _diff_snapshots(target_doc.meta, baseline_snap, new_snap)
		if _has_diff(diff):
			frappe.db.set_value(
				"Timeline Audit Event",
				recorded["audit_name"],
				{
					"changes_data": frappe.as_json(diff, indent=None, separators=(",", ":")),
					"snapshot_data": frappe.as_json(new_snap, indent=None, separators=(",", ":")),
					"event_timestamp": now_datetime(),
				},
				update_modified=False,
			)
		return

	prev_tae = _get_latest_audit_event(target_dt, target_name)
	baseline_snap = None
	if prev_tae and prev_tae.snapshot_data:
		try:
			baseline_snap = json.loads(prev_tae.snapshot_data)
		except Exception:
			baseline_snap = None
	if baseline_snap is None:
		baseline_snap = trigger_frame["pre_snapshots"].get(key)
	if baseline_snap is None:
		return

	diff = _diff_snapshots(target_doc.meta, baseline_snap, new_snap)
	if not _has_diff(diff):
		return

	last_seq = int(prev_tae.sequence_no or 0) if prev_tae else _get_last_sequence_no(target_dt, target_name)
	next_seq = (last_seq + 1) if last_seq else (2 if int(target_doc.docstatus or 0) >= 1 else 1)

	linked_tae = _insert_audit_event(
		doctype=target_dt,
		docname=target_name,
		event_type="Updated",
		sequence_no=next_seq,
		changes=diff,
		snapshot=new_snap,
		trigger_doctype=trigger_frame["doctype"],
		trigger_docname=trigger_frame["name"],
		trigger_event=trigger_frame.get("trigger_event"),
	)
	trigger_frame["recorded_linked"][key] = {
		"audit_name": linked_tae.name,
		"baseline_snap": baseline_snap,
	}
	if not trigger_frame.get("trigger_event"):
		trigger_frame.setdefault("child_audit_names", []).append(linked_tae.name)


def _sweep_linked_changes(trigger_frame: dict, doc=None):
	if getattr(frappe.local, "_itr_sweeping_linked", False):
		return
	frappe.local._itr_sweeping_linked = True
	try:
		active_docs = {(f["doctype"], f["name"]) for f in _get_trigger_stack()}
		refs = list(trigger_frame.get("linked_refs") or [])
		extra_refs = discover_linked_doc_refs(trigger_frame["doctype"], trigger_frame["name"], doc=doc)
		seen = set(refs)
		for ref in extra_refs:
			if ref not in seen:
				refs.append(ref)
				seen.add(ref)
		trigger_frame["linked_refs"] = refs

		for l_dt, l_dn in refs:
			if (l_dt, l_dn) in active_docs:
				continue
			_record_or_update_linked_change(trigger_frame, l_dt, l_dn)
	finally:
		frappe.local._itr_sweeping_linked = False


def _on_before_commit():
	recent = getattr(frappe.local, "_itr_recent_trigger", None)
	if recent:
		try:
			_sweep_linked_changes(recent)
		finally:
			frappe.local._itr_recent_trigger = None


def _ensure_before_commit_hook():
	if _on_before_commit not in frappe.db.before_commit._functions:
		frappe.db.before_commit.add(_on_before_commit)


def _finalize_trigger_action(doc, trigger_tae=None):
	stack = _get_trigger_stack()
	idx = next(
		(i for i in range(len(stack) - 1, -1, -1) if stack[i]["doctype"] == doc.doctype and stack[i]["name"] == doc.name),
		None,
	)
	frame = (
		stack.pop(idx)
		if idx is not None
		else {
			"doctype": doc.doctype,
			"name": doc.name,
			"linked_refs": discover_linked_doc_refs(doc.doctype, doc.name, doc=doc),
			"pre_snapshots": {},
			"trigger_event": None,
			"recorded_linked": {},
			"child_audit_names": [],
		}
	)

	if trigger_tae:
		frame["trigger_event"] = trigger_tae.name
		if frame.get("child_audit_names"):
			for child_name in frame["child_audit_names"]:
				frappe.db.set_value(
					"Timeline Audit Event",
					child_name,
					"trigger_event",
					trigger_tae.name,
					update_modified=False,
				)

	_sweep_linked_changes(frame, doc=doc)
	frappe.local._itr_recent_trigger = frame
	_ensure_before_commit_hook()


def _current_outer_trigger(doc) -> dict | None:
	stack = _get_trigger_stack()
	for f in reversed(stack):
		if (f["doctype"], f["name"]) != (doc.doctype, doc.name):
			return f
	return None


def handle_on_update(doc, method=None):
	"""Sweep linked documents if a Draft save modified any linked record."""
	if not _should_audit(doc):
		return
	if int(doc.docstatus or 0) != 0:
		return
	_finalize_trigger_action(doc, trigger_tae=None)


def handle_on_submit(doc, method=None):
	"""Capture initial submission snapshot as the first lifecycle audit event and detect linked changes."""
	if not _should_audit(doc):
		return

	last_seq = _get_last_sequence_no(doc.doctype, doc.name)
	snapshot = _capture_snapshot(doc)

	initial_changes = [
		["docstatus", 0, 1],
	]
	if doc.meta.has_field("status") and doc.get("status"):
		initial_changes.append(["status", "Draft", doc.get("status")])

	outer = _current_outer_trigger(doc)
	audit_doc = _insert_audit_event(
		doctype=doc.doctype,
		docname=doc.name,
		event_type="Submitted",
		sequence_no=(last_seq + 1) if last_seq else 1,
		changes={"changed": initial_changes, "added": [], "removed": [], "row_changed": []},
		snapshot=snapshot,
		trigger_doctype=outer["doctype"] if outer else None,
		trigger_docname=outer["name"] if outer else None,
		trigger_event=outer.get("trigger_event") if outer else None,
	)
	if outer:
		outer["child_audit_names"].append(audit_doc.name)
		outer["recorded_linked"][(doc.doctype, doc.name)] = {"audit_name": audit_doc.name, "baseline_snap": snapshot}

	_finalize_trigger_action(doc, trigger_tae=audit_doc)


def handle_on_update_after_submit(doc, method=None):
	"""Capture sequential post-submission updates with preserved old/new values and linked changes."""
	if not _should_audit(doc):
		return

	prev_tae = _get_latest_audit_event(doc.doctype, doc.name)
	new_snapshot = _capture_snapshot(doc)
	outer = _current_outer_trigger(doc)
	audit_doc = None

	if prev_tae and prev_tae.snapshot_data:
		try:
			prev_snapshot = json.loads(prev_tae.snapshot_data)
		except Exception:
			prev_snapshot = None
		if prev_snapshot:
			diff = _diff_snapshots(doc.meta, prev_snapshot, new_snapshot)
			if _has_diff(diff):
				audit_doc = _insert_audit_event(
					doctype=doc.doctype,
					docname=doc.name,
					event_type="Updated",
					sequence_no=int(prev_tae.sequence_no or 1) + 1,
					changes=diff,
					snapshot=new_snapshot,
					trigger_doctype=outer["doctype"] if outer else None,
					trigger_docname=outer["name"] if outer else None,
					trigger_event=outer.get("trigger_event") if outer else None,
				)
	else:
		# Legacy submitted doc with no prior Timeline Audit Event: compare against doc_before_save
		prev_doc = doc.get_doc_before_save()
		if prev_doc:
			prev_snapshot = _capture_snapshot(prev_doc)
			diff = _diff_snapshots(doc.meta, prev_snapshot, new_snapshot)
			if _has_diff(diff):
				audit_doc = _insert_audit_event(
					doctype=doc.doctype,
					docname=doc.name,
					event_type="Updated",
					sequence_no=(int(prev_tae.sequence_no) + 1) if prev_tae else 2,
					changes=diff,
					snapshot=new_snapshot,
					trigger_doctype=outer["doctype"] if outer else None,
					trigger_docname=outer["name"] if outer else None,
					trigger_event=outer.get("trigger_event") if outer else None,
				)

	if outer and audit_doc:
		outer["child_audit_names"].append(audit_doc.name)
		outer["recorded_linked"][(doc.doctype, doc.name)] = {"audit_name": audit_doc.name, "baseline_snap": new_snapshot}

	_finalize_trigger_action(doc, trigger_tae=audit_doc)


def handle_on_cancel(doc, method=None):
	"""Capture cancellation event in sequential audit history and detect linked changes."""
	if not _should_audit(doc):
		return

	prev_tae = _get_latest_audit_event(doc.doctype, doc.name)
	new_snapshot = _capture_snapshot(doc)
	diff = {"changed": [["docstatus", 1, 2]], "added": [], "removed": [], "row_changed": []}

	if prev_tae and prev_tae.snapshot_data:
		try:
			prev_snapshot = json.loads(prev_tae.snapshot_data)
			diff = _diff_snapshots(doc.meta, prev_snapshot, new_snapshot)
		except Exception:
			pass
	elif prev_doc := doc.get_doc_before_save():
		diff = _diff_snapshots(doc.meta, _capture_snapshot(prev_doc), new_snapshot)

	outer = _current_outer_trigger(doc)
	audit_doc = _insert_audit_event(
		doctype=doc.doctype,
		docname=doc.name,
		event_type="Cancelled",
		sequence_no=(int(prev_tae.sequence_no) + 1) if prev_tae else 2,
		changes=diff,
		snapshot=new_snapshot,
		trigger_doctype=outer["doctype"] if outer else None,
		trigger_docname=outer["name"] if outer else None,
		trigger_event=outer.get("trigger_event") if outer else None,
	)
	if outer:
		outer["child_audit_names"].append(audit_doc.name)
		outer["recorded_linked"][(doc.doctype, doc.name)] = {"audit_name": audit_doc.name, "baseline_snap": new_snapshot}

	_finalize_trigger_action(doc, trigger_tae=audit_doc)


def handle_on_change(doc, method=None):
	"""Capture db_set / set_status updates on linked or standalone submitted documents."""
	if not _should_audit(doc):
		return
	if getattr(frappe.local, "_itr_sweeping_linked", False):
		return
	if int(doc.docstatus or 0) == 0:
		return
	if (doc.doctype, doc.name) in (frappe.flags.currently_saving or []):
		return

	# Check if this on_change was triggered inside/after a parent trigger action (e.g. update_child_qty_rate)
	stack = _get_trigger_stack()
	trigger_frame = stack[-1] if stack else getattr(frappe.local, "_itr_recent_trigger", None)
	if trigger_frame and (trigger_frame["doctype"], trigger_frame["name"]) != (doc.doctype, doc.name):
		refs = set(trigger_frame.get("linked_refs") or [])
		if (doc.doctype, doc.name) in refs or (doc.doctype, doc.name) in discover_linked_doc_refs(
			trigger_frame["doctype"], trigger_frame["name"]
		):
			frappe.local._itr_sweeping_linked = True
			try:
				_record_or_update_linked_change(trigger_frame, doc.doctype, doc.name)
			finally:
				frappe.local._itr_sweeping_linked = False
			return

	# Standalone db_set / update_status on doc itself
	prev_tae = _get_latest_audit_event(doc.doctype, doc.name)
	frappe.clear_document_cache(doc.doctype, doc.name)
	try:
		fresh_doc = frappe.get_doc(doc.doctype, doc.name)
	except Exception:
		return

	new_snapshot = _capture_snapshot(fresh_doc)
	baseline_snap = None
	if prev_tae and prev_tae.snapshot_data:
		try:
			baseline_snap = json.loads(prev_tae.snapshot_data)
		except Exception:
			baseline_snap = None
	if baseline_snap is None:
		if prev_doc := doc.get_doc_before_save():
			baseline_snap = _capture_snapshot(prev_doc)
	if baseline_snap is None:
		return

	diff = _diff_snapshots(fresh_doc.meta, baseline_snap, new_snapshot)
	if not _has_diff(diff):
		return

	last_seq = int(prev_tae.sequence_no or 0) if prev_tae else _get_last_sequence_no(doc.doctype, doc.name)
	audit_doc = _insert_audit_event(
		doctype=doc.doctype,
		docname=doc.name,
		event_type="Updated",
		sequence_no=(last_seq + 1) if last_seq else 2,
		changes=diff,
		snapshot=new_snapshot,
	)
	standalone_frame = {
		"doctype": doc.doctype,
		"name": doc.name,
		"linked_refs": discover_linked_doc_refs(doc.doctype, doc.name, doc=fresh_doc),
		"pre_snapshots": {},
		"trigger_event": audit_doc.name,
		"recorded_linked": {},
		"child_audit_names": [],
	}
	_sweep_linked_changes(standalone_frame, doc=fresh_doc)
	frappe.local._itr_recent_trigger = standalone_frame
	_ensure_before_commit_hook()


def _should_audit(doc) -> bool:
	if not doc or not getattr(doc, "doctype", None) or not getattr(doc, "name", None):
		return False
	if doc.doctype == "Timeline Audit Event" or doc.doctype in EXCLUDED_DOCTYPES:
		return False
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return False
	if not frappe.db.table_exists("Timeline Audit Event"):
		return False
	try:
		enabled_map = get_enabled_doctypes_map()
	except Exception:
		return False
	return doc.doctype in enabled_map


def _get_last_sequence_no(doctype: str, docname: str) -> int:
	rows = frappe.get_all(
		"Timeline Audit Event",
		filters={"ref_doctype": doctype, "docname": docname},
		fields=["sequence_no"],
		order_by="sequence_no desc",
		limit=1,
	)
	return int(rows[0]["sequence_no"] or 0) if rows else 0


def _get_latest_audit_event(doctype: str, docname: str):
	rows = frappe.get_all(
		"Timeline Audit Event",
		filters={"ref_doctype": doctype, "docname": docname},
		fields=["name", "sequence_no", "snapshot_data", "event_type"],
		order_by="sequence_no desc, creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def _insert_audit_event(
	doctype: str,
	docname: str,
	event_type: str,
	sequence_no: int,
	changes: dict,
	snapshot: dict,
	trigger_doctype: str | None = None,
	trigger_docname: str | None = None,
	trigger_event: str | None = None,
):
	audit_doc = frappe.get_doc(
		{
			"doctype": "Timeline Audit Event",
			"ref_doctype": doctype,
			"docname": docname,
			"event_type": event_type,
			"sequence_no": sequence_no,
			"event_timestamp": now_datetime(),
			"actor": frappe.session.user or "Administrator",
			"trigger_doctype": trigger_doctype,
			"trigger_docname": trigger_docname,
			"trigger_event": trigger_event,
			"changes_data": frappe.as_json(changes, indent=None, separators=(",", ":")),
			"snapshot_data": frappe.as_json(snapshot, indent=None, separators=(",", ":")),
		}
	)
	audit_doc.insert(ignore_permissions=True)
	return audit_doc


def _format_field_value(doc, df, raw_val):
	if raw_val in (None, ""):
		return None
	if df and df.fieldtype in BLACKLISTED_FORMATTED_FIELDTYPES:
		return raw_val
	try:
		return doc.get_formatted(df.fieldname) if df else raw_val
	except Exception:
		return cstr(raw_val)


def _normalize_raw(df, val):
	if df and df.fieldtype in ("Link", "Dynamic Link", "Data", "Select"):
		return cstr(val) if val is not None else ""
	if df and df.fieldtype in ("Int", "Check"):
		return int(val or 0)
	if df and df.fieldtype in ("Float", "Currency", "Percent"):
		return float(val or 0.0)
	if val is None:
		return None
	if hasattr(val, "isoformat"):
		return str(val)
	return val


def _capture_snapshot(doc) -> dict:
	scalars = {
		"docstatus": {"raw": int(doc.docstatus or 0), "display": {0: "Draft", 1: "Submitted", 2: "Cancelled"}.get(int(doc.docstatus or 0), cstr(doc.docstatus))},
	}
	tables = {}

	for df in doc.meta.fields:
		if df.fieldtype in no_value_fields and df.fieldtype not in table_fields:
			continue
		if getattr(df, "is_virtual", False) or df.fieldtype == "Password":
			continue
		if df.fieldname in IGNORED_SCALAR_FIELDS:
			continue

		if df.fieldtype in table_fields:
			child_dt = df.options
			child_meta = frappe.get_meta(child_dt) if child_dt else None
			rows_out = []
			for idx, row in enumerate(doc.get(df.fieldname) or [], start=1):
				row_vals = {}
				if child_meta:
					for cdf in child_meta.fields:
						if cdf.fieldtype in no_value_fields or getattr(cdf, "is_virtual", False) or cdf.fieldtype == "Password":
							continue
						if cdf.fieldname in IGNORED_SCALAR_FIELDS:
							continue
						raw_v = row.get(cdf.fieldname)
						row_vals[cdf.fieldname] = {
							"raw": _normalize_raw(cdf, raw_v),
							"display": _format_field_value(row, cdf, raw_v),
						}
				rows_out.append(
					{
						"name": row.name,
						"idx": int(row.idx or idx),
						"values": row_vals,
					}
				)
			tables[df.fieldname] = rows_out
		else:
			raw_v = doc.get(df.fieldname)
			scalars[df.fieldname] = {
				"raw": _normalize_raw(df, raw_v),
				"display": _format_field_value(doc, df, raw_v),
			}

	return {"scalars": scalars, "tables": tables}


def _values_differ(old_raw, new_raw) -> bool:
	if old_raw in (None, "") and new_raw in (None, ""):
		return False
	return old_raw != new_raw


def _diff_snapshots(meta, old_snap: dict, new_snap: dict) -> dict:
	changed = []
	added = []
	removed = []
	row_changed = []

	old_scalars = old_snap.get("scalars") or {}
	new_scalars = new_snap.get("scalars") or {}

	for fn, new_entry in new_scalars.items():
		if fn in IGNORED_DIFF_FIELDS:
			continue
		old_entry = old_scalars.get(fn) or {}
		old_raw = old_entry.get("raw")
		new_raw = new_entry.get("raw")
		if _values_differ(old_raw, new_raw):
			old_disp = old_entry.get("display") if old_entry.get("display") not in (None, "") else old_raw
			new_disp = new_entry.get("display") if new_entry.get("display") not in (None, "") else new_raw
			if fn == "docstatus":
				old_disp = old_raw
				new_disp = new_raw
			changed.append([fn, old_disp, new_disp])

	old_tables = old_snap.get("tables") or {}
	new_tables = new_snap.get("tables") or {}

	for table_fn, new_rows in new_tables.items():
		old_rows = old_tables.get(table_fn) or []
		old_by_name = {r["name"]: r for r in old_rows if r.get("name")}
		found_names = set()

		for idx, nr in enumerate(new_rows):
			rname = nr.get("name")
			if rname and rname in old_by_name:
				found_names.add(rname)
				old_vals = old_by_name[rname].get("values") or {}
				new_vals = nr.get("values") or {}
				row_diffs = []
				for cfn, new_centry in new_vals.items():
					if cfn in IGNORED_DIFF_FIELDS:
						continue
					old_centry = old_vals.get(cfn) or {}
					if _values_differ(old_centry.get("raw"), new_centry.get("raw")):
						old_cd = old_centry.get("display") if old_centry.get("display") not in (None, "") else old_centry.get("raw")
						new_cd = new_centry.get("display") if new_centry.get("display") not in (None, "") else new_centry.get("raw")
						row_diffs.append([cfn, old_cd, new_cd])
				if row_diffs:
					row_changed.append([table_fn, idx, rname, row_diffs])
			else:
				flat = {k: v.get("display") if v.get("display") not in (None, "") else v.get("raw") for k, v in (nr.get("values") or {}).items()}
				flat["name"] = rname
				flat["idx"] = nr.get("idx") or (idx + 1)
				added.append([table_fn, flat])

		for old_r in old_rows:
			if old_r.get("name") and old_r["name"] not in found_names:
				flat = {k: v.get("display") if v.get("display") not in (None, "") else v.get("raw") for k, v in (old_r.get("values") or {}).items()}
				flat["name"] = old_r["name"]
				flat["idx"] = old_r.get("idx")
				removed.append([table_fn, flat])

	return {
		"changed": changed,
		"added": added,
		"removed": removed,
		"row_changed": row_changed,
	}


def _has_diff(diff: dict) -> bool:
	return bool(diff.get("changed") or diff.get("added") or diff.get("removed") or diff.get("row_changed"))
