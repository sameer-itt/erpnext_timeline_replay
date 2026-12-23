### Interactive Timeline Replay

A unified transaction journey, audit history and historical replay utility for Frappe ERPNext

### Installation

Choose the branch that matches your Frappe / ERPNext version:

#### Frappe / ERPNext v16 (`Python >= 3.14`)

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/sameer-itt/erpnext_timeline_replay --branch version-16
bench --site <your-site> install-app frappe_timeline_replay
```

#### Frappe / ERPNext v15 (`Python >= 3.10`)

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/sameer-itt/erpnext_timeline_replay --branch version-15
bench --site <your-site> install-app frappe_timeline_replay
```

### Requirements & Notes

- Requires `erpnext` (no additional external PyPI dependencies).
- Works retroactively on existing historical ERPNext documents via link traversal, `Version`, `Comment`, and `Activity Log`; immutable `Timeline Audit Event` snapshots and cross-document trigger provenance are captured from installation onward.
- Uses cross-DocType batched tuple-`IN` loading (chunked for large datasets), skips heavy `snapshot_data` blobs during timeline list fetches, caches negative BFS lookups, and selectively loads child tables that have `track_changes` or referenced `row_changed` diffs.
- All new features target **`version-16`**; **`version-15`** receives critical compatibility/bug fixes.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/frappe_timeline_replay
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
