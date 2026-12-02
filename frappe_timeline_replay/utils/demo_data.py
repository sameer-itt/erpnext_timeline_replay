# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate, nowdate


def create_demo_data(company: str | None = None) -> dict:
	"""Create realistic P2P and O2C dummy transactions with Version history and Comments for Desk testing."""
	frappe.set_user("Administrator")

	company = _resolve_company(company)
	ctx = _ensure_master_data(company)

	existing_po = frappe.db.get_value(
		"Purchase Order",
		{"company": company, "supplier": ctx["supplier"], "docstatus": 1},
		"name",
	)
	if existing_po:
		return {
			"status": "already_exists",
			"company": company,
			"message": "Demo transactions already exist for this company.",
			"sample_po": existing_po,
		}

	p2p = _create_p2p_journey(ctx)
	o2c = _create_o2c_journey(ctx)
	amend_ret = _create_amendment_and_return_journey(ctx)

	frappe.db.commit()
	return {
		"status": "created",
		"company": company,
		"p2p_journey": p2p,
		"o2c_journey": o2c,
		"amendment_and_return_journey": amend_ret,
	}


def _resolve_company(company: str | None) -> str:
	if company and frappe.db.exists("Company", company):
		return company
	if frappe.db.exists("Company", "Indictrans"):
		return "Indictrans"
	default_comp = frappe.db.get_single_value("Global Defaults", "default_company")
	if default_comp and frappe.db.exists("Company", default_comp):
		return default_comp
	companies = frappe.get_all("Company", filters={"name": ("not like", "_Test%")}, pluck="name", limit=1)
	if companies:
		return companies[0]
	companies = frappe.get_all("Company", pluck="name", limit=1)
	if not companies:
		frappe.throw("No Company found on this site.")
	return companies[0]


