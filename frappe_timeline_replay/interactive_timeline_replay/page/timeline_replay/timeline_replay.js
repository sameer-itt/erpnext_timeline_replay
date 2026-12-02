/* Interactive Timeline Replay Desk Page */
frappe.pages["timeline-replay"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Interactive Timeline Replay"),
		single_column: true,
	});

	wrapper.replay_controller = new InteractiveTimelineReplay(page, wrapper);
};

frappe.pages["timeline-replay"].on_page_show = function (wrapper) {
	if (wrapper.replay_controller) {
		wrapper.replay_controller.handle_route();
	}
};

class InteractiveTimelineReplay {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = wrapper;
		this.$main = $(wrapper).find(".layout-main-section");
		this.state = {
			doctype: null,
			name: null,
			scope: "all",
			view_mode: "graph", // graph | table
			changes_only: false,
			selected_node_id: null,
			selected_event_id: null,
			cursor_index: -1,
			play_timer: null,
			supported_doctypes: [],
			journey: null,
			history: null,
			filters: {
				doctype: "",
				actor: "",
				event_type: "",
				from_date: "",
				to_date: "",
				search: "",
			},
		};
		this._render_shell();
		this._load_supported_doctypes();
	}

	_esc(val) {
		return frappe.utils.escape_html(val == null ? "" : String(val));
	}

	_doc_href(doctype, name) {
		return `/desk/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}`;
	}

	_open_document(doctype, name) {
		if (!doctype || !name) return;
		frappe.set_route("Form", doctype, name);
	}

	_format_ts(ts) {
		if (!ts) return "";
		return String(ts).trim().replace(/(\d{2}:\d{2}:\d{2})\.\d+/, "$1");
	}

	_format_event_ts_label(ev) {
		if (!ev || ev.timestamp_status === "unavailable" || !ev.event_timestamp) {
			return __("Not available");
		}
		const formatted = this._format_ts(ev.event_timestamp);
		return ev.timestamp_status === "inferred" ? `${formatted} (${__("Inferred")})` : formatted;
	}

	_format_val_html(val, variant = "plain") {
		if (val === null || val === undefined || val === "") {
			return `<span class="itr-val-empty">(${__("empty")})</span>`;
		}
		const escaped = this._esc(val);
		if (variant === "old") return `<span class="itr-val-old">${escaped}</span>`;
		if (variant === "new") return `<span class="itr-val-new">${escaped}</span>`;
		return escaped;
	}

	_render_shell() {
		this.$main.html(`
			<div class="itr-root">
				<div class="itr-card">
					<div class="itr-selector-bar">
						<div class="itr-selector-field" id="itr-sel-doctype"></div>
						<div class="itr-selector-field" id="itr-sel-docname"></div>
						<div class="itr-selector-field" style="max-width: 190px;">
							<label class="control-label" style="font-size: 12px;">${__("Traversal Scope")}</label>
							<select class="form-control input-sm" id="itr-scope-select">
								<option value="all">${__("All Connected (P2P / O2C)")}</option>
								<option value="upstream">${__("Upstream Only")}</option>
								<option value="downstream">${__("Downstream Only")}</option>
							</select>
						</div>
						<div>
							<button class="btn btn-primary btn-sm" id="itr-load-btn">${__("Load Journey")}</button>
						</div>
					</div>
				</div>
				<div id="itr-content-area">
					<div class="itr-card itr-empty">
						${__("Select a configured P2P or O2C transaction above, or open Replay Journey from a transaction form.")}
					</div>
				</div>
			</div>
		`);

		this.dt_control = frappe.ui.form.make_control({
			parent: this.$main.find("#itr-sel-doctype"),
			df: {
				fieldtype: "Select",
				label: __("Starting DocType"),
				fieldname: "doctype",
				options: [],
				change: () => {
					const dt = this.dt_control.get_value();
					if (this.dn_control) {
						this.dn_control.df.options = dt || "";
						this.dn_control.set_value("");
						this.dn_control.refresh();
					}
				},
			},
			render_input: true,
		});

		this.dn_control = frappe.ui.form.make_control({
			parent: this.$main.find("#itr-sel-docname"),
			df: {
				fieldtype: "Link",
				label: __("Document"),
				fieldname: "docname",
				options: "",
			},
			render_input: true,
		});

		this.$main.find("#itr-scope-select").on("change", () => {
			this.state.scope = this.$main.find("#itr-scope-select").val() || "all";
			if (this.state.doctype && this.state.name) {
				this.load_journey(this.state.doctype, this.state.name);
			}
		});

		this.$main.find("#itr-load-btn").on("click", () => {
			const dt = this.dt_control.get_value();
			const dn = this.dn_control.get_value();
			if (!dt || !dn) {
				frappe.msgprint(__("Please select both a Starting DocType and Document."));
				return;
			}
			this.reload_journey(dt, dn, { reset_filters: true });
		});
	}

	_load_supported_doctypes() {
		frappe.xcall("frappe_timeline_replay.api.timeline.get_supported_doctypes").then((rows) => {
			this.state.supported_doctypes = rows || [];
			const opts = [""].concat(this.state.supported_doctypes.map((r) => r.doctype_name));
			this.dt_control.df.options = opts;
			this.dt_control.refresh();
			if (this.state.doctype) {
				this.dt_control.set_value(this.state.doctype);
				this.dn_control.df.options = this.state.doctype;
				this.dn_control.refresh();
				if (this.state.name) {
					this.dn_control.set_value(this.state.name);
				}
			}
		});
	}

	reload_journey(dt, dn, { reset_filters = false } = {}) {
		this._stop_playback();
		this.state.doctype = dt;
		this.state.name = dn;
		this.state.scope = this.$main.find("#itr-scope-select").val() || "all";
		this.state.selected_node_id = null;
		this.state.selected_event_id = null;
		this.state.cursor_index = -1;
		this.state.journey = null;
		this.state.history = null;
		if (reset_filters) {
			this.state.filters = {
				doctype: "",
				actor: "",
				event_type: "",
				from_date: "",
				to_date: "",
				search: "",
			};
		}

		const currentRoute = frappe.get_route();
		const sameRoute =
			currentRoute[0] === "timeline-replay" &&
			currentRoute[1] === dt &&
			currentRoute.slice(2).join("/") === dn;
		if (!sameRoute) {
			this._skip_next_route_load = true;
			frappe.set_route("timeline-replay", dt, dn);
		}
		this.load_journey(dt, dn);
	}

	handle_route() {
		if (this._skip_next_route_load) {
			this._skip_next_route_load = false;
			return;
		}
		const route = frappe.get_route();
		if (route.length >= 3 && route[1] && route[2]) {
			const dt = route[1];
			const dn = route.slice(2).join("/");
			const docChanged = dt !== this.state.doctype || dn !== this.state.name;
			this.state.doctype = dt;
			this.state.name = dn;
			if (docChanged) {
				this.state.selected_node_id = null;
				this.state.selected_event_id = null;
				this.state.cursor_index = -1;
				this.state.filters = {
					doctype: "",
					actor: "",
					event_type: "",
					from_date: "",
					to_date: "",
					search: "",
				};
			}
			this._stop_playback();
			if (this.dt_control) {
				this.dt_control.set_value(dt);
				this.dn_control.df.options = dt;
				this.dn_control.refresh();
				this.dn_control.set_value(dn);
			}
			this.load_journey(dt, dn);
		}
	}

	load_journey(doctype, name) {
		this._stop_playback();
		const seq = (this._load_seq = (this._load_seq || 0) + 1);
		const $area = this.$main.find("#itr-content-area");
		const $btn = this.$main.find("#itr-load-btn");
		$btn.prop("disabled", true).text(__("Refreshing..."));
		$area.html(`<div class="itr-card itr-empty">${__("Discovering transaction journey and collecting audit history...")}</div>`);

		const restoreBtn = () => {
			if (seq === this._load_seq) {
				$btn.prop("disabled", false).text(__("Load Journey"));
			}
		};

		frappe
			.xcall("frappe_timeline_replay.api.timeline.get_replay_journey", {
				doctype,
				name,
				options: { scope: this.state.scope },
				filters: this._active_filters(),
			})
			.then((res) => {
				if (seq !== this._load_seq) return;
				restoreBtn();
				this.state.journey = res.journey;
				this.state.history = res.history;
				const events = this._visible_events();
				if (events.length) {
					const idx = events.findIndex((e) => e.event_id === this.state.selected_event_id);
					this.state.cursor_index = idx >= 0 ? idx : 0;
					this.state.selected_event_id = events[this.state.cursor_index].event_id;
				} else {
					this.state.cursor_index = -1;
					this.state.selected_event_id = null;
				}
				this._render_journey_view();
				if (this.state.selected_event_id) {
					this._load_event_detail(events[this.state.cursor_index]);
				}
			})
			.catch((err) => {
				if (seq !== this._load_seq) return;
				restoreBtn();
				const msg = (err && err.message) || __("Unable to load transaction journey.");
				$area.html(`<div class="itr-card itr-empty text-danger">${this._esc(msg)}</div>`);
			});
	}

	_reload_events_only() {
		if (!this.state.journey) return;
		this._stop_playback();
		const node_ids = (this.state.journey.nodes || [])
			.filter((n) => !n.is_restricted)
			.map((n) => n.node_id);

		frappe
			.xcall("frappe_timeline_replay.api.timeline.get_journey_events", {
				nodes: node_ids,
				filters: this._active_filters(),
			})
			.then((history) => {
				this.state.history = history;
				const events = this._visible_events();
				if (events.length) {
					this.state.cursor_index = 0;
					this.state.selected_event_id = events[0].event_id;
				} else {
					this.state.cursor_index = -1;
					this.state.selected_event_id = null;
				}
				this._render_timeline_and_inspector();
				this._render_graph_or_table();
				if (this.state.selected_event_id) {
					this._load_event_detail(events[0]);
				}
			});
	}

	_active_filters() {
		const f = { ...this.state.filters };
		if (this.state.selected_node_id) {
			f.node_id = this.state.selected_node_id;
		}
		return f;
	}

	_render_journey_view() {
		const j = this.state.journey;
		const h = this.state.history;
		if (!j || !h) return;

		const startNode = (j.nodes || []).find((n) => n.is_start) || {};
		const compSummary = h.completeness_summary || {};
		const limits = j.limits || {};

		const banners = [];
		if ((j.nodes || []).length <= 1 && (j.edges || []).length === 0) {
			banners.push(`
				<div class="itr-banner itr-banner-info">
					<strong>${__("No linked documents discovered:")}</strong>
					<span>${__("No configured upstream or downstream P2P/O2C relationships were found for this document under the current traversal scope.")}</span>
				</div>
			`);
		}
		if (limits.is_partial) {
			banners.push(`
				<div class="itr-banner itr-banner-warning">
					<strong>${__("Partial Journey:")}</strong>
					<span>${__("Graph discovery stopped or omitted nodes due to: {0}.", [this._esc((limits.truncation_reasons || []).join(", "))])}</span>
				</div>
			`);
		}
		if (compSummary.has_incomplete_history) {
			banners.push(`
				<div class="itr-banner itr-banner-warning">
					<strong>${__("History Unavailable / Incomplete:")}</strong>
					<span>${__("{0} of {1} document(s) lack complete Version change tracking. Lifecycle metadata is shown honestly without fabricating missing snapshots.", [compSummary.incomplete_nodes, compSummary.total_nodes])}</span>
				</div>
			`);
		}

		const facets = h.facets || {};
		const dtOptions = [`<option value="">${__("All DocTypes")}</option>`]
			.concat((facets.doctypes || []).map((d) => `<option value="${this._esc(d)}">${this._esc(d)}</option>`))
			.join("");
		const actorOptions = [`<option value="">${__("All Users")}</option>`]
			.concat((facets.actors || []).map((a) => `<option value="${this._esc(a)}">${this._esc(a)}</option>`))
			.join("");
		const typeOptions = [`<option value="">${__("All Event Types")}</option>`]
			.concat((facets.event_types || []).map((t) => `<option value="${this._esc(t)}">${this._esc(t)}</option>`))
			.join("");

		this.$main.find("#itr-content-area").html(`
			<div class="itr-card">
				<div class="itr-header-grid">
					<div>
						<div class="itr-header-title">
							<h4>
								<a href="${this._doc_href(startNode.doctype, startNode.name)}" class="itr-doc-link itr-header-doc-link" data-doctype="${this._esc(startNode.doctype)}" data-name="${this._esc(startNode.name)}">
									${this._esc(startNode.doctype)} &mdash; ${this._esc(startNode.name)} &#8599;
								</a>
							</h4>
							<span class="itr-badge itr-badge-flow">${this._esc(j.workflow_family || "Journey")}</span>
							${this._status_badge(startNode)}
						</div>
						<div class="itr-header-meta">
							<span><strong>${__("Company")}:</strong> ${this._esc(startNode.company || __("Not specified"))}</span>
							<span><strong>${__("Date")}:</strong> ${this._esc(startNode.transaction_date || __("Not available"))}</span>
							<span><strong>${__("Party")}:</strong> ${this._esc(startNode.party || __("N/A"))}</span>
							<span><strong>${__("Nodes")}:</strong> ${limits.node_count || 0}</span>
							<span><strong>${__("Edges")}:</strong> ${limits.edge_count || 0}</span>
							<span><strong>${__("Events")}:</strong> ${(h.events || []).length}</span>
						</div>
					</div>
					<div style="display:flex; gap:8px;">
						<a class="btn btn-default btn-sm itr-header-doc-link" href="${this._doc_href(startNode.doctype, startNode.name)}" data-doctype="${this._esc(startNode.doctype)}" data-name="${this._esc(startNode.name)}">
							${__("Open Starting Document")}
						</a>
					</div>
				</div>
			</div>

			${banners.join("")}

			<div class="itr-card">
				<div class="itr-section-head">
					<div style="display:flex; align-items:center; gap:8px;">
						<h5>${__("Transaction Journey Map")}</h5>
						<span id="itr-node-filter-pill"></span>
					</div>
					<div class="btn-group btn-group-xs" role="group">
						<button class="btn btn-default ${this.state.view_mode === "graph" ? "active btn-primary" : ""}" id="itr-mode-graph">${__("Graph View")}</button>
						<button class="btn btn-default ${this.state.view_mode === "table" ? "active btn-primary" : ""}" id="itr-mode-table">${__("Table View")}</button>
					</div>
				</div>
				<div id="itr-map-container"></div>
			</div>

			<div class="itr-card">
				<div class="itr-filters-bar">
					<div class="itr-filter-item">
						<label>${__("DocType")}</label>
						<select class="form-control input-sm" id="itr-flt-doctype">${dtOptions}</select>
					</div>
					<div class="itr-filter-item">
						<label>${__("User / Actor")}</label>
						<select class="form-control input-sm" id="itr-flt-actor">${actorOptions}</select>
					</div>
					<div class="itr-filter-item">
						<label>${__("Event Type")}</label>
						<select class="form-control input-sm" id="itr-flt-type">${typeOptions}</select>
					</div>
					<div class="itr-filter-item">
						<label>${__("From Date")}</label>
						<input type="date" class="form-control input-sm" id="itr-flt-from" value="${this._esc(this.state.filters.from_date)}">
					</div>
					<div class="itr-filter-item">
						<label>${__("To Date")}</label>
						<input type="date" class="form-control input-sm" id="itr-flt-to" value="${this._esc(this.state.filters.to_date)}">
					</div>
					<div class="itr-filter-item">
						<label>${__("Search")}</label>
						<input type="text" class="form-control input-sm" id="itr-flt-search" placeholder="${__("Summary, doc, actor...")}" value="${this._esc(this.state.filters.search)}">
					</div>
					<div>
						<button class="btn btn-default btn-sm" id="itr-flt-reset">${__("Reset")}</button>
					</div>
				</div>
			</div>

			<div class="itr-split-panel" id="itr-split-container"></div>
		`);

		// Restore filter selections
		this.$main.find("#itr-flt-doctype").val(this.state.filters.doctype);
		this.$main.find("#itr-flt-actor").val(this.state.filters.actor);
		this.$main.find("#itr-flt-type").val(this.state.filters.event_type);

		this._bind_view_events();
		this._render_graph_or_table();
		this._render_timeline_and_inspector();
	}

	_bind_view_events() {
		this.$main.find(".itr-header-doc-link").on("click", (e) => {
			if (e.ctrlKey || e.metaKey || e.shiftKey) return;
			e.preventDefault();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});
		this.$main.find("#itr-mode-graph").on("click", () => {
			this.state.view_mode = "graph";
			this.$main.find("#itr-mode-graph").addClass("active btn-primary");
			this.$main.find("#itr-mode-table").removeClass("active btn-primary");
			this._render_graph_or_table();
		});
		this.$main.find("#itr-mode-table").on("click", () => {
			this.state.view_mode = "table";
			this.$main.find("#itr-mode-table").addClass("active btn-primary");
			this.$main.find("#itr-mode-graph").removeClass("active btn-primary");
			this._render_graph_or_table();
		});

		const applyFilterChange = () => {
			this.state.filters.doctype = this.$main.find("#itr-flt-doctype").val() || "";
			this.state.filters.actor = this.$main.find("#itr-flt-actor").val() || "";
			this.state.filters.event_type = this.$main.find("#itr-flt-type").val() || "";
			this.state.filters.from_date = this.$main.find("#itr-flt-from").val() || "";
			this.state.filters.to_date = this.$main.find("#itr-flt-to").val() || "";
			this.state.filters.search = this.$main.find("#itr-flt-search").val() || "";
			this._reload_events_only();
		};

		this.$main.find("#itr-flt-doctype, #itr-flt-actor, #itr-flt-type, #itr-flt-from, #itr-flt-to").on("change", applyFilterChange);
		let searchTimer = null;
		this.$main.find("#itr-flt-search").on("input", () => {
			clearTimeout(searchTimer);
			searchTimer = setTimeout(applyFilterChange, 250);
		});

		this.$main.find("#itr-flt-reset").on("click", () => {
			this.state.selected_node_id = null;
			this.state.filters = { doctype: "", actor: "", event_type: "", from_date: "", to_date: "", search: "" };
			this.$main.find("#itr-flt-doctype, #itr-flt-actor, #itr-flt-type, #itr-flt-from, #itr-flt-to, #itr-flt-search").val("");
			this._reload_events_only();
		});
	}

	_get_status_theme(node) {
		if (node.is_restricted) {
			return {
				label: __("Restricted"),
				cls: "itr-badge-neutral",
				bg: "#f1f5f9",
				border: "#cbd5e1",
				text: "#475569",
			};
		}

		const status = String(node.status || "").trim();
		const sLower = status.toLowerCase();

		if (
			node.docstatus === 2 ||
			sLower === "cancelled" ||
			sLower === "overdue" ||
			sLower === "rejected" ||
			sLower === "stopped" ||
			sLower === "lost" ||
			sLower === "expired"
		) {
			return {
				label: status || __("Cancelled"),
				cls: "itr-badge-danger",
				bg: "#fee2e2",
				border: "#fca5a5",
				text: "#b91c1c",
			};
		}

		if (
			node.is_return ||
			sLower.includes("return") ||
			sLower.includes("credit note") ||
			sLower.includes("debit note")
		) {
			return {
				label: status || __("Return"),
				cls: "itr-badge-return",
				bg: "#f3e8ff",
				border: "#d8b4fe",
				text: "#7e22ce",
			};
		}

		if (node.docstatus === 0 || sLower === "draft") {
			return {
				label: status || __("Draft"),
				cls: "itr-badge-draft",
				bg: "#fef3c7",
				border: "#fcd34d",
				text: "#92400e",
			};
		}

		if (sLower === "closed") {
			return {
				label: status || __("Closed"),
				cls: "itr-badge-neutral",
				bg: "#f1f5f9",
				border: "#cbd5e1",
				text: "#475569",
			};
		}

		if (sLower.includes("partial") || sLower.includes("partly")) {
			return {
				label: status,
				cls: "itr-badge-info",
				bg: "#dbeafe",
				border: "#93c5fd",
				text: "#1d4ed8",
			};
		}

		if (
			sLower.startsWith("to ") ||
			sLower === "unpaid" ||
			sLower === "pending" ||
			sLower === "open"
		) {
			return {
				label: status,
				cls: "itr-badge-warning",
				bg: "#ffedd5",
				border: "#fdba74",
				text: "#c2410c",
			};
		}

		if (
			node.docstatus === 1 ||
			sLower === "completed" ||
			sLower === "paid" ||
			sLower === "ordered" ||
			sLower === "received" ||
			sLower === "delivered" ||
			sLower === "submitted" ||
			sLower === "reconciled"
		) {
			return {
				label: status || __("Submitted"),
				cls: "itr-badge-success",
				bg: "#dcfce7",
				border: "#86efac",
				text: "#15803d",
			};
		}

		return {
			label: status || __("Draft"),
			cls: "itr-badge-neutral",
			bg: "#f1f5f9",
			border: "#cbd5e1",
			text: "#475569",
		};
	}

	_status_badge(node) {
		const theme = this._get_status_theme(node);
		return `<span class="itr-badge itr-badge-status ${theme.cls}">${this._esc(theme.label)}</span>`;
	}

	_render_graph_or_table() {
		const j = this.state.journey;
		if (!j) return;

		const $pill = this.$main.find("#itr-node-filter-pill");
		if (this.state.selected_node_id) {
			$pill.html(`
				<span class="itr-badge itr-badge-flow">
					${__("Filtered to")}: ${this._esc(this.state.selected_node_id)}
					<a href="#" id="itr-clear-node-filter" style="margin-left:4px; text-decoration:none;">&times;</a>
				</span>
			`);
			$pill.find("#itr-clear-node-filter").on("click", (e) => {
				e.preventDefault();
				this.state.selected_node_id = null;
				this._reload_events_only();
			});
		} else {
			$pill.empty();
		}

		const $container = this.$main.find("#itr-map-container");
		if (this.state.view_mode === "table") {
			this._render_nodes_table($container, j);
			return;
		}
		this._render_svg_graph($container, j);
	}

	_render_nodes_table($container, journey) {
		const edges = journey.edges || [];
		const rowsHtml = (journey.nodes || [])
			.map((n) => {
				const incoming = edges
					.filter((e) => e.to_node === n.node_id)
					.map((e) => `${this._esc(e.label)} &larr; ${this._esc(e.from_node)}`)
					.join("<br>");
				const outgoing = edges
					.filter((e) => e.from_node === n.node_id)
					.map((e) => `${this._esc(e.label)} &rarr; ${this._esc(e.to_node)}`)
					.join("<br>");
				const comp = n.completeness || {};
				const compBadge = n.is_restricted
					? `<span class="itr-badge itr-badge-neutral">${__("Restricted")}</span>`
					: comp.status === "complete_tracking"
					? `<span class="itr-badge itr-badge-submitted">${__("Version Tracked")}</span>`
					: `<span class="itr-badge itr-badge-warning" title="${this._esc(comp.message || "")}">${__("History Incomplete")}</span>`;
				const isFiltered = this.state.selected_node_id === n.node_id;
				const actionsHtml = n.is_restricted
					? ""
					: `
						<div style="display:flex; gap:4px; flex-wrap:wrap;">
							<a class="btn btn-xs btn-default itr-open-doc-link" href="${this._doc_href(n.doctype, n.name)}" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}">${__("Open")}</a>
							<button class="btn btn-xs ${isFiltered ? "btn-primary" : "btn-default"} itr-table-node-filter" data-nid="${this._esc(n.node_id)}">${isFiltered ? __("Filtered") : __("Filter")}</button>
						</div>
					`;
				return `
					<tr class="${isFiltered ? "info" : ""}">
						<td>
							${
								n.is_restricted
									? this._esc(n.display_title)
									: `<a href="${this._doc_href(n.doctype, n.name)}" class="itr-doc-link itr-open-doc-link" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}"><strong>${this._esc(n.doctype)}</strong>: ${this._esc(n.name)}</a>`
							}
							${n.is_start ? `<span class="itr-badge itr-badge-flow">${__("Start")}</span>` : ""}
						</td>
						<td>${this._status_badge(n)}</td>
						<td>${this._esc(n.transaction_date || "-")}</td>
						<td>${this._esc(n.party || "-")}</td>
						<td>${incoming || "-"}</td>
						<td>${outgoing || "-"}</td>
						<td>${compBadge}</td>
						<td>${actionsHtml}</td>
					</tr>
				`;
			})
			.join("");

		$container.html(`
			<div class="itr-table-wrap">
				<table class="itr-table">
					<thead>
						<tr>
							<th>${__("Document")}</th>
							<th>${__("Status")}</th>
							<th>${__("Date")}</th>
							<th>${__("Party")}</th>
							<th>${__("Upstream Links")}</th>
							<th>${__("Downstream Links")}</th>
							<th>${__("History")}</th>
							<th>${__("Action")}</th>
						</tr>
					</thead>
					<tbody>${rowsHtml}</tbody>
				</table>
			</div>
		`);

		$container.find(".itr-open-doc-link").on("click", (e) => {
			if (e.ctrlKey || e.metaKey || e.shiftKey) return;
			e.preventDefault();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});

		$container.find(".itr-table-node-filter").on("click", (e) => {
			e.preventDefault();
			const nid = $(e.currentTarget).attr("data-nid");
			this._toggle_node_selection(nid);
		});
	}

	_render_svg_graph($container, journey) {
		const nodes = journey.nodes || [];
		const edges = journey.edges || [];
		if (!nodes.length) {
			$container.html(`<div class="itr-empty">${__("No nodes to display.")}</div>`);
			return;
		}

		const nodeById = {};
		const stageMap = new Map();
		nodes.forEach((n) => {
			nodeById[n.node_id] = n;
			const stage = n.stage_order != null ? n.stage_order : 99;
			if (!stageMap.has(stage)) stageMap.set(stage, []);
			stageMap.get(stage).push(n);
		});
		const sortedStages = Array.from(stageMap.keys()).sort((a, b) => a - b);
		const colIndexByNode = {};
		sortedStages.forEach((stage, colIdx) => {
			stageMap.get(stage).forEach((n) => {
				colIndexByNode[n.node_id] = colIdx;
			});
		});

		// Build incoming/outgoing adjacency so child nodes align horizontally with their parent branch
		const incomingByNode = {};
		const outgoingByNode = {};
		edges.forEach((e) => {
			if (!incomingByNode[e.to_node]) incomingByNode[e.to_node] = [];
			incomingByNode[e.to_node].push(e);
			if (!outgoingByNode[e.from_node]) outgoingByNode[e.from_node] = [];
			outgoingByNode[e.from_node].push(e);
		});

		// Pick nearest upstream parent (highest colIdx < nodeColIdx) for each node -> shown directly on card!
		const primaryParentsByNode = {};
		nodes.forEach((n) => {
			const myCol = colIndexByNode[n.node_id];
			const inc = (incomingByNode[n.node_id] || []).filter(
				(e) => e.from_node !== n.node_id && colIndexByNode[e.from_node] != null && colIndexByNode[e.from_node] < myCol
			);
			inc.sort((a, b) => {
				const colDiff = colIndexByNode[b.from_node] - colIndexByNode[a.from_node];
				if (colDiff !== 0) return colDiff;
				return String(a.from_node).localeCompare(String(b.from_node));
			});
			primaryParentsByNode[n.node_id] = inc.map((e) => nodeById[e.from_node]).filter(Boolean);
		});

		const nodeW = 240;
		const nodeH = 104;
		const colGap = 86;
		const rowGap = 24;
		const padX = 24;
		const padY = 24;

		const positions = {};
		let maxBottom = 0;
		sortedStages.forEach((stage, colIdx) => {
			const colNodes = stageMap.get(stage).slice();
			colNodes.sort((a, b) => {
				const pa = (primaryParentsByNode[a.node_id] || [])[0];
				const pb = (primaryParentsByNode[b.node_id] || [])[0];
				const ya = pa && positions[pa.node_id] ? positions[pa.node_id].y : a.is_start ? -1 : 999999;
				const yb = pb && positions[pb.node_id] ? positions[pb.node_id].y : b.is_start ? -1 : 999999;
				if (ya !== yb) return ya - yb;
				return String(a.name).localeCompare(String(b.name));
			});

			let nextY = padY;
			colNodes.forEach((n) => {
				const parents = primaryParentsByNode[n.node_id] || [];
				let desiredY = nextY;
				if (parents.length) {
					const parentYs = parents
						.map((p) => positions[p.node_id] && positions[p.node_id].y)
						.filter((v) => v != null);
					if (parentYs.length) {
						const avgY = parentYs.reduce((sum, v) => sum + v, 0) / parentYs.length;
						desiredY = Math.max(nextY, Math.round(avgY));
					}
				}
				positions[n.node_id] = {
					x: padX + colIdx * (nodeW + colGap),
					y: desiredY,
					w: nodeW,
					h: nodeH,
				};
				nextY = desiredY + nodeH + rowGap;
				if (desiredY + nodeH > maxBottom) maxBottom = desiredY + nodeH;
			});
		});

		const svgW = Math.max(640, padX * 2 + sortedStages.length * nodeW + Math.max(0, sortedStages.length - 1) * colGap);
		const svgH = Math.max(220, maxBottom + padY);

		// Suppress redundant transitive "flow" shortcuts (e.g. PO -> PI when PO -> PR -> PI already connects them)
		const flowAdj = {};
		edges.forEach((e) => {
			if (e.edge_kind !== "flow" || e.from_node === e.to_node) return;
			if (!flowAdj[e.from_node]) flowAdj[e.from_node] = [];
			flowAdj[e.from_node].push(e.to_node);
		});
		const hasIndirectPath = (start, target) => {
			const queue = (flowAdj[start] || []).filter((nxt) => nxt !== target);
			const seen = new Set([start, ...queue]);
			while (queue.length) {
				const cur = queue.shift();
				if (cur === target) return true;
				for (const nxt of flowAdj[cur] || []) {
					if (!seen.has(nxt)) {
						seen.add(nxt);
						queue.push(nxt);
					}
				}
			}
			return false;
		};
		const visibleEdges = edges.filter((e) => {
			if (e.edge_kind !== "flow") return true;
			const c1 = colIndexByNode[e.from_node];
			const c2 = colIndexByNode[e.to_node];
			if (c1 != null && c2 != null && c2 - c1 > 1 && hasIndirectPath(e.from_node, e.to_node)) {
				return false;
			}
			return true;
		});

		const activeEvent = this._current_event();
		const highlightedNodeId = activeEvent ? activeEvent.node_id : null;

		const edgesSvg = visibleEdges
			.map((e, idx) => {
				const p1 = positions[e.from_node];
				const p2 = positions[e.to_node];
				if (!p1 || !p2) return "";

				const c1 = colIndexByNode[e.from_node];
				const c2 = colIndexByNode[e.to_node];
				const isSkipCol = c1 != null && c2 != null && c2 - c1 > 1;
				let x1 = p1.x + p1.w;
				let y1 = p1.y + p1.h / 2;
				let x2 = p2.x;
				let y2 = p2.y + p2.h / 2;

				let pathD;
				let labelX;
				let labelY;
				if (e.from_node === e.to_node || Math.abs(p1.x - p2.x) < 10) {
					// Same-column link (e.g. Return / Amendment)
					x1 = p1.x + p1.w / 2;
					y1 = p1.y;
					x2 = p2.x + p2.w / 2;
					y2 = p2.y;
					const arcY = Math.min(y1, y2) - 22 - (idx % 3) * 10;
					pathD = `M ${x1} ${y1} Q ${(x1 + x2) / 2} ${arcY} ${x2} ${y2}`;
					labelX = (x1 + x2) / 2;
					labelY = arcY + 4;
				} else if (isSkipCol) {
					// Route skip-column links gently below intermediate cards so they never slice behind cards
					y1 = p1.y + p1.h - 14;
					y2 = p2.y + p2.h - 14;
					const sagY = Math.max(y1, y2) + 34;
					pathD = `M ${x1} ${y1} C ${x1 + 50} ${sagY}, ${x2 - 50} ${sagY}, ${x2} ${y2}`;
					labelX = (x1 + x2) / 2;
					labelY = sagY - 6;
				} else {
					const dx = Math.max(36, Math.abs(x2 - x1) * 0.45);
					if (x2 < x1) {
						x1 = p1.x;
						x2 = p2.x + p2.w;
						pathD = `M ${x1} ${y1} C ${x1 - dx} ${y1}, ${x2 + dx} ${y2}, ${x2} ${y2}`;
					} else {
						pathD = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
					}
					labelX = (x1 + x2) / 2;
					labelY = (y1 + y2) / 2 - 7;
				}

				const isSpecial = e.edge_kind === "amendment" || e.edge_kind === "return";
				const stroke = e.edge_kind === "amendment" ? "#dc2626" : e.edge_kind === "return" ? "#7c3aed" : isSkipCol ? "#94a3b8" : "#64748b";
				const dash = isSpecial || isSkipCol ? 'stroke-dasharray="4,3"' : "";
				const marker = e.edge_kind === "amendment" || e.edge_kind === "return" ? "url(#itr-arrow)" : "url(#itr-arrow-muted)";
				return `
					<g class="itr-edge-group" data-from="${this._esc(e.from_node)}" data-to="${this._esc(e.to_node)}">
						<title>${this._esc(e.from_node.split("::")[1] || e.from_node)} → ${this._esc(e.to_node.split("::")[1] || e.to_node)} (${this._esc(e.label)})</title>
						<path d="${pathD}" fill="none" stroke="${stroke}" stroke-width="${isSkipCol ? "1.4" : "1.8"}" ${dash} marker-end="${marker}" />
						${
							!isSkipCol
								? `<text x="${labelX}" y="${labelY}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#64748b" paint-order="stroke" stroke="#f8fafc" stroke-width="4" stroke-linejoin="round">${this._esc(this._truncate(e.label, 18))}</text>`
								: ""
						}
					</g>
				`;
			})
			.join("");

		const nodesSvg = nodes
			.map((n) => {
				const pos = positions[n.node_id];
				if (!pos) return "";

				let stroke = "#0284c7";
				let fill = "#ffffff";
				let dash = "";
				if (n.is_restricted) {
					stroke = "#94a3b8";
					fill = "#f8fafc";
					dash = 'stroke-dasharray="4,3"';
				} else if (n.docstatus === 0) {
					stroke = "#d97706";
					dash = 'stroke-dasharray="5,3"';
				} else if (n.docstatus === 2) {
					stroke = "#dc2626";
					fill = "#fef2f2";
				} else if (n.is_return) {
					stroke = "#7c3aed";
					fill = "#faf5ff";
				}

				const isSelected = this.state.selected_node_id === n.node_id;
				const isEventTarget = highlightedNodeId === n.node_id;
				const strokeWidth = isSelected || isEventTarget ? 3 : n.is_start ? 2.4 : 1.5;
				if (isSelected) stroke = "#1d4ed8";

				const comp = n.completeness || {};
				const incomplete = !n.is_restricted && comp.status && comp.status !== "complete_tracking";
				const statusTheme = this._get_status_theme(n);
				const statusText = this._truncate(statusTheme.label, 25);
				const pillW = Math.min(pos.w - 20, Math.max(54, Math.round(statusText.length * 6.3) + 18));
				const pillX = pos.x + 10;
				const pillY = pos.y + 44;

				const parents = primaryParentsByNode[n.node_id] || [];
				let parentLineText = "";
				let parentTooltip = "";
				if (parents.length) {
					const firstP = parents[0];
					parentLineText =
						parents.length > 1
							? `${__("From")}: ${firstP.name} (+${parents.length - 1})`
							: `${__("From")}: ${firstP.name}`;
					parentTooltip = ` | ${__("Linked from")}: ${parents.map((p) => `${p.doctype}: ${p.name}`).join(", ")}`;
				}
				const footerParts = [n.transaction_date, n.party || n.company].filter(Boolean).join(" • ");

				return `
					<g class="itr-node-group" data-nid="${this._esc(n.node_id)}" data-restricted="${n.is_restricted ? "1" : "0"}">
						<title>${this._esc(n.doctype)}: ${this._esc(n.name)} (${this._esc(statusTheme.label)})${this._esc(parentTooltip)}${incomplete ? " — " + this._esc(comp.message) : ""}</title>
						<rect class="itr-node-card" x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="9" fill="${fill}" stroke="${stroke}" stroke-width="${strokeWidth}" ${dash} />
						<text x="${pos.x + 10}" y="${pos.y + 18}" font-size="10.5" font-weight="700" fill="#475569">${this._esc(this._truncate(n.doctype, 24))}</text>
						${
							n.is_restricted
								? `<text x="${pos.x + 10}" y="${pos.y + 37}" font-size="12" font-weight="700" fill="#0f172a">${this._esc(this._truncate(n.name, 22))}</text>`
								: `<g class="itr-svg-open-doc" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}">
									<title>${__("Open {0} {1}", [n.doctype, n.name])}</title>
									<rect x="${pos.x + 6}" y="${pos.y + 23}" width="${pos.w - 58}" height="19" rx="4" fill="transparent" />
									<text x="${pos.x + 10}" y="${pos.y + 37}" font-size="12" font-weight="700" fill="#1d4ed8">${this._esc(this._truncate(n.name, 23))} ↗</text>
								</g>`
						}
						<rect x="${pillX}" y="${pillY}" width="${pillW}" height="19" rx="9.5" fill="${statusTheme.bg}" stroke="${statusTheme.border}" stroke-width="1" />
						<text x="${pillX + 9}" y="${pillY + 13}" font-size="10.5" font-weight="700" fill="${statusTheme.text}">${this._esc(statusText)}</text>
						${
							parentLineText
								? `<text x="${pos.x + 10}" y="${pos.y + 78}" font-size="10" font-weight="600" fill="#334155">${this._esc(this._truncate(parentLineText, 30))}</text>
								   <text x="${pos.x + 10}" y="${pos.y + 93}" font-size="9.5" fill="#64748b">${this._esc(this._truncate(footerParts, 29))}</text>`
								: `<text x="${pos.x + 10}" y="${pos.y + 82}" font-size="10" fill="#64748b">${this._esc(this._truncate(footerParts, 29))}</text>`
						}
						${n.is_start ? `<rect x="${pos.x + pos.w - 46}" y="${pos.y + 6}" width="38" height="15" rx="7" fill="#1d4ed8"/><text x="${pos.x + pos.w - 27}" y="${pos.y + 16.5}" text-anchor="middle" font-size="9" font-weight="700" fill="#ffffff">START</text>` : ""}
						${incomplete ? `<circle cx="${pos.x + pos.w - 14}" cy="${pos.y + pos.h - 14}" r="8" fill="#f59e0b"><title>${this._esc(comp.message || __("History Incomplete"))}</title></circle><text x="${pos.x + pos.w - 14}" y="${pos.y + pos.h - 10.5}" text-anchor="middle" font-size="10" font-weight="700" fill="#ffffff">!</text>` : ""}
					</g>
				`;
			})
			.join("");

		$container.html(`
			<div class="itr-graph-wrap">
				<svg class="itr-graph-svg" width="${svgW}" height="${svgH}" viewBox="0 0 ${svgW} ${svgH}">
					<defs>
						<marker id="itr-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
							<path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b"></path>
						</marker>
						<marker id="itr-arrow-muted" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
							<path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8"></path>
						</marker>
					</defs>
					${edgesSvg}
					${nodesSvg}
				</svg>
			</div>
			<div class="text-muted" style="font-size:11.5px; margin-top:6px;">
				${__("Hover a document to trace its branch, click a name (↗) to open it, or click a card to filter the timeline.")}
			</div>
		`);

		// Highlight the hovered node's full upstream + downstream branch so relationships read at a glance
		const getBranchNodeIds = (seedNid) => {
			const connected = new Set([seedNid]);
			const upQ = [seedNid];
			while (upQ.length) {
				const cur = upQ.shift();
				for (const e of incomingByNode[cur] || []) {
					if (!connected.has(e.from_node)) {
						connected.add(e.from_node);
						upQ.push(e.from_node);
					}
				}
			}
			const dnQ = [seedNid];
			while (dnQ.length) {
				const cur = dnQ.shift();
				for (const e of outgoingByNode[cur] || []) {
					if (!connected.has(e.to_node)) {
						connected.add(e.to_node);
						dnQ.push(e.to_node);
					}
				}
			}
			return connected;
		};

		$container.find(".itr-node-group").on("mouseenter", (e) => {
			const nid = $(e.currentTarget).attr("data-nid");
			if (!nid || nodes.length <= 1) return;
			const branch = getBranchNodeIds(nid);
			$container.find(".itr-node-group").each((_, el) => {
				const $el = $(el);
				$el.toggleClass("is-dimmed", !branch.has($el.attr("data-nid")));
			});
			$container.find(".itr-edge-group").each((_, el) => {
				const $el = $(el);
				const onBranch = branch.has($el.attr("data-from")) && branch.has($el.attr("data-to"));
				$el.toggleClass("is-dimmed", !onBranch).toggleClass("is-highlighted", onBranch);
			});
		});

		$container.find(".itr-graph-svg").on("mouseleave", () => {
			$container.find(".itr-node-group").removeClass("is-dimmed");
			$container.find(".itr-edge-group").removeClass("is-dimmed is-highlighted");
		});

		$container.find(".itr-svg-open-doc").on("click", (e) => {
			e.stopPropagation();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});

		$container.find(".itr-node-group").on("click", (e) => {
			const $g = $(e.currentTarget);
			if ($g.attr("data-restricted") === "1") return;
			const nid = $g.attr("data-nid");
			this._toggle_node_selection(nid);
		});
	}

	_toggle_node_selection(node_id) {
		this.state.selected_node_id = this.state.selected_node_id === node_id ? null : node_id;
		this._reload_events_only();
	}

	_current_event() {
		const events = this._visible_events();
		if (this.state.cursor_index >= 0 && this.state.cursor_index < events.length) {
			return events[this.state.cursor_index];
		}
		return null;
	}

	_event_type_label(eventType) {
		const map = {
			Submitted: __("Document Submitted"),
			Updated: __("Document Updated"),
			Cancelled: __("Document Cancelled"),
			Created: __("Document Created"),
			Amended: __("Document Amended"),
		};
		return map[eventType] || eventType || __("Event");
	}

	_event_has_changes(ev) {
		if (!ev) return false;
		const ch = ev.child_changes || {};
		return (
			(ev.changes && ev.changes.length > 0) ||
			(ch.added && ch.added.length > 0) ||
			(ch.removed && ch.removed.length > 0) ||
			(ch.row_changed && ch.row_changed.length > 0)
		);
	}

	_visible_events() {
		const all = (this.state.history && this.state.history.events) || [];
		if (!this.state.changes_only) return all;
		return all.filter((ev) => this._event_has_changes(ev));
	}

	_render_timeline_and_inspector() {
		const events = this._visible_events();
		const allCount = ((this.state.history && this.state.history.events) || []).length;
		const $split = this.$main.find("#itr-split-container");

		if (events.length && (this.state.cursor_index < 0 || this.state.cursor_index >= events.length)) {
			this.state.cursor_index = 0;
			this.state.selected_event_id = events[0].event_id;
		} else if (!events.length) {
			this.state.cursor_index = -1;
			this.state.selected_event_id = null;
		}

		const sliderMax = Math.max(0, events.length - 1);
		const cursorVal = Math.max(0, this.state.cursor_index);

		const listHtml = events.length
			? events
					.map((ev, idx) => {
						const isActive = idx === this.state.cursor_index;
						const tsLabel = this._format_event_ts_label(ev);
						const actorLabel = ev.actor || __("Not available");
						const confReason =
							ev.confidence_reason ||
							(ev.confidence === "inferred"
								? __("Derived from current document status because no Version record exists for this transition.")
								: __("Explicitly recorded in audit history."));

						const confBadge =
							ev.confidence === "complete"
								? `<span class="itr-badge itr-badge-submitted" title="${this._esc(confReason)}">${__("Recorded")}</span>`
								: ev.confidence === "inferred"
								? `<span class="itr-badge itr-badge-warning" title="${this._esc(confReason)}">${__("Inferred")} &#9432;</span>`
								: `<span class="itr-badge itr-badge-neutral" title="${this._esc(confReason)}">${__("Partial")} &#9432;</span>`;

						const ch = ev.child_changes || {};
						const scalarCount = (ev.changes || []).filter((c) => !c.is_coercion_noise).length || (ev.changes || []).length;
						const childCount =
							(ch.added ? ch.added.length : 0) +
							(ch.removed ? ch.removed.length : 0) +
							(ch.row_changed ? ch.row_changed.length : 0);
						const changeParts = [];
						if (scalarCount) changeParts.push(__("{0} field(s)", [scalarCount]));
						if (childCount) changeParts.push(__("{0} row(s)", [childCount]));
						const changeBadge = changeParts.length
							? `<span class="itr-badge itr-badge-submitted">${this._esc(changeParts.join(" · "))}</span>`
							: "";

						const meta = ev.metadata || {};
						const trigBy = meta.triggered_by;
						const affectedCount = meta.affected_linked_count || 0;
						const linkedBadge = affectedCount
							? `<span class="itr-badge itr-badge-info" title="${__("Changes propagated to {0} linked document(s)", [affectedCount])}">${__("{0} linked update(s)", [affectedCount])}</span>`
							: "";
						const triggeredByHtml = trigBy
							? trigBy.restricted
								? `<div class="text-muted" style="font-size:11.5px; margin-bottom:4px;"><strong>${__("Triggered By")}:</strong> ${__("Restricted Linked Document")}</div>`
								: `<div style="font-size:11.5px; margin-bottom:4px;"><strong>${__("Triggered By")}:</strong> <a href="${this._doc_href(trigBy.doctype, trigBy.name)}" class="itr-doc-link itr-event-doc-link" data-doctype="${this._esc(trigBy.doctype)}" data-name="${this._esc(trigBy.name)}">${this._esc(trigBy.doctype)}: ${this._esc(trigBy.name)} &#8599;</a></div>`
							: "";

						const inferredNoteHtml =
							ev.confidence === "inferred"
								? `<div class="itr-inferred-note"><strong>${__("Why Inferred:")}</strong> ${this._esc(confReason)}</div>`
								: "";

						return `
							<div class="itr-event-item ${isActive ? "is-active" : ""}" data-idx="${idx}" tabindex="0">
								<div class="itr-event-top">
									<div>
										<span class="itr-badge itr-badge-flow">${idx + 1}. ${this._esc(this._event_type_label(ev.event_type))}</span>
										<a href="${this._doc_href(ev.source_doctype, ev.source_name)}" class="itr-doc-link itr-event-doc-link" data-doctype="${this._esc(ev.source_doctype)}" data-name="${this._esc(ev.source_name)}" style="margin-left:4px;" title="${__("Open {0} {1}", [ev.source_doctype, ev.source_name])}">
											${this._esc(ev.source_doctype)}: ${this._esc(ev.source_name)} &#8599;
										</a>
									</div>
									<div style="display:flex; gap:4px; align-items:center; flex-wrap:wrap;">
										${linkedBadge}
										${changeBadge}
										${confBadge}
									</div>
								</div>
								<div style="font-size:13px; margin-bottom:4px;">${this._esc(ev.summary)}</div>
								${triggeredByHtml}
								<div class="itr-event-meta">
									<span><strong>${__("Time")}:</strong> ${this._esc(tsLabel)}</span>
									<span><strong>${__("Actor")}:</strong> ${this._esc(actorLabel)}</span>
									<span><strong>${__("Source")}:</strong> ${this._esc((ev.source_record && ev.source_record.doctype) || "-")}</span>
								</div>
								${inferredNoteHtml}
							</div>
						`;
					})
					.join("")
			: `<div class="itr-empty">${__("No events match the current filters.")}</div>`;

		$split.html(`
			<div class="itr-card">
				<div class="itr-section-head">
					<h5>${__("Chronological Event Timeline")}</h5>
					<div style="display:flex; align-items:center; gap:10px;">
						<label style="margin:0; font-size:12px; font-weight:500; display:flex; align-items:center; gap:4px; cursor:pointer;">
							<input type="checkbox" id="itr-changes-only" ${this.state.changes_only ? "checked" : ""}>
							${__("Changes Only")}
						</label>
						<span class="text-muted" style="font-size:12px;">${events.length} / ${allCount} ${__("event(s)")}</span>
					</div>
				</div>
				<div class="itr-cursor-bar">
					<button class="btn btn-default btn-xs" id="itr-prev-btn" ${events.length <= 1 ? "disabled" : ""}>${__("Prev")}</button>
					<button class="btn btn-default btn-xs" id="itr-play-btn" ${events.length <= 1 ? "disabled" : ""}>${this.state.play_timer ? __("Pause") : __("Play")}</button>
					<button class="btn btn-default btn-xs" id="itr-next-btn" ${events.length <= 1 ? "disabled" : ""}>${__("Next")}</button>
					<input type="range" class="itr-cursor-slider" id="itr-cursor-slider" min="0" max="${sliderMax}" value="${cursorVal}" ${events.length <= 1 ? "disabled" : ""}>
					<span style="font-size:11.5px; font-weight:600;" id="itr-cursor-label">
						${events.length ? __("Event {0} of {1}", [cursorVal + 1, events.length]) : __("0 events")}
					</span>
				</div>
				<div class="itr-confidence-legend">
					<span><span class="itr-badge itr-badge-submitted">${__("Recorded")}</span> ${__("Explicitly stored in Version, Comment, Activity Log, or creation record.")}</span>
					<span><span class="itr-badge itr-badge-warning">${__("Inferred")} &#9432;</span> ${__("Derived from current docstatus when Track Changes is off or Version history is missing (time/actor approximated from modified metadata).")}</span>
				</div>
				<div class="text-muted" style="font-size:11.5px; margin-bottom:8px;">
					${__("Event replay cursor moves through recorded events; click a blue document link (↗) to open it, or use Up/Down arrow keys to navigate.")}
				</div>
				<div class="itr-event-list" id="itr-event-list" tabindex="0">${listHtml}</div>
			</div>
			<div class="itr-card">
				<div class="itr-section-head">
					<h5>${__("Event Inspector")}</h5>
				</div>
				<div id="itr-inspector-content">
					<div class="itr-empty">${__("Select an event to inspect recorded changes and historical context.")}</div>
				</div>
			</div>
		`);

		const selectIndex = (idx) => {
			if (idx < 0 || idx >= events.length) return;
			this.state.cursor_index = idx;
			this.state.selected_event_id = events[idx].event_id;
			$split.find(".itr-event-item").removeClass("is-active");
			const $target = $split.find(`.itr-event-item[data-idx="${idx}"]`).addClass("is-active");
			if ($target.length) {
				$target[0].scrollIntoView({ block: "nearest" });
			}
			$split.find("#itr-cursor-slider").val(idx);
			$split.find("#itr-cursor-label").text(__("Event {0} of {1}", [idx + 1, events.length]));
			this._render_graph_or_table();
			this._load_event_detail(events[idx]);
		};

		$split.find("#itr-changes-only").on("change", (e) => {
			this._stop_playback();
			this.state.changes_only = $(e.currentTarget).is(":checked");
			this.state.cursor_index = 0;
			this._render_timeline_and_inspector();
			const cur = this._current_event();
			if (cur) {
				this._load_event_detail(cur);
			}
		});

		$split.find(".itr-event-doc-link").on("click", (e) => {
			if (e.ctrlKey || e.metaKey || e.shiftKey) return;
			e.preventDefault();
			e.stopPropagation();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});

		$split.find(".itr-event-item").on("click", (e) => {
			this._stop_playback();
			selectIndex(Number($(e.currentTarget).attr("data-idx")));
		});

		$split.find("#itr-prev-btn").on("click", () => {
			this._stop_playback();
			selectIndex(Math.max(0, this.state.cursor_index - 1));
		});
		$split.find("#itr-next-btn").on("click", () => {
			this._stop_playback();
			selectIndex(Math.min(events.length - 1, this.state.cursor_index + 1));
		});
		$split.find("#itr-cursor-slider").on("input", (e) => {
			this._stop_playback();
			selectIndex(Number($(e.currentTarget).val()));
		});
		$split.find("#itr-play-btn").on("click", () => {
			if (this.state.play_timer) {
				this._stop_playback();
				$split.find("#itr-play-btn").text(__("Play"));
				return;
			}
			$split.find("#itr-play-btn").text(__("Pause"));
			this.state.play_timer = setInterval(() => {
				if (this.state.cursor_index >= events.length - 1) {
					this._stop_playback();
					$split.find("#itr-play-btn").text(__("Play"));
					return;
				}
				selectIndex(this.state.cursor_index + 1);
			}, 1400);
		});

		$split.find("#itr-event-list").on("keydown", (e) => {
			if (e.key === "ArrowDown") {
				e.preventDefault();
				this._stop_playback();
				selectIndex(Math.min(events.length - 1, this.state.cursor_index + 1));
			} else if (e.key === "ArrowUp") {
				e.preventDefault();
				this._stop_playback();
				selectIndex(Math.max(0, this.state.cursor_index - 1));
			}
		});
	}

	_select_event_by_id(eventId) {
		if (!eventId) return;
		const events = this._visible_events();
		const idx = events.findIndex((e) => e.event_id === eventId);
		if (idx < 0) return;
		const $split = this.$main.find("#itr-split-container");
		this._stop_playback();
		this.state.cursor_index = idx;
		this.state.selected_event_id = events[idx].event_id;
		$split.find(".itr-event-item").removeClass("is-active");
		const $target = $split.find(`.itr-event-item[data-idx="${idx}"]`).addClass("is-active");
		if ($target.length) {
			$target[0].scrollIntoView({ block: "nearest" });
		}
		$split.find("#itr-cursor-slider").val(idx);
		$split.find("#itr-cursor-label").text(__("Event {0} of {1}", [idx + 1, events.length]));
		this._render_graph_or_table();
		this._load_event_detail(events[idx]);
	}

	_stop_playback() {
		if (this.state.play_timer) {
			clearInterval(this.state.play_timer);
			this.state.play_timer = null;
		}
	}

	_load_event_detail(ev) {
		if (!ev) return;
		// Render basic event changes immediately so inspector never looks blank while fetching state analysis
		this._render_inspector({ event: ev, completeness: {}, state_analysis: null }, true);

		frappe
			.xcall("frappe_timeline_replay.api.timeline.get_event_detail", {
				doctype: ev.source_doctype,
				name: ev.source_name,
				event_id: ev.event_id,
			})
			.then((detail) => {
				if (this.state.selected_event_id === ev.event_id) {
					this._render_inspector(detail, false);
				}
			})
			.catch(() => {
				if (this.state.selected_event_id === ev.event_id) {
					this._render_inspector({ event: ev, completeness: {}, state_analysis: null }, false);
				}
			});
	}

	_render_inspector(detail, isLoadingState = false) {
		const ev = detail.event || {};
		const comp = detail.completeness || {};
		const sa = detail.state_analysis;
		const $inspector = this.$main.find("#itr-inspector-content");

		const tsText = this._format_event_ts_label(ev);
		const actorText = ev.actor || __("Not available");
		const srcRec = ev.source_record || {};
		const srcLink =
			srcRec.doctype && srcRec.doctype !== "Document" && srcRec.name
				? `<a href="${this._doc_href(srcRec.doctype, srcRec.name)}" class="itr-doc-link itr-inspector-doc-link" data-doctype="${this._esc(srcRec.doctype)}" data-name="${this._esc(srcRec.name)}">${this._esc(srcRec.doctype)}: ${this._esc(srcRec.name)} &#8599;</a>`
				: `${this._esc(srcRec.doctype || "-")}: ${this._esc(srcRec.name || "-")}`;

		const selectedFieldStates = {};
		if (sa && sa.selected_field_states) {
			sa.selected_field_states.forEach((s) => {
				selectedFieldStates[s.field] = s;
			});
		}

		const changes = ev.changes || [];
		const changesHtml = changes.length
			? `
				<div>
					<h6 style="font-weight:600; margin-bottom:6px;">${__("Field Value Changes")} (${changes.length})</h6>
					<div class="itr-table-wrap">
						<table class="itr-table">
							<thead>
								<tr>
									<th>${__("Field")}</th>
									<th>${__("Label")}</th>
									<th>${__("Previous Value")}</th>
									<th>${__("Updated Value")}</th>
									<th>${__("Current Value")}</th>
									<th>${__("Changed By")}</th>
									<th>${__("Changed At")}</th>
								</tr>
							</thead>
							<tbody>
								${changes
									.map((c) => {
										const fs = selectedFieldStates[c.field];
										const curHtml = fs ? this._format_val_html(fs.current_value) : `<span class="text-muted">-</span>`;
										const rowCls = c.is_coercion_noise ? "itr-change-row is-noise" : "itr-change-row";
										return `
											<tr class="${rowCls}">
												<td><code>${this._esc(c.field)}</code></td>
												<td><strong>${this._esc(c.label)}</strong></td>
												<td>${this._format_val_html(c.old_value, "old")}</td>
												<td>${this._format_val_html(c.new_value, "new")}</td>
												<td>${curHtml}</td>
												<td>${this._esc(c.changed_by || __("Not available"))}</td>
												<td>${this._esc(this._format_ts(c.changed_at) || __("Not available"))}</td>
											</tr>
										`;
									})
									.join("")}
							</tbody>
						</table>
					</div>
				</div>
			`
			: `<div class="text-muted" style="font-size:12.5px;">${__("No field-level scalar changes recorded for this event.")}</div>`;

		const child = ev.child_changes || {};
		const childBlocks = [];
		if ((child.added || []).length) {
			childBlocks.push(`
				<div style="margin-bottom:8px;">
					<strong>${__("Child Rows Added")} (${child.added.length})</strong>
					<ul style="margin:4px 0 0 18px; font-size:12.5px;">
						${child.added
							.map(
								(r) =>
									`<li><strong>${this._esc(r.table_label)}</strong> (Row #${this._esc(r.row_index || "-")}, ID: <code>${this._esc(r.row_name || "-")}</code>): <span class="itr-val-new">${this._esc(r.row_context || __("Added"))}</span></li>`
							)
							.join("")}
					</ul>
				</div>
			`);
		}
		if ((child.removed || []).length) {
			childBlocks.push(`
				<div style="margin-bottom:8px;">
					<strong>${__("Child Rows Removed")} (${child.removed.length})</strong>
					<ul style="margin:4px 0 0 18px; font-size:12.5px;">
						${child.removed
							.map(
								(r) =>
									`<li><strong>${this._esc(r.table_label)}</strong> (Row #${this._esc(r.row_index || "-")}, ID: <code>${this._esc(r.row_name || "-")}</code>): <span class="itr-val-old">${this._esc(r.row_context || __("Removed"))}</span></li>`
							)
							.join("")}
					</ul>
				</div>
			`);
		}
		if ((child.row_changed || []).length) {
			childBlocks.push(`
				<div>
					<strong>${__("Child Rows Modified")} (${child.row_changed.length})</strong>
					${child.row_changed
						.map(
							(rc) => `
						<div style="margin-top:6px;">
							<div style="font-size:12px; font-weight:600; margin-bottom:4px;">
								${this._esc(rc.table_label)} &mdash; Row #${this._esc(rc.row_index)}
								${rc.row_context ? `<span class="text-muted">(${this._esc(rc.row_context)})</span>` : ""}
								<code>${this._esc(rc.row_name)}</code>
							</div>
							<div class="itr-table-wrap">
								<table class="itr-table">
									<thead><tr><th>${__("Field")}</th><th>${__("Label")}</th><th>${__("Previous Value")}</th><th>${__("Updated Value")}</th></tr></thead>
									<tbody>
										${(rc.changes || [])
											.map(
												(cc) =>
													`<tr class="${cc.is_coercion_noise ? "itr-change-row is-noise" : "itr-change-row"}">
														<td><code>${this._esc(cc.field)}</code></td>
														<td><strong>${this._esc(cc.label)}</strong></td>
														<td>${this._format_val_html(cc.old_value, "old")}</td>
														<td>${this._format_val_html(cc.new_value, "new")}</td>
													</tr>`
											)
											.join("")}
									</tbody>
								</table>
							</div>
						</div>
					`
						)
						.join("")}
				</div>
			`);
		}

		let stateBoxHtml = "";
		if (isLoadingState && !sa) {
			stateBoxHtml = `<div class="itr-banner itr-banner-info">${__("Loading historical state context...")}</div>`;
		} else if (sa && (sa.state_mode === "derived_from_versions" || sa.state_mode === "audit_snapshot")) {
			const derivedFields = sa.derived_summary_fields || [];
			const isAuditSnap = sa.state_mode === "audit_snapshot";
			const stateTitle = isAuditSnap
				? __("Preserved Document State at This Event")
				: __("Document State at This Event (Derived from Version History)");
			const snap = sa.captured_snapshot;
			let snapshotHtml = "";
			if (snap && ((snap.scalars || []).length || (snap.tables || []).length)) {
				const openAttr = ev.event_type === "Submitted" ? "open" : "";
				const scalarsRows = (snap.scalars || [])
					.map(
						(s) => `
							<tr class="${s.changed ? "itr-change-row" : ""}">
								<td><code>${this._esc(s.field)}</code></td>
								<td><strong>${this._esc(s.label)}</strong></td>
								<td>${this._format_val_html(s.value, s.changed ? "new" : null)}</td>
							</tr>
						`
					)
					.join("");
				const tablesHtml = (snap.tables || [])
					.filter((t) => (t.rows || []).length)
					.map(
						(t) => `
							<div style="margin-top:8px;">
								<div style="font-size:12px; font-weight:600; margin-bottom:4px;">${this._esc(t.table_label)} (${t.rows.length})</div>
								<div class="itr-table-wrap">
									<table class="itr-table">
										<thead><tr><th>#</th><th>${__("Row ID")}</th><th>${__("Captured Values")}</th></tr></thead>
										<tbody>
											${t.rows
												.map(
													(r) => `
														<tr>
															<td>${this._esc(r.row_index)}</td>
															<td><code>${this._esc(r.row_name || "-")}</code></td>
															<td>${(r.fields || [])
																.map((cf) => `<strong>${this._esc(cf.label)}:</strong> ${this._esc(this._format_val(cf.value))}`)
																.join(" &middot; ")}</td>
														</tr>
													`
												)
												.join("")}
										</tbody>
									</table>
								</div>
							</div>
						`
					)
					.join("");
				snapshotHtml = `
					<details ${openAttr} style="margin-top:6px;">
						<summary style="cursor:pointer; font-weight:600; font-size:12px;">
							${__("Captured Document Snapshot")} (${(snap.scalars || []).length} ${__("fields")})
						</summary>
						<div class="itr-table-wrap" style="margin-top:6px; max-height:240px; overflow:auto;">
							<table class="itr-table">
								<thead><tr><th>${__("Field")}</th><th>${__("Label")}</th><th>${__("Value at Event")}</th></tr></thead>
								<tbody>${scalarsRows}</tbody>
							</table>
						</div>
						${tablesHtml}
					</details>
				`;
			}
			stateBoxHtml = `
				<div class="itr-banner itr-banner-info" style="flex-direction:column; gap:6px;">
					<div><strong>${stateTitle}:</strong> ${this._esc(sa.completeness_note)}</div>
					<div class="itr-state-grid">
						${derivedFields
							.map((f) => {
								const changedCls = f.changed_in_this_event ? "is-changed" : "";
								const valBody = f.changed_in_this_event
									? `${this._format_val_html(f.previous_value, "old")} &rarr; ${this._format_val_html(f.value, "new")}`
									: `${this._format_val_html(f.value)} <em class="text-muted" style="font-size:11px;">(${f.classification === "current_value" ? __("Current") : __("At Event")})</em>`;
								return `
									<div class="itr-state-card ${changedCls}">
										<div class="itr-kv-label">${this._esc(f.label)} ${f.changed_in_this_event ? `<span class="itr-badge itr-badge-flow" style="font-size:10px; padding:0 5px;">${__("Changed")}</span>` : ""}</div>
										<div style="margin-top:2px;">${valBody}</div>
									</div>
								`;
							})
							.join("")}
					</div>
					${snapshotHtml}
				</div>
			`;
		} else if (sa) {
			stateBoxHtml = `
				<div class="itr-banner itr-banner-warning" style="flex-direction:column; gap:4px;">
					<div><strong>${__("Historical Value Unavailable / Partial State")}:</strong> ${this._esc(sa.completeness_note || comp.message || __("Complete Version history is unavailable; exact point-in-time snapshot cannot be reconstructed."))}</div>
				</div>
			`;
		}

		const confExplanationHtml =
			ev.confidence === "inferred"
				? `
				<div class="itr-inferred-note" style="margin-top:0;">
					<strong>${__("Inferred Event Explanation:")}</strong> ${this._esc(ev.confidence_reason || __("Derived from current docstatus because no Version transition record was available."))}
				</div>
			`
				: ev.confidence_reason
				? `<div class="text-muted" style="font-size:12px;"><strong>${__("Audit Provenance:")}</strong> ${this._esc(ev.confidence_reason)}</div>`
				: "";

		const trigBy = detail.triggered_by || (ev.metadata && ev.metadata.triggered_by);
		let triggeredByHtml = "";
		if (trigBy) {
			if (trigBy.restricted) {
				triggeredByHtml = `
					<div class="itr-banner itr-banner-info" style="align-items:center; justify-content:space-between;">
						<div><strong>${__("Source Document That Triggered This Change")}:</strong> ${__("Restricted Linked Document")}</div>
					</div>
				`;
			} else {
				const visibleEvents = this._visible_events();
				const canJumpTrig = trigBy.event_id && visibleEvents.some((e) => e.event_id === trigBy.event_id);
				triggeredByHtml = `
					<div class="itr-banner itr-banner-info" style="align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px;">
						<div>
							<strong>${__("Source Document That Triggered This Change")}:</strong>
							<a href="${this._doc_href(trigBy.doctype, trigBy.name)}" class="itr-doc-link itr-inspector-doc-link" data-doctype="${this._esc(trigBy.doctype)}" data-name="${this._esc(trigBy.name)}" style="margin-left:4px;">
								${this._esc(trigBy.doctype)}: ${this._esc(trigBy.name)} &#8599;
							</a>
						</div>
						${
							canJumpTrig
								? `<button class="btn btn-default btn-xs itr-jump-event-btn" data-event-id="${this._esc(trigBy.event_id)}">${__("View Trigger Event")}</button>`
								: ""
						}
					</div>
				`;
			}
		}

		const affectedLinked = detail.affected_linked_documents || [];
		let affectedLinkedHtml = "";
		if (affectedLinked.length) {
			const visibleEvents = this._visible_events();
			const cardsHtml = affectedLinked
				.map((ld) => {
					const ldTs = this._format_ts(ld.event_timestamp) || __("Not available");
					const canJump = ld.event_id && visibleEvents.some((e) => e.event_id === ld.event_id);
					const scalarRows = (ld.changes || [])
						.map(
							(c) => `
								<tr class="${c.is_coercion_noise ? "itr-change-row is-noise" : "itr-change-row"}">
									<td><code>${this._esc(c.field)}</code></td>
									<td><strong>${this._esc(c.label)}</strong></td>
									<td>${this._format_val_html(c.old_value, "old")}</td>
									<td>${this._format_val_html(c.new_value, "new")}</td>
								</tr>
							`
						)
						.join("");
					const childRows = ((ld.child_changes && ld.child_changes.row_changed) || [])
						.map((rc) =>
							(rc.changes || [])
								.map(
									(cc) => `
										<tr class="${cc.is_coercion_noise ? "itr-change-row is-noise" : "itr-change-row"}">
											<td><code>${this._esc(rc.table_field)}[#${this._esc(rc.row_index)}].${this._esc(cc.field)}</code></td>
											<td><strong>${this._esc(rc.table_label)}: ${this._esc(cc.label)}</strong></td>
											<td>${this._format_val_html(cc.old_value, "old")}</td>
											<td>${this._format_val_html(cc.new_value, "new")}</td>
										</tr>
									`
								)
								.join("")
						)
						.join("");
					const allRows = scalarRows + childRows;
					return `
						<div class="itr-card" style="padding:10px 12px; margin-top:8px; background:var(--subtle-bg, #f8fafc);">
							<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:6px;">
								<div>
									<span class="itr-badge itr-badge-info">${this._esc(ld.event_type || __("Updated"))}</span>
									<a href="${this._doc_href(ld.doctype, ld.name)}" class="itr-doc-link itr-inspector-doc-link" data-doctype="${this._esc(ld.doctype)}" data-name="${this._esc(ld.name)}" style="margin-left:4px;">
										${this._esc(ld.doctype)}: ${this._esc(ld.name)} &#8599;
									</a>
								</div>
								<div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap;">
									<span class="text-muted" style="font-size:11.5px;"><strong>${__("Timestamp")}:</strong> ${this._esc(ldTs)}</span>
									${
										canJump
											? `<button class="btn btn-default btn-xs itr-jump-event-btn" data-event-id="${this._esc(ld.event_id)}">${__("Inspect Event")}</button>`
											: ""
									}
								</div>
							</div>
							<div class="text-muted" style="font-size:11.5px; margin-bottom:6px;">
								<strong>${__("Triggered By")}:</strong>
								<a href="${this._doc_href(ev.source_doctype, ev.source_name)}" class="itr-doc-link itr-inspector-doc-link" data-doctype="${this._esc(ev.source_doctype)}" data-name="${this._esc(ev.source_name)}">
									${this._esc(ev.source_doctype)}: ${this._esc(ev.source_name)} &#8599;
								</a>
							</div>
							${
								allRows
									? `<div class="itr-table-wrap">
										<table class="itr-table">
											<thead><tr><th>${__("Field")}</th><th>${__("Label")}</th><th>${__("Previous Value")}</th><th>${__("Updated Value")}</th></tr></thead>
											<tbody>${allRows}</tbody>
										</table>
									</div>`
									: `<div class="text-muted" style="font-size:12px;">${__("No scalar or child-row field changes visible for your permission level.")}</div>`
							}
						</div>
					`;
				})
				.join("");
			affectedLinkedHtml = `
				<div>
					<h6 style="font-weight:600; margin-bottom:4px;">${__("Affected Linked Documents")} (${affectedLinked.length})</h6>
					${cardsHtml}
				</div>
			`;
		}

		const techHtml = detail.technical_detail
			? `
				<div>
					<button class="btn btn-default btn-xs" id="itr-toggle-tech">${__("Show Technical Details (Raw JSON)")}</button>
					<pre class="itr-pre hide" id="itr-tech-pre" style="margin-top:8px;">${this._esc(JSON.stringify(detail.technical_detail, null, 2))}</pre>
				</div>
			`
			: "";

		$inspector.html(`
			<div class="itr-inspector-body">
				<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
					<div>
						<span class="itr-badge itr-badge-flow">${this._esc(ev.event_type)}</span>
						<a href="${this._doc_href(ev.source_doctype, ev.source_name)}" class="itr-doc-link itr-inspector-doc-link" data-doctype="${this._esc(ev.source_doctype)}" data-name="${this._esc(ev.source_name)}" style="margin-left:6px;">
							${this._esc(ev.source_doctype)}: ${this._esc(ev.source_name)} &#8599;
						</a>
					</div>
					<a class="btn btn-default btn-xs itr-inspector-doc-link" href="${this._doc_href(ev.source_doctype, ev.source_name)}" data-doctype="${this._esc(ev.source_doctype)}" data-name="${this._esc(ev.source_name)}">
						${__("Open Source Document")}
					</a>
				</div>
				<div class="itr-kv-grid">
					<div><div class="itr-kv-label">${__("Timestamp")}</div><div>${this._esc(tsText)}</div></div>
					<div><div class="itr-kv-label">${__("Actor")}</div><div>${this._esc(actorText)}</div></div>
					<div><div class="itr-kv-label">${__("Source Record")}</div><div>${srcLink}</div></div>
					<div><div class="itr-kv-label">${__("Confidence")}</div><div>${this._esc(ev.confidence || "-")}</div></div>
				</div>
				${confExplanationHtml}
				${triggeredByHtml}
				${stateBoxHtml}
				${changesHtml}
				${childBlocks.length ? `<div><h6 style="font-weight:600; margin-bottom:6px;">${__("Child-Table Changes")}</h6>${childBlocks.join("")}</div>` : ""}
				${affectedLinkedHtml}
				${techHtml}
			</div>
		`);

		$inspector.find(".itr-jump-event-btn").on("click", (e) => {
			e.preventDefault();
			const targetEventId = $(e.currentTarget).attr("data-event-id");
			this._select_event_by_id(targetEventId);
		});

		$inspector.find(".itr-inspector-doc-link").on("click", (e) => {
			if (e.ctrlKey || e.metaKey || e.shiftKey) return;
			e.preventDefault();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});

		$inspector.find("#itr-toggle-tech").on("click", () => {
			$inspector.find("#itr-tech-pre").toggleClass("hide");
		});
	}

	_truncate(str, max) {
		if (!str) return "";
		return str.length > max ? str.slice(0, max - 1) + "…" : str;
	}
}
