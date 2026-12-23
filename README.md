# Interactive Timeline Replay (`frappe_timeline_replay`)

A unified transaction journey visualizer, audit history viewer, and chronological replay utility for **Frappe / ERPNext**.

> **Active Branch: `version-15`** — targets **Frappe / ERPNext v15** (`Python >= 3.10`). Receives compatibility and bug/security fixes.  
> Looking for ERPNext v16 and the latest features? Use the **[`version-16`](https://github.com/sameer-itt/erpnext_timeline_replay/tree/version-16)** branch (`Python >= 3.14`).

---

## Key Features

### End-to-End Transaction Journey Graph
- **Cross-flow discovery** spanning **Order-to-Cash (O2C)**, **Procure-to-Pay (P2P)**, **Manufacturing**, and **Shared settlement/inventory** documents from any supported starting transaction.
- **Returns, amendments, and skip links** rendered with distinct line styles and color-matched arrowheads (Flow, Skip Link, Amendment, Return / Credit-Debit Note).
- **Interactive graph controls**:
  - Traversal scope selector: **All Connected**, **Upstream**, or **Downstream**.
  - **Auto 5-column focus window** with left/right `+ N col(s)` expanders and **Show All / Focus 5 Cols** toggle.
  - **Minimize / Expand individual cards (`−` / `+`)** to compact chips (`Expand All (N)` to restore) so you can focus on specific documents.
  - **Zoom (`− / % / +`)**, **Fit to View**, **Fullscreen mode (`Esc`)**, drag-to-pan, and always-visible horizontal & vertical scrollbars.
  - **Detailed & Compact views**, **Hide / Show Cancelled** toggle, branch highlighting on hover, and **SVG / 2× PNG export**.
  - Card indicators for status, currency amount / quantity progress (`produced / qty`), elapsed-time deltas between stages (`+2d`), comment counts (clickable to filter comments), and event counts.

### Chronological Event Timeline & Audit Replay
- **Step-by-step replay** (`Prev` / `Play` / `Next` + scrubber slider) synced with graph highlighting.
- **Filters**: DocType, User / Actor, Event Type, Date range (`From` / `To`), and free-text search.
- **Event detail & honest state analysis**:
  - `audit_snapshot`: immutable full-document snapshot captured at submission, post-submit update, or cancellation (for events captured after installation).
  - `derived_from_versions`: state reconstructed backwards from Frappe `Version` diffs when tracking is complete.
  - `partial_only`: clearly flags documents where change tracking was disabled or records are incomplete—never fabricates missing historical values.
- **Cross-document trigger provenance**: shows which document action triggered updates on linked documents (`triggered_by` / `affected_linked_docs`) once live hooks are active.
- **Table View** alternative alongside Graph View.

### Security & Permissions
- Server-side read permission enforcement on every starting document, discovered node, event, and linked trigger reference (Role, User Permissions, Company restrictions, field `permlevel` masking as `[Restricted]`).
- Configurable inaccessible node policy: **Hide** or **Restricted Placeholder** (opaque hash ID; never leaks document names or metadata).

---

## Supported DocTypes (16 Default)

| Workflow Family | DocType | Stage Order | Default ERPNext `track_changes` |
|---|---|---:|---|
| P2P | `Material Request` | 10 | `0` (inferred lifecycle if pre-install) |
| P2P | `Request for Quotation` | 20 | `0` (inferred lifecycle if pre-install) |
| P2P | `Supplier Quotation` | 30 | `0` (inferred lifecycle if pre-install) |
| P2P | `Purchase Order` | 40 | `1` |
| P2P | `Purchase Receipt` | 50 | `1` |
| P2P | `Landed Cost Voucher` | 58 | `0` (inferred lifecycle if pre-install) |
| P2P | `Purchase Invoice` | 60 | `1` |
| O2C | `Quotation` | 10 | `0` (inferred lifecycle if pre-install) |
| O2C | `Sales Order` | 20 | `1` |
| O2C | `Delivery Note` | 30 | `1` |
| O2C | `Sales Invoice` | 40 | `1` |
| Manufacturing | `Production Plan` | 25 | `0` (inferred lifecycle if pre-install) |
| Manufacturing | `Work Order` | 35 | `1` |
| Manufacturing | `Job Card` | 45 | `1` |
| Shared (`Both`) | `Stock Entry` | 55 | `1` |
| Shared (`Both`) | `Payment Entry` | 70 | `1` |

`57` default relationship rules are seeded idempotently on install and migrate (covering header links, child-table links, dynamic links, returns, and amendments). Additional DocTypes and rules can be configured in Desk without modifying code.

---

## Requirements

| Branch | Frappe / ERPNext | Python | Required Apps | External PyPI Deps |
|---|---|---|---|---|
| **`version-16`** | `v16` | `>= 3.14` | `erpnext` | None |
| **`version-15`** | `v15` | `>= 3.10` | `erpnext` | None |

---

## Installation

```bash
cd $PATH_TO_YOUR_BENCH

# For Frappe / ERPNext v16
bench get-app https://github.com/sameer-itt/erpnext_timeline_replay --branch version-16

# For Frappe / ERPNext v15
bench get-app https://github.com/sameer-itt/erpnext_timeline_replay --branch version-15

# Install on your site (runs seed_defaults automatically)
bench --site <your-site> install-app frappe_timeline_replay
bench --site <your-site> migrate
bench --site <your-site> clear-cache
```

---

## Usage

### 1. From Any Supported Document
Open any configured document (e.g., **Sales Order**, **Purchase Order**, **Work Order**, **Purchase Receipt**, **Payment Entry**, etc.) and click the **Replay Journey** button. This opens the replay page pre-loaded with that document.

### 2. Directly From the Replay Page
Navigate to `/app/timeline-replay` (or search **Interactive Timeline Replay** in the Awesome Bar):
1. Choose a **Starting DocType** and **Document**.
2. Choose **Traversal Scope** (`All Connected`, `Upstream`, or `Downstream`).
3. Click **Load Journey**.
4. Use the graph toolbar to zoom, switch views, hide cancelled docs, collapse/expand columns or cards, or export SVG/PNG.
5. Click any card to filter the timeline to that document, click the comment badge to filter comments, click `↗` on a document ID to open the form, or press **Play** to step through events chronologically.

### 3. Configuration DocTypes
All settings live under the **Interactive Timeline Replay** module:
- **`Timeline Replay Settings`** (Single): enable/disable app, `max_traversal_depth`, `max_nodes`, `max_events`, `inaccessible_node_policy` (`Hide` / `Restricted Placeholder`), toggle Comments / Activity Logs / Workflow Logs, and manage the **`enabled_doctypes`** table (`Timeline Supported DocType`).
- **`Timeline Relationship Rule`**: configure custom Header Link, Child Table Link, Child Table Dynamic Link, or Amendment traversal rules with direction (`Upstream` / `Downstream` / `Both`), label, and priority.
- **`Timeline Event Mapping`**: map source record types (`Version`, `Comment`, `Activity Log`, `Document Lifecycle`) and actions to normalized timeline event types.
- **`Timeline Audit Event`**: immutable audit records created automatically on `on_submit`, `on_update_after_submit`, `on_cancel`, and linked `on_change` events.

> **Tip for large chains:** If a deep Manufacturing + P2P + O2C journey shows as partial/truncated, increase `max_traversal_depth` (e.g., `12`), `max_nodes`, or `max_events` in **Timeline Replay Settings**.

---

## Historical Data Support

The app works on **pre-existing historical transactions** with honest completeness reporting:
- **Graph & link structure**: works **100% retroactively** by querying ERPNext's live link fields.
- **Comments, Workflow logs, Activity Logs & `Version` diffs**: work retroactively wherever Frappe retained them.
- **Immutable `Timeline Audit Event` snapshots & cross-document trigger links**: captured only for actions occurring **after** installation.
- **DocTypes with `track_changes = 0`** (`Material Request`, `RFQ`, `Supplier Quotation`, `Landed Cost Voucher`, `Quotation`, `Production Plan`): pre-install submit/cancel events are shown as **inferred** and labeled `tracking_disabled` / `partial_only`.

---

## Data-Loading & Performance Architecture

- **Cross-DocType tuple-`IN` batching**: fetches `Timeline Audit Event`, `Version`, `Comment`, and `Activity Log` across all discovered `(doctype, name)` pairs in batched ANSI-SQL queries (chunked at `500` pairs; works on MariaDB, MySQL, and PostgreSQL).
- **Lightweight timeline fetches**: selects `CASE WHEN snapshot_data IS NOT NULL AND snapshot_data != '' THEN 1 ELSE 0 END AS has_snapshot` during list fetches, loading the full JSON snapshot only when opening an individual event detail.
- **Selective child-table loading**: pre-scans parent diffs and queries only child tables with `track_changes = 1` or referenced `row_changed` entries, batching child `Version` lookups into one query.
- **Bounded BFS with negative lookup caching**: missing and unauthorized documents are cached across BFS hops so they are checked at most once per journey.
- **No duplicate verification in combined calls**: `get_replay_journey` passes already-verified node summaries into event collection while keeping full server-side checks on standalone endpoints.

---

## Whitelisted API Endpoints

All endpoints live under `frappe_timeline_replay.api.timeline`:

| Endpoint | Purpose |
|---|---|
| `get_journey(doctype, name, options=None)` | Discover connected transaction graph with permission checks and truncation metadata. |
| `get_journey_events(nodes, filters=None)` | Fetch normalized, permission-checked, chronologically sorted events + completeness summary. |
| `get_event_detail(doctype, name, event_id)` | Full field/child diffs, technical payload, trigger provenance, and honest state snapshot. |
| `get_replay_journey(doctype, name, options=None, filters=None)` | Combined graph + timeline endpoint used by the Desk page. |
| `get_relationship_config(doctype=None)` | Effective settings, enabled DocTypes, and active relationship rules. |
| `get_supported_doctypes()` | Enabled starting DocTypes sorted by workflow family and stage order. |

---

## Running Tests

```bash
bench --site <your-site> set-config allow_tests true
bench --site <your-site> run-tests --app frappe_timeline_replay
bench --site <your-site> set-config allow_tests false
```

The test suite covers configuration/exclusions, P2P partial receipts & payments, O2C journeys, returns/amendments/cycle safety, permission isolation & restricted placeholders, submit-first sequential audit trails, direct & indirect linked document change detection, and partial-history honesty.

---

## Branch Policy & Contributing

- **`version-16`**: active branch for Frappe/ERPNext v16 and all new features.
- **`version-15`**: Frappe/ERPNext v15 compatibility and bug/security fixes.

Development formatting uses `pre-commit` (`ruff`, `eslint`, `prettier`, `pyupgrade`):

```bash
cd apps/frappe_timeline_replay
pre-commit install
```

## License

MIT — see [license.txt](license.txt).