def _ensure_master_data(company: str) -> dict:
	currency = frappe.db.get_value("Company", company, "default_currency") or "INR"
	cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
	warehouse = frappe.db.get_value(
		"Warehouse", {"company": company, "is_group": 0, "warehouse_name": ("not like", "%Transit%")}, "name"
	) or frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")

	if not warehouse:
		warehouse = frappe.get_doc(
			{"doctype": "Warehouse", "warehouse_name": "Demo Main Store", "company": company}
		).insert(ignore_permissions=True).name

	expense_account = (
		frappe.db.get_value("Company", company, "default_expense_account")
		or frappe.db.get_value("Account", {"company": company, "account_type": "Expense Account", "is_group": 0}, "name")
		or frappe.db.get_value("Account", {"company": company, "root_type": "Expense", "is_group": 0}, "name")
	)
	income_account = (
		frappe.db.get_value("Company", company, "default_income_account")
		or frappe.db.get_value("Account", {"company": company, "account_type": "Income Account", "is_group": 0}, "name")
		or frappe.db.get_value("Account", {"company": company, "root_type": "Income", "is_group": 0}, "name")
	)
	payable_account = frappe.db.get_value(
		"Company", company, "default_payable_account"
	) or frappe.db.get_value("Account", {"company": company, "account_type": "Payable", "is_group": 0}, "name")
	receivable_account = frappe.db.get_value(
		"Company", company, "default_receivable_account"
	) or frappe.db.get_value("Account", {"company": company, "account_type": "Receivable", "is_group": 0}, "name")
	cash_account = frappe.db.get_value(
		"Company", company, "default_cash_account"
	) or frappe.db.get_value(
		"Account", {"company": company, "account_type": ("in", ("Bank", "Cash")), "is_group": 0}, "name"
	)

	# Ensure Round Off & SRNB defaults are set so invoices submit smoothly
	updates = {}
	if not frappe.db.get_value("Company", company, "round_off_account") and expense_account:
		updates["round_off_account"] = (
			frappe.db.get_value("Account", {"company": company, "account_type": "Round Off", "is_group": 0}, "name")
			or expense_account
		)
	if not frappe.db.get_value("Company", company, "round_off_cost_center") and cost_center:
		updates["round_off_cost_center"] = cost_center
	if not frappe.db.get_value("Company", company, "stock_received_but_not_billed") and expense_account:
		updates["stock_received_but_not_billed"] = (
			frappe.db.get_value(
				"Account", {"company": company, "account_type": "Stock Received But Not Billed", "is_group": 0}, "name"
			)
			or expense_account
		)
	if updates:
		frappe.db.set_value("Company", company, updates)

	# Non-group Supplier Group / Customer Group / Territory / Item Group
	sup_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
	if not sup_group:
		sup_group = frappe.get_doc(
			{"doctype": "Supplier Group", "supplier_group_name": "Demo Suppliers", "is_group": 0}
		).insert(ignore_permissions=True).name

	cust_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
	if not cust_group:
		cust_group = frappe.get_doc(
			{"doctype": "Customer Group", "customer_group_name": "Demo Customers", "is_group": 0}
		).insert(ignore_permissions=True).name

	territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
	if not territory:
		territory = frappe.get_doc(
			{"doctype": "Territory", "territory_name": "Demo Territory", "is_group": 0}
		).insert(ignore_permissions=True).name

	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
	if not item_group:
		item_group = frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": "Demo Items", "is_group": 0}
		).insert(ignore_permissions=True).name

	if not frappe.db.exists("UOM", "Nos"):
		frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"}).insert(ignore_permissions=True)

	supplier = "Apex Industrial Supplies"
	if not frappe.db.exists("Supplier", supplier):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": supplier,
				"supplier_group": sup_group,
				"default_currency": currency,
			}
		).insert(ignore_permissions=True)

	customer = "Horizon Retail Corp"
	if not frappe.db.exists("Customer", customer):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": customer,
				"customer_group": cust_group,
				"territory": territory,
				"default_currency": currency,
			}
		).insert(ignore_permissions=True)

	item_a = "DEMO-SERVER-UNIT"
	if not frappe.db.exists("Item", item_a):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_a,
				"item_name": "Enterprise Server Rack Unit",
				"item_group": item_group,
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_purchase_item": 1,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)

	item_b = "DEMO-NETWORK-SWITCH"
	if not frappe.db.exists("Item", item_b):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_b,
				"item_name": "Managed 48-Port Switch",
				"item_group": item_group,
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_purchase_item": 1,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)

	return {
		"company": company,
		"currency": currency,
		"warehouse": warehouse,
		"cost_center": cost_center,
		"expense_account": expense_account,
		"income_account": income_account,
		"payable_account": payable_account,
		"receivable_account": receivable_account,
		"cash_account": cash_account,
		"supplier": supplier,
		"customer": customer,
		"item_a": item_a,
		"item_b": item_b,
	}


