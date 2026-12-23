# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import json

import frappe
try:
	from frappe.tests import IntegrationTestCase as BaseTestCase
except ImportError:
	from frappe.tests.utils import FrappeTestCase as BaseTestCase
from frappe.utils import add_days, nowdate

from frappe_timeline_replay.api.timeline import (
	get_event_detail,
	get_journey,
	get_journey_events,
	get_relationship_config,
	get_replay_journey,
)
from frappe_timeline_replay.boot import extend_bootinfo
from frappe_timeline_replay.install import seed_defaults
from frappe_timeline_replay.services.config_service import EXCLUDED_DOCTYPES
from frappe_timeline_replay.services.journey_service import make_node_id


class TestInteractiveTimelineReplay(BaseTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		seed_defaults()
		cls._ensure_erpnext_test_fixtures()

	@classmethod
	def _ensure_erpnext_test_fixtures(cls):
		# Ensure a minimal standalone Company, Accounts, Warehouse, Item, Supplier, Customer exist
		cls.company = frappe.db.get_value("Company", {"company_name": "_Test ITR Company"}, "name")
		if not cls.company:
			if not frappe.db.exists("Currency", "USD"):
				frappe.get_doc({"doctype": "Currency", "currency_name": "USD", "enabled": 1}).insert(
					ignore_permissions=True
				)
			if not frappe.db.exists("Country", "United States"):
				frappe.get_doc({"doctype": "Country", "country_name": "United States"}).insert(
					ignore_permissions=True
				)
			comp = frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": "_Test ITR Company",
					"abbr": "_ITR",
					"default_currency": "USD",
					"country": "United States",
				}
			).insert(ignore_permissions=True)
			cls.company = comp.name

		cls.abbr = frappe.db.get_value("Company", cls.company, "abbr")
		cls.currency = frappe.db.get_value("Company", cls.company, "default_currency") or "USD"
		frappe.db.set_value("Company", cls.company, "enable_perpetual_inventory", 0)
		cls.warehouse = (
			frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 0}, "name")
			or cls._create_warehouse()
		)
		cls.expense_account = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Expense Account", "is_group": 0}, "name"
		) or frappe.db.get_value(
			"Account", {"company": cls.company, "root_type": "Expense", "is_group": 0}, "name"
		)
		cls.income_account = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Income Account", "is_group": 0}, "name"
		) or frappe.db.get_value(
			"Account", {"company": cls.company, "root_type": "Income", "is_group": 0}, "name"
		)
		cls.payable_account = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Payable", "is_group": 0}, "name"
		)
		cls.receivable_account = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Receivable", "is_group": 0}, "name"
		)
		cls.cash_account = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": ("in", ("Cash", "Bank")), "is_group": 0}, "name"
		)
		srnb = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Stock Received But Not Billed", "is_group": 0}, "name"
		) or cls.expense_account
		if srnb and not frappe.db.get_value("Company", cls.company, "stock_received_but_not_billed"):
			frappe.db.set_value("Company", cls.company, "stock_received_but_not_billed", srnb)

		round_off_acc = frappe.db.get_value(
			"Account", {"company": cls.company, "account_type": "Round Off", "is_group": 0}, "name"
		) or cls.expense_account
		cost_center = frappe.db.get_value(
			"Cost Center", {"company": cls.company, "is_group": 0}, "name"
		)
		frappe.db.set_value(
			"Company",
			cls.company,
			{
				"round_off_account": round_off_acc,
				"round_off_cost_center": cost_center,
				"default_payable_account": cls.payable_account,
				"default_receivable_account": cls.receivable_account,
				"default_expense_account": cls.expense_account,
				"default_income_account": cls.income_account,
				"default_cash_account": cls.cash_account,
			},
		)

		if not frappe.db.exists("Supplier Group", "_Test ITR Supplier Group"):
			frappe.get_doc(
				{"doctype": "Supplier Group", "supplier_group_name": "_Test ITR Supplier Group", "is_group": 0}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Customer Group", "_Test ITR Customer Group"):
			frappe.get_doc(
				{"doctype": "Customer Group", "customer_group_name": "_Test ITR Customer Group", "is_group": 0}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Territory", "_Test ITR Territory"):
			frappe.get_doc(
				{"doctype": "Territory", "territory_name": "_Test ITR Territory", "is_group": 0}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Supplier", "_Test ITR Supplier"):
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": "_Test ITR Supplier",
					"supplier_group": "_Test ITR Supplier Group",
				}
			).insert(ignore_permissions=True)
		cls.supplier = "_Test ITR Supplier"

		if not frappe.db.exists("Customer", "_Test ITR Customer"):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_Test ITR Customer",
					"customer_group": "_Test ITR Customer Group",
					"territory": "_Test ITR Territory",
				}
			).insert(ignore_permissions=True)
		cls.customer = "_Test ITR Customer"

		if not frappe.db.exists("UOM", "Nos"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"}).insert(ignore_permissions=True)
		if not frappe.db.exists("Item Group", "_Test ITR Item Group"):
			frappe.get_doc(
				{"doctype": "Item Group", "item_group_name": "_Test ITR Item Group", "is_group": 0}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("Item", "_Test ITR Item"):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": "_Test ITR Item",
					"item_name": "_Test ITR Item",
					"item_group": "_Test ITR Item Group",
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"is_purchase_item": 1,
					"is_sales_item": 1,
				}
			).insert(ignore_permissions=True)
		cls.item_code = "_Test ITR Item"
		frappe.db.commit()

	@classmethod
	def _create_warehouse(cls):
		wh = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "_Test ITR Warehouse",
				"company": cls.company,
			}
		).insert(ignore_permissions=True)
		return wh.name

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def _make_po(self, qty=10, rate=100, mr_name=None, mr_item=None, submit=True):
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": self.supplier,
				"company": self.company,
				"currency": self.currency,
				"conversion_rate": 1,
				"transaction_date": nowdate(),
				"schedule_date": add_days(nowdate(), 2),
				"items": [
					{
						"item_code": self.item_code,
						"qty": qty,
						"rate": rate,
						"schedule_date": add_days(nowdate(), 2),
						"warehouse": self.warehouse,
						"expense_account": self.expense_account,
						"material_request": mr_name,
						"material_request_item": mr_item,
					}
				],
			}
		).insert()
		if submit:
			po.submit()
		return po

	def _make_pr_from_po(self, po, qty=5, submit=True):
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

		pr = make_purchase_receipt(po.name)
		pr.currency = self.currency
		pr.conversion_rate = 1
		pr.items[0].qty = qty
		pr.items[0].warehouse = self.warehouse
		pr.insert()
		if submit:
			pr.submit()
		return pr

	def _make_pi_from_pr(self, pr, qty=None, submit=True):
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

		pi = make_purchase_invoice(pr.name)
		pi.currency = self.currency
		pi.conversion_rate = 1
		if qty is not None:
			pi.items[0].qty = qty
		pi.items[0].expense_account = self.expense_account
		pi.credit_to = self.payable_account
		pi.insert()
		if submit:
			pi.submit()
		return pi

	def _make_pi_direct(self, qty=2, rate=100, submit=True):
		pi = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"supplier": self.supplier,
				"company": self.company,
				"currency": self.currency,
				"conversion_rate": 1,
				"posting_date": nowdate(),
				"credit_to": self.payable_account,
				"items": [
					{
						"item_code": self.item_code,
						"qty": qty,
						"rate": rate,
						"expense_account": self.expense_account,
					}
				],
			}
		).insert()
		if submit:
			pi.submit()
		return pi

	def _make_payment_entry(self, party_type, party, ref_doctype, ref_name, amount):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		pe = get_payment_entry(ref_doctype, ref_name)
		pe.paid_amount = amount
		pe.received_amount = amount
		if pe.references:
			pe.references[0].allocated_amount = amount
		pe.reference_no = f"REF-{ref_name}"
		pe.reference_date = nowdate()
		if party_type == "Supplier" and not pe.paid_from:
			pe.paid_from = self.cash_account
		if party_type == "Customer" and not pe.paid_to:
			pe.paid_to = self.cash_account
		pe.insert()
		pe.submit()
		return pe

	# ------------------------------------------------------------------
	# Tests
	# ------------------------------------------------------------------

	def test_config_and_excluded_doctypes(self):
		cfg = get_relationship_config()
		action_dts = set(cfg["replay_action_doctypes"])
		self.assertIn("Purchase Invoice", action_dts)
		self.assertIn("Quotation", action_dts)
		for excluded in EXCLUDED_DOCTYPES:
			self.assertNotIn(excluded, action_dts)

		boot = frappe._dict()
		extend_bootinfo(boot)
		self.assertIn("Purchase Order", boot.timeline_replay_doctypes)
		self.assertNotIn("Lead", boot.timeline_replay_doctypes)
		self.assertNotIn("POS Invoice", boot.timeline_replay_doctypes)

		with self.assertRaises(frappe.ValidationError):
			get_journey("Lead", "LEAD-0001")

	def test_p2p_partial_receipts_multiple_invoices_and_payment(self):
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Purchase",
				"company": self.company,
				"transaction_date": nowdate(),
				"schedule_date": add_days(nowdate(), 2),
				"items": [
					{
						"item_code": self.item_code,
						"qty": 10,
						"schedule_date": add_days(nowdate(), 2),
						"warehouse": self.warehouse,
					}
				],
			}
		).insert()
		mr.submit()

		po = self._make_po(qty=10, rate=100, mr_name=mr.name, mr_item=mr.items[0].name, submit=True)
		pr1 = self._make_pr_from_po(po, qty=4, submit=True)
		pr2 = self._make_pr_from_po(po, qty=6, submit=True)
		pi1 = self._make_pi_from_pr(pr1, submit=True)
		pi2 = self._make_pi_from_pr(pr2, submit=True)
		pe = self._make_payment_entry("Supplier", self.supplier, "Purchase Invoice", pi1.name, 400)

		# Start investigation from pi1 -> must discover entire P2P tree including sibling pr2 & pi2
		res = get_replay_journey("Purchase Invoice", pi1.name)
		journey = res["journey"]
		node_ids = {n["node_id"] for n in journey["nodes"]}

		self.assertEqual(journey["workflow_family"], "P2P")
		self.assertIn(make_node_id("Material Request", mr.name), node_ids)
		self.assertIn(make_node_id("Purchase Order", po.name), node_ids)
		self.assertIn(make_node_id("Purchase Receipt", pr1.name), node_ids)
		self.assertIn(make_node_id("Purchase Receipt", pr2.name), node_ids)
		self.assertIn(make_node_id("Purchase Invoice", pi1.name), node_ids)
		self.assertIn(make_node_id("Purchase Invoice", pi2.name), node_ids)
		self.assertIn(make_node_id("Payment Entry", pe.name), node_ids)

		# Edge provenance check
		edges = journey["edges"]
		self.assertTrue(any(e["provenance"] == "Purchase Invoice.items.purchase_receipt" for e in edges))
		self.assertTrue(any(e["provenance"] == "Payment Entry.references.reference_name" for e in edges))

		# Scope filtering: upstream only from pi1 should not include pe
		up_journey = get_journey("Purchase Invoice", pi1.name, {"scope": "upstream"})
		up_ids = {n["node_id"] for n in up_journey["nodes"]}
		self.assertIn(make_node_id("Purchase Receipt", pr1.name), up_ids)
		self.assertIn(make_node_id("Purchase Order", po.name), up_ids)
		self.assertNotIn(make_node_id("Payment Entry", pe.name), up_ids)

	def test_o2c_journey_from_quotation(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		qtn = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"company": self.company,
				"currency": self.currency,
				"conversion_rate": 1,
				"transaction_date": nowdate(),
				"items": [{"item_code": self.item_code, "qty": 5, "rate": 200}],
			}
		).insert()
		qtn.submit()

		so = make_sales_order(qtn.name)
		so.currency = self.currency
		so.conversion_rate = 1
		so.delivery_date = add_days(nowdate(), 2)
		so.items[0].warehouse = self.warehouse
		so.insert()
		so.docstatus = 1
		so.save(ignore_version=False)

		dn = make_delivery_note(so.name)
		dn.currency = self.currency
		dn.conversion_rate = 1
		dn.items[0].qty = 3
		dn.items[0].warehouse = self.warehouse
		dn.insert()
		dn.submit()

		si = make_sales_invoice(dn.name)
		si.currency = self.currency
		si.conversion_rate = 1
		si.debit_to = self.receivable_account
		si.items[0].income_account = self.income_account
		si.insert()
		si.submit()

		pe = self._make_payment_entry("Customer", self.customer, "Sales Invoice", si.name, 600)

		res = get_replay_journey("Quotation", qtn.name)
		journey = res["journey"]
		node_ids = {n["node_id"] for n in journey["nodes"]}

		self.assertEqual(journey["workflow_family"], "O2C")
		self.assertIn(make_node_id("Quotation", qtn.name), node_ids)
		self.assertIn(make_node_id("Sales Order", so.name), node_ids)
		self.assertIn(make_node_id("Delivery Note", dn.name), node_ids)
		self.assertIn(make_node_id("Sales Invoice", si.name), node_ids)
		self.assertIn(make_node_id("Payment Entry", pe.name), node_ids)

		# Quotation now has complete tracking via Timeline Audit Event on submit
		qtn_node = next(n for n in journey["nodes"] if n["doctype"] == "Quotation")
		self.assertEqual(qtn_node["completeness"]["status"], "complete_tracking")
		self.assertTrue(qtn_node["completeness"]["can_derive_field_state"])

		# Sales Order has track_changes enabled -> complete tracking
		so_node = next(n for n in journey["nodes"] if n["doctype"] == "Sales Order")
		self.assertEqual(so_node["completeness"]["status"], "complete_tracking")

		# Legacy Quotation without Timeline Audit Event (when track_changes=0) honestly reports tracking_disabled
		frappe.db.delete("Timeline Audit Event", {"ref_doctype": "Quotation", "docname": qtn.name})
		legacy_res = get_replay_journey("Quotation", qtn.name)
		legacy_qtn = next(n for n in legacy_res["journey"]["nodes"] if n["doctype"] == "Quotation")
		self.assertEqual(legacy_qtn["completeness"]["status"], "tracking_disabled")
		self.assertFalse(legacy_qtn["completeness"]["can_derive_field_state"])

	def test_returns_and_amendments_and_cycle_safety(self):
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

		pi1 = self._make_pi_direct(qty=2, rate=100, submit=True)
		pi1.cancel()

		pi_amended = frappe.copy_doc(pi1)
		pi_amended.docstatus = 0
		pi_amended.amended_from = pi1.name
		pi_amended.insert()
		pi_amended.submit()

		debit_note = make_debit_note(pi_amended.name)
		debit_note.items[0].qty = -1
		debit_note.insert()
		debit_note.submit()

		res = get_replay_journey("Purchase Invoice", pi_amended.name)
		journey = res["journey"]
		node_ids = {n["node_id"] for n in journey["nodes"]}

		self.assertIn(make_node_id("Purchase Invoice", pi1.name), node_ids)
		self.assertIn(make_node_id("Purchase Invoice", pi_amended.name), node_ids)
		self.assertIn(make_node_id("Purchase Invoice", debit_note.name), node_ids)

		edge_kinds = {e["edge_kind"] for e in journey["edges"]}
		self.assertIn("amendment", edge_kinds)
		self.assertIn("return", edge_kinds)

		# Verify bounded limits work cleanly
		bounded = get_journey("Purchase Invoice", pi_amended.name, {"max_nodes": 2})
		self.assertLessEqual(len(bounded["nodes"]), 2)
		self.assertTrue(bounded["limits"]["is_partial"])
		self.assertIn("max_nodes_reached", bounded["limits"]["truncation_reasons"])

	def test_version_diffs_child_changes_and_partial_history_honesty(self):
		po = self._make_po(qty=5, rate=100, submit=False)
		# Modify scalar field and child-table row while in Draft to generate a Version diff
		po.schedule_date = add_days(nowdate(), 5)
		po.items[0].qty = 7
		po.items[0].rate = 120
		po.save(ignore_version=False)

		nid = make_node_id("Purchase Order", po.name)
		draft_hist = get_journey_events([nid])
		draft_events = draft_hist["events"]
		draft_types = [e["event_type"] for e in draft_events]
		self.assertIn("Created", draft_types)
		self.assertIn("Updated", draft_types)

		draft_update_ev = next(e for e in draft_events if e["event_type"] == "Updated" and e["changes"])
		self.assertTrue(any(c["field"] == "total_qty" and c["label"] for c in draft_update_ev["changes"]))
		self.assertTrue(draft_update_ev["child_changes"]["row_changed"])
		row_change = draft_update_ev["child_changes"]["row_changed"][0]
		self.assertTrue(any(cc["field"] == "qty" for cc in row_change["changes"]))

		draft_detail = get_event_detail("Purchase Order", po.name, draft_update_ev["event_id"])
		self.assertEqual(draft_detail["state_analysis"]["state_mode"], "derived_from_versions")
		total_qty_state = next(
			f for f in draft_detail["state_analysis"]["derived_summary_fields"] if f["field"] == "total_qty"
		)
		self.assertTrue(total_qty_state["changed_in_this_event"])
		self.assertEqual(total_qty_state["previous_value"], "5")
		self.assertEqual(total_qty_state["value"], "7")

		# Now submit PO: Submitted must become the first event, suppressing Draft edits before submission
		po.add_comment("Comment", "Verified supplier rate change")
		po.docstatus = 1
		po.save(ignore_version=False)

		hist = get_journey_events([nid])
		events = hist["events"]
		self.assertEqual(events[0]["event_type"], "Submitted")
		self.assertNotIn("Created", [e["event_type"] for e in events])
		self.assertNotIn("Updated", [e["event_type"] for e in events])
		timestamps = [e["event_timestamp"] for e in events if e.get("event_timestamp")]
		self.assertEqual(timestamps, sorted(timestamps))

		# Also verify standalone child-row Version (e.g. Purchase Order Item) is surfaced on parent
		child_row = po.items[0]
		child_row.flags.ignore_validate_update_after_submit = True
		child_row.qty = 9
		child_row.save(ignore_version=False)
		hist_with_child = get_journey_events([nid])
		self.assertTrue(
			any(
				(e.get("source_record") or {}).get("child_doctype") == "Purchase Order Item"
				and e["child_changes"]["row_changed"]
				for e in hist_with_child["events"]
			)
		)

		# Now delete Timeline Audit Event and Version records to simulate purged history -> must honestly report partial
		frappe.db.delete("Timeline Audit Event", {"ref_doctype": "Purchase Order", "docname": po.name})
		frappe.db.delete("Version", {"ref_doctype": "Purchase Order", "docname": po.name})
		frappe.db.delete("Version", {"ref_doctype": "Purchase Order Item", "docname": child_row.name})
		hist_missing = get_journey_events([nid])
		comp = hist_missing["node_completeness"][nid]
		self.assertEqual(comp["status"], "partial_history")
		self.assertFalse(comp["can_derive_field_state"])

		inferred_sub = next(
			e for e in hist_missing["events"] if e["event_type"] == "Submitted" and e["confidence"] == "inferred"
		)
		self.assertIn("docstatus", inferred_sub["confidence_reason"].lower())
		detail_missing = get_event_detail("Purchase Order", po.name, inferred_sub["event_id"])
		self.assertEqual(detail_missing["state_analysis"]["state_mode"], "partial_only")

	def test_permission_isolation_and_restricted_user(self):
		# Create a test user with read access ONLY to Purchase Invoice (not Purchase Order)
		test_email = "itr_restricted@example.com"
		if not frappe.db.exists("User", test_email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": test_email,
					"first_name": "ITR",
					"last_name": "Restricted",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		else:
			user = frappe.get_doc("User", test_email)

		# Accounts User can read Purchase Invoice, let's ensure a clean role setup
		role_name = "_Test ITR PI Only Role"
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc({"doctype": "Role", "role_name": role_name}).insert(ignore_permissions=True)
		if not frappe.db.exists("Custom DocPerm", {"parent": "Purchase Invoice", "role": role_name}):
			frappe.get_doc(
				{
					"doctype": "Custom DocPerm",
					"parent": "Purchase Invoice",
					"parenttype": "DocType",
					"parentfield": "permissions",
					"role": role_name,
					"read": 1,
					"select": 1,
				}
			).insert(ignore_permissions=True)
		user.roles = []
		user.append("roles", {"role": role_name})
		user.save(ignore_permissions=True)

		po = self._make_po(qty=3, rate=50, submit=True)
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_invoice

		pi = make_purchase_invoice(po.name)
		pi.currency = self.currency
		pi.conversion_rate = 1
		pi.items[0].expense_account = self.expense_account
		pi.credit_to = self.payable_account
		pi.insert()
		pi.submit()

		with self.set_user(test_email):
			# Starting directly from unauthorized PO must fail with PermissionError
			with self.assertRaises(frappe.PermissionError):
				get_journey("Purchase Order", po.name)

			# Starting from authorized PI must hide unauthorized PO under default Hide policy
			res = get_replay_journey("Purchase Invoice", pi.name)
			node_ids = {n["node_id"] for n in res["journey"]["nodes"]}
			self.assertIn(make_node_id("Purchase Invoice", pi.name), node_ids)
			self.assertNotIn(make_node_id("Purchase Order", po.name), node_ids)
			self.assertIn("restricted_nodes_omitted", res["journey"]["limits"]["truncation_reasons"])

			# Directly querying events for unauthorized PO must return zero events for PO
			ev_res = get_journey_events([make_node_id("Purchase Order", po.name)])
			self.assertEqual(ev_res["events"], [])

	def test_submit_first_and_sequential_updates_audit_trail(self):
		# 1. Material Request (track_changes=0 in Frappe): submission is first event with initial snapshot
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Purchase",
				"company": self.company,
				"transaction_date": nowdate(),
				"schedule_date": add_days(nowdate(), 3),
				"items": [
					{
						"item_code": self.item_code,
						"qty": 3,
						"schedule_date": add_days(nowdate(), 3),
						"warehouse": self.warehouse,
					}
				],
			}
		).insert()
		mr.items[0].qty = 4
		mr.save()
		mr.submit()

		mr_nid = make_node_id("Material Request", mr.name)
		mr_hist = get_journey_events([mr_nid])
		mr_events = mr_hist["events"]
		self.assertEqual(len(mr_events), 1)
		self.assertEqual(mr_events[0]["event_type"], "Submitted")
		self.assertEqual(mr_events[0]["confidence"], "complete")
		self.assertEqual((mr_events[0].get("source_record") or {}).get("doctype"), "Timeline Audit Event")
		self.assertEqual(mr_hist["node_completeness"][mr_nid]["status"], "complete_tracking")

		mr_sub_detail = get_event_detail("Material Request", mr.name, mr_events[0]["event_id"])
		self.assertEqual(mr_sub_detail["state_analysis"]["state_mode"], "audit_snapshot")
		mr_snap = mr_sub_detail["state_analysis"]["captured_snapshot"]
		self.assertTrue(mr_snap["tables"])
		mr_item_fields = {f["field"]: f["value"] for f in mr_snap["tables"][0]["rows"][0]["fields"]}
		self.assertEqual(mr_item_fields.get("qty"), "4")

		# 2. Purchase Order: Submit (seq 1) -> Update 1 via update_child_qty_rate (seq 2) -> Update 2 (seq 3)
		po = self._make_po(qty=5, rate=100, submit=True)

		from erpnext.controllers.accounts_controller import update_child_qty_rate

		update_child_qty_rate(
			parent_doctype="Purchase Order",
			trans_items=frappe.as_json(
				[
					{
						"docname": po.items[0].name,
						"name": po.items[0].name,
						"item_code": self.item_code,
						"conversion_factor": 1,
						"uom": "Nos",
						"qty": 8,
						"rate": 100,
						"schedule_date": str(po.schedule_date),
						"idx": 1,
					}
				]
			),
			parent_doctype_name=po.name,
		)

		po.reload()
		po.flags.ignore_validate_update_after_submit = True
		new_sched = add_days(nowdate(), 7)
		po.schedule_date = new_sched
		po.items[0].qty = 10
		po.save(ignore_version=False)

		po_nid = make_node_id("Purchase Order", po.name)
		po_hist = get_journey_events([po_nid])
		po_events = po_hist["events"]

		self.assertEqual([e["event_type"] for e in po_events], ["Submitted", "Updated", "Updated"])
		self.assertTrue(all(e["confidence"] == "complete" for e in po_events))
		self.assertEqual(
			[(e.get("metadata") or {}).get("sequence_no") for e in po_events],
			[1, 2, 3],
		)

		# Verify initial Submitted snapshot still preserves qty=5 / grand_total=500 (not overwritten by later updates)
		sub_detail = get_event_detail("Purchase Order", po.name, po_events[0]["event_id"])
		sub_summary = {f["field"]: f["value"] for f in sub_detail["state_analysis"]["derived_summary_fields"]}
		self.assertEqual(sub_summary.get("total_qty"), "5")

		# Verify Update 1 captured old qty=5 -> new qty=8 cleanly
		upd1 = po_events[1]
		upd1_qty = next(c for c in upd1["changes"] if c["field"] == "total_qty")
		self.assertEqual(upd1_qty["old_value"], "5")
		self.assertEqual(upd1_qty["new_value"], "8")
		self.assertTrue(upd1["child_changes"]["row_changed"])
		upd1_child_qty = next(
			cc for cc in upd1["child_changes"]["row_changed"][0]["changes"] if cc["field"] == "qty"
		)
		self.assertEqual(upd1_child_qty["old_value"], "5")
		self.assertEqual(upd1_child_qty["new_value"], "8")

		# Verify Update 2 captured schedule_date change and old qty=8 -> new qty=10 sequentially after Update 1
		upd2 = po_events[2]
		upd2_sched = next(c for c in upd2["changes"] if c["field"] == "schedule_date")
		self.assertNotEqual(upd2_sched["old_value"], upd2_sched["new_value"])
		self.assertTrue(upd2["child_changes"]["row_changed"])
		upd2_child_qty = next(
			cc for cc in upd2["child_changes"]["row_changed"][0]["changes"] if cc["field"] == "qty"
		)
		self.assertEqual(upd2_child_qty["old_value"], "8")
		self.assertEqual(upd2_child_qty["new_value"], "10")

	def test_linked_document_change_detection_direct_and_indirect(self):
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Purchase",
				"company": self.company,
				"transaction_date": nowdate(),
				"schedule_date": add_days(nowdate(), 3),
				"items": [
					{
						"item_code": self.item_code,
						"qty": 10,
						"schedule_date": add_days(nowdate(), 3),
						"warehouse": self.warehouse,
					}
				],
			}
		).insert()
		mr.submit()

		# Submit Purchase Order (qty=4) linked to MR -> must record Updated event on MR with trigger provenance
		po = self._make_po(qty=4, rate=100, mr_name=mr.name, mr_item=mr.items[0].name, submit=True)

		# Also create an unrelated PO -> must NEVER appear in MR/PO linked changes
		unrelated_po = self._make_po(qty=2, rate=50, submit=True)

		mr_nid = make_node_id("Material Request", mr.name)
		po_nid = make_node_id("Purchase Order", po.name)

		hist_after_po = get_journey_events([mr_nid, po_nid])
		mr_events = [e for e in hist_after_po["events"] if e["source_name"] == mr.name]
		po_events = [e for e in hist_after_po["events"] if e["source_name"] == po.name]

		self.assertEqual([e["event_type"] for e in mr_events], ["Submitted", "Updated"])
		mr_upd1 = mr_events[1]
		self.assertEqual(mr_upd1["metadata"]["triggered_by"]["doctype"], "Purchase Order")
		self.assertEqual(mr_upd1["metadata"]["triggered_by"]["name"], po.name)
		mr_status_ch = next(c for c in mr_upd1["changes"] if c["field"] == "status")
		self.assertEqual(mr_status_ch["old_value"], "Pending")
		self.assertEqual(mr_status_ch["new_value"], "Partially Ordered")
		mr_pct_ch = next(c for c in mr_upd1["changes"] if c["field"] == "per_ordered")
		self.assertEqual(float(str(mr_pct_ch["old_value"]).rstrip("%")), 0.0)
		self.assertEqual(float(str(mr_pct_ch["new_value"]).rstrip("%")), 40.0)

		# Event Inspector on PO Submitted must list MR in affected_linked_documents
		po_sub_detail = get_event_detail("Purchase Order", po.name, po_events[0]["event_id"])
		affected_after_po = po_sub_detail["affected_linked_documents"]
		self.assertTrue(any(a["doctype"] == "Material Request" and a["name"] == mr.name for a in affected_after_po))
		mr_detail_after_po = get_event_detail("Material Request", mr.name, mr_upd1["event_id"])
		self.assertEqual(mr_detail_after_po["triggered_by"]["name"], po.name)

		# Update PO qty 4 -> 10 via update_child_qty_rate -> sequential MR update preserving earlier 40% history
		from erpnext.controllers.accounts_controller import update_child_qty_rate

		update_child_qty_rate(
			parent_doctype="Purchase Order",
			trans_items=frappe.as_json(
				[
					{
						"docname": po.items[0].name,
						"name": po.items[0].name,
						"item_code": self.item_code,
						"conversion_factor": 1,
						"uom": "Nos",
						"qty": 10,
						"rate": 100,
						"schedule_date": str(po.schedule_date),
						"idx": 1,
					}
				]
			),
			parent_doctype_name=po.name,
		)

		hist_after_upd = get_journey_events([mr_nid, po_nid])
		mr_events_2 = [e for e in hist_after_upd["events"] if e["source_name"] == mr.name]
		self.assertEqual([e["event_type"] for e in mr_events_2], ["Submitted", "Updated", "Updated"])
		# Earlier event #1 must retain old=0, new=40 (not overwritten!)
		mr_upd1_preserved = next(c for c in mr_events_2[1]["changes"] if c["field"] == "per_ordered")
		self.assertEqual(float(str(mr_upd1_preserved["new_value"]).rstrip("%")), 40.0)
		# Subsequent event #2 must show old=40 -> new=100
		mr_upd2_pct = next(c for c in mr_events_2[2]["changes"] if c["field"] == "per_ordered")
		self.assertEqual(float(str(mr_upd2_pct["old_value"]).rstrip("%")), 40.0)
		self.assertEqual(float(str(mr_upd2_pct["new_value"]).rstrip("%")), 100.0)

		# Submit Purchase Receipt (qty=5) -> detects BOTH direct PO change and indirect MR change
		pr = self._make_pr_from_po(po, qty=5, submit=True)
		pr_nid = make_node_id("Purchase Receipt", pr.name)
		hist_after_pr = get_journey_events([mr_nid, po_nid, pr_nid])
		pr_sub = next(e for e in hist_after_pr["events"] if e["source_name"] == pr.name and e["event_type"] == "Submitted")
		pr_sub_detail = get_event_detail("Purchase Receipt", pr.name, pr_sub["event_id"])
		pr_affected_keys = {(a["doctype"], a["name"]) for a in pr_sub_detail["affected_linked_documents"]}
		self.assertIn(("Purchase Order", po.name), pr_affected_keys)
		self.assertIn(("Material Request", mr.name), pr_affected_keys)
		self.assertNotIn(("Purchase Order", unrelated_po.name), pr_affected_keys)

		# Ensure unrelated PO events never appear in this journey
		self.assertFalse(any(e["source_name"] == unrelated_po.name for e in hist_after_pr["events"]))