def _create_p2p_journey(ctx: dict) -> dict:
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
	from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
	from erpnext.buying.doctype.request_for_quotation.request_for_quotation import (
		make_supplier_quotation_from_rfq,
	)
	from erpnext.buying.doctype.supplier_quotation.supplier_quotation import make_purchase_order
	from erpnext.stock.doctype.material_request.material_request import make_request_for_quotation
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	# 1. Material Request (track_changes off by default)
	mr = frappe.get_doc(
		{
			"doctype": "Material Request",
			"material_request_type": "Purchase",
			"company": ctx["company"],
			"transaction_date": nowdate(),
			"schedule_date": add_days(nowdate(), 7),
			"items": [
				{
					"item_code": ctx["item_a"],
					"qty": 10,
					"schedule_date": add_days(nowdate(), 7),
					"warehouse": ctx["warehouse"],
				},
				{
					"item_code": ctx["item_b"],
					"qty": 4,
					"schedule_date": add_days(nowdate(), 7),
					"warehouse": ctx["warehouse"],
				},
			],
		}
	).insert(ignore_permissions=True)
	mr.add_comment("Comment", "Initial procurement request raised by Infrastructure team.")
	mr.docstatus = 1
	mr.save(ignore_permissions=True, ignore_version=False)

	# 2. Request for Quotation
	rfq = make_request_for_quotation(mr.name)
	rfq.company = ctx["company"]
	rfq.transaction_date = nowdate()
	rfq.message_for_supplier = "Please provide your best quote for Q4 rack deployment."
	rfq.append("suppliers", {"supplier": ctx["supplier"]})
	rfq.insert(ignore_permissions=True)
	rfq.docstatus = 1
	rfq.save(ignore_permissions=True, ignore_version=False)

	# 3. Supplier Quotation
	sq = make_supplier_quotation_from_rfq(rfq.name, for_supplier=ctx["supplier"])
	sq.currency = ctx["currency"]
	sq.conversion_rate = 1
	sq.items[0].rate = 1200
	sq.items[1].rate = 450
	sq.insert(ignore_permissions=True)
	sq.add_comment("Comment", "Supplier offered volume pricing for 10 server units.")
	sq.docstatus = 1
	sq.save(ignore_permissions=True, ignore_version=False)

	# 4. Purchase Order with real Version edits
	po = make_purchase_order(sq.name)
	po.currency = ctx["currency"]
	po.conversion_rate = 1
	po.items[0].warehouse = ctx["warehouse"]
	po.items[1].warehouse = ctx["warehouse"]
	po.insert(ignore_permissions=True)

	# Edit 1: Update confirmation reference, delivery schedule, and switch qty -> creates Version diff
	po.order_confirmation_no = "APEX-CONF-2026-88"
	po.order_confirmation_date = getdate(nowdate())
	po.items[0].schedule_date = getdate(add_days(nowdate(), 10))
	po.items[1].qty = 5
	po.save(ignore_permissions=True, ignore_version=False)
	po.add_comment("Comment", "Updated supplier confirmation APEX-CONF-2026-88 and increased switches to 5.")

	po.docstatus = 1
	po.save(ignore_permissions=True, ignore_version=False)

	# 5. Two Partial Purchase Receipts
	pr1 = make_purchase_receipt(po.name)
	pr1.currency = ctx["currency"]
	pr1.conversion_rate = 1
	pr1.items[0].qty = 6
	pr1.items[1].qty = 2
	pr1.items[0].warehouse = ctx["warehouse"]
	pr1.items[1].warehouse = ctx["warehouse"]
	pr1.insert(ignore_permissions=True)
	pr1.supplier_delivery_note = "APEX-DN-101"
	pr1.save(ignore_permissions=True, ignore_version=False)
	pr1.docstatus = 1
	pr1.save(ignore_permissions=True, ignore_version=False)

	pr2 = make_purchase_receipt(po.name)
	pr2.currency = ctx["currency"]
	pr2.conversion_rate = 1
	pr2.items[0].qty = 4
	pr2.items[1].qty = 3
	pr2.items[0].warehouse = ctx["warehouse"]
	pr2.items[1].warehouse = ctx["warehouse"]
	pr2.insert(ignore_permissions=True)
	pr2.supplier_delivery_note = "APEX-DN-102"
	pr2.save(ignore_permissions=True, ignore_version=False)
	pr2.docstatus = 1
	pr2.save(ignore_permissions=True, ignore_version=False)

	# 6. Two Purchase Invoices against the partial receipts
	pi1 = make_purchase_invoice(pr1.name)
	pi1.currency = ctx["currency"]
	pi1.conversion_rate = 1
	pi1.credit_to = ctx["payable_account"]
	for it in pi1.items:
		it.expense_account = ctx["expense_account"]
	pi1.insert(ignore_permissions=True)
	pi1.bill_no = "INV-APEX-001"
	pi1.save(ignore_permissions=True, ignore_version=False)
	pi1.add_comment("Comment", "First partial shipment verified and billed.")
	pi1.docstatus = 1
	pi1.save(ignore_permissions=True, ignore_version=False)

	pi2 = make_purchase_invoice(pr2.name)
	pi2.currency = ctx["currency"]
	pi2.conversion_rate = 1
	pi2.credit_to = ctx["payable_account"]
	for it in pi2.items:
		it.expense_account = ctx["expense_account"]
	pi2.insert(ignore_permissions=True)
	pi2.bill_no = "INV-APEX-002"
	pi2.save(ignore_permissions=True, ignore_version=False)
	pi2.docstatus = 1
	pi2.save(ignore_permissions=True, ignore_version=False)

	# 7. Payment Entry paying PI-1
	pe = get_payment_entry("Purchase Invoice", pi1.name)
	if not pe.paid_from:
		pe.paid_from = ctx["cash_account"]
	pe.reference_no = "WIRE-P2P-9001"
	pe.reference_date = nowdate()
	pe.insert(ignore_permissions=True)
	pe.docstatus = 1
	pe.save(ignore_permissions=True, ignore_version=False)

	return {
		"Material Request": mr.name,
		"Request for Quotation": rfq.name,
		"Supplier Quotation": sq.name,
		"Purchase Order": po.name,
		"Purchase Receipts": [pr1.name, pr2.name],
		"Purchase Invoices": [pi1.name, pi2.name],
		"Payment Entry": pe.name,
	}


def _create_o2c_journey(ctx: dict) -> dict:
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
	from erpnext.selling.doctype.quotation.quotation import make_sales_order
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

	# 1. Quotation (earliest O2C stage; track_changes disabled by default)
	qtn = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": ctx["customer"],
			"company": ctx["company"],
			"currency": ctx["currency"],
			"conversion_rate": 1,
			"transaction_date": nowdate(),
			"items": [
				{"item_code": ctx["item_a"], "qty": 6, "rate": 1800},
				{"item_code": ctx["item_b"], "qty": 3, "rate": 750},
			],
		}
	).insert(ignore_permissions=True)
	qtn.add_comment("Comment", "Customer quotation sent for Q4 datacenter expansion.")
	qtn.docstatus = 1
	qtn.save(ignore_permissions=True, ignore_version=False)

	# 2. Sales Order with Draft edits (Version diffs)
	so = make_sales_order(qtn.name)
	so.currency = ctx["currency"]
	so.conversion_rate = 1
	so.delivery_date = getdate(add_days(nowdate(), 10))
	for it in so.items:
		it.warehouse = ctx["warehouse"]
		it.delivery_date = getdate(add_days(nowdate(), 10))
	so.insert(ignore_permissions=True)

	so.po_no = "HORIZON-PO-442"
	so.po_date = getdate(nowdate())
	so.items[0].delivery_date = getdate(add_days(nowdate(), 12))
	so.items[1].qty = 4
	so.save(ignore_permissions=True, ignore_version=False)
	so.add_comment("Comment", "Recorded customer PO HORIZON-PO-442 and updated delivery schedule.")
	so.docstatus = 1
	so.save(ignore_permissions=True, ignore_version=False)

	# 3. Split Delivery Notes (partial deliveries)
	dn1 = make_delivery_note(so.name)
	dn1.currency = ctx["currency"]
	dn1.conversion_rate = 1
	dn1.items[0].qty = 4
	dn1.items[1].qty = 2
	for it in dn1.items:
		it.warehouse = ctx["warehouse"]
	dn1.insert(ignore_permissions=True)
	dn1.lr_no = "TRK-O2C-101"
	dn1.save(ignore_permissions=True, ignore_version=False)
	dn1.docstatus = 1
	dn1.save(ignore_permissions=True, ignore_version=False)

	dn2 = make_delivery_note(so.name)
	dn2.currency = ctx["currency"]
	dn2.conversion_rate = 1
	dn2.items[0].qty = 2
	dn2.items[1].qty = 1
	for it in dn2.items:
		it.warehouse = ctx["warehouse"]
	dn2.insert(ignore_permissions=True)
	dn2.lr_no = "TRK-O2C-102"
	dn2.save(ignore_permissions=True, ignore_version=False)
	dn2.docstatus = 1
	dn2.save(ignore_permissions=True, ignore_version=False)

	# 4. Sales Invoices (one per delivery)
	si1 = make_sales_invoice(dn1.name)
	si1.currency = ctx["currency"]
	si1.conversion_rate = 1
	si1.debit_to = ctx["receivable_account"]
	for it in si1.items:
		it.income_account = ctx["income_account"]
	si1.insert(ignore_permissions=True)
	si1.remarks = "First shipment invoice"
	si1.save(ignore_permissions=True, ignore_version=False)
	si1.docstatus = 1
	si1.save(ignore_permissions=True, ignore_version=False)

	si2 = make_sales_invoice(dn2.name)
	si2.currency = ctx["currency"]
	si2.conversion_rate = 1
	si2.debit_to = ctx["receivable_account"]
	for it in si2.items:
		it.income_account = ctx["income_account"]
	si2.insert(ignore_permissions=True)
	si2.docstatus = 1
	si2.save(ignore_permissions=True, ignore_version=False)

	# 5. Customer Payment Entry against SI-1
	pe = get_payment_entry("Sales Invoice", si1.name)
	if not pe.paid_to:
		pe.paid_to = ctx["cash_account"]
	pe.reference_no = "ACH-O2C-7701"
	pe.reference_date = nowdate()
	pe.insert(ignore_permissions=True)
	pe.docstatus = 1
	pe.save(ignore_permissions=True, ignore_version=False)

	return {
		"Quotation": qtn.name,
		"Sales Order": so.name,
		"Delivery Notes": [dn1.name, dn2.name],
		"Sales Invoices": [si1.name, si2.name],
		"Payment Entry": pe.name,
	}


def _create_amendment_and_return_journey(ctx: dict) -> dict:
	from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

	# Cancelled -> Amended Purchase Invoice -> Debit Note (Return)
	pi_orig = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"supplier": ctx["supplier"],
			"company": ctx["company"],
			"currency": ctx["currency"],
			"conversion_rate": 1,
			"posting_date": nowdate(),
			"credit_to": ctx["payable_account"],
			"items": [
				{
					"item_code": ctx["item_b"],
					"qty": 3,
					"rate": 500,
					"expense_account": ctx["expense_account"],
				}
			],
		}
	).insert(ignore_permissions=True)
	pi_orig.docstatus = 1
	pi_orig.save(ignore_permissions=True, ignore_version=False)
	pi_orig.add_comment("Comment", "Submitted with incorrect unit price 500; cancelling to amend.")
	pi_orig.docstatus = 2
	pi_orig.save(ignore_permissions=True, ignore_version=False)

	pi_amended = frappe.copy_doc(pi_orig)
	pi_amended.docstatus = 0
	pi_amended.amended_from = pi_orig.name
	pi_amended.items[0].rate = 450
	pi_amended.insert(ignore_permissions=True)
	pi_amended.add_comment("Comment", "Amended with corrected unit price 450.")
	pi_amended.docstatus = 1
	pi_amended.save(ignore_permissions=True, ignore_version=False)

	debit_note = make_debit_note(pi_amended.name)
	debit_note.items[0].qty = -1
	debit_note.insert(ignore_permissions=True)
	debit_note.add_comment("Comment", "Returned 1 damaged switch unit against amended invoice.")
	debit_note.docstatus = 1
	debit_note.save(ignore_permissions=True, ignore_version=False)

	return {
		"Purchase Invoice (Cancelled)": pi_orig.name,
		"Purchase Invoice (Amended)": pi_amended.name,
		"Debit Note (Return)": debit_note.name,
	}
