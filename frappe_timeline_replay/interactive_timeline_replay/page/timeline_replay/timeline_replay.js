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
			graph_density: "detailed", // detailed | compact
			show_cancelled: true,
			graph_zoom: 1,
			graph_pan_x: 0,
			graph_pan_y: 0,
			graph_auto_fit: true,
			graph_fullscreen: false,
			collapsed_nodes: {},
			col_window_start: null,
			col_window_end: null,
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
								<option value="all">${__("All Connected (P2P / O2C / Mfg)")}</option>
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
			this.state.selected_node_id = null;
			this.state.selected_event_id = null;
			this.state.cursor_index = -1;
			this.state.col_window_start = null;
			this.state.col_window_end = null;
			this.state.graph_auto_fit = true;
			this._node_event_stats = {};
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
		this.state.graph_auto_fit = true;
		this.state.collapsed_nodes = {};
		this.state.col_window_start = null;
		this.state.col_window_end = null;
		this._node_event_stats = {};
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
				this.state.graph_auto_fit = true;
				this.state.collapsed_nodes = {};
				this.state.col_window_start = null;
				this.state.col_window_end = null;
				this._node_event_stats = {};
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
				this._update_node_event_stats(res.history, !this._has_active_event_filters());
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
				this._update_node_event_stats(history, !this._has_active_event_filters());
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

			<div class="itr-card itr-graph-card ${this.state.graph_fullscreen ? "is-fullscreen" : ""}" id="itr-graph-card">
				<div class="itr-section-head">
					<div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
						<h5>${__("Transaction Journey Map")}</h5>
						<span id="itr-node-filter-pill"></span>
					</div>
					<div class="itr-graph-toolbar">
						<button class="btn btn-default btn-xs ${!this.state.show_cancelled ? "active btn-warning" : ""}" id="itr-toggle-cancelled" title="${__("Show or hide cancelled documents in graph")}">
							${this.state.show_cancelled ? __("Hide Cancelled") : __("Show Cancelled")}
						</button>
						<div class="btn-group btn-group-xs" role="group" aria-label="${__("Card density")}">
							<button class="btn btn-default ${this.state.graph_density === "detailed" ? "active btn-primary" : ""}" id="itr-density-detailed">${__("Detailed")}</button>
							<button class="btn btn-default ${this.state.graph_density === "compact" ? "active btn-primary" : ""}" id="itr-density-compact">${__("Compact")}</button>
						</div>
						<div class="btn-group btn-group-xs" role="group" aria-label="${__("Export graph")}">
							<button class="btn btn-default" id="itr-export-svg" title="${__("Download graph as SVG")}">${__("SVG")}</button>
							<button class="btn btn-default" id="itr-export-png" title="${__("Download graph as PNG")}">${__("PNG")}</button>
						</div>
						<div class="btn-group btn-group-xs" role="group">
							<button class="btn btn-default ${this.state.view_mode === "graph" ? "active btn-primary" : ""}" id="itr-mode-graph">${__("Graph View")}</button>
							<button class="btn btn-default ${this.state.view_mode === "table" ? "active btn-primary" : ""}" id="itr-mode-table">${__("Table View")}</button>
						</div>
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
			if (this.state.graph_fullscreen) {
				this._set_graph_fullscreen(false);
			}
			this.$main.find("#itr-mode-table").addClass("active btn-primary");
			this.$main.find("#itr-mode-graph").removeClass("active btn-primary");
			this._render_graph_or_table();
		});
		this.$main.find("#itr-toggle-cancelled").on("click", () => {
			this.state.show_cancelled = !this.state.show_cancelled;
			this.state.graph_auto_fit = true;
			const $btn = this.$main.find("#itr-toggle-cancelled");
			$btn.toggleClass("active btn-warning", !this.state.show_cancelled)
				.text(this.state.show_cancelled ? __("Hide Cancelled") : __("Show Cancelled"));
			this._render_graph_or_table();
		});
		this.$main.find("#itr-density-detailed").on("click", () => {
			this.state.graph_density = "detailed";
			this.state.graph_auto_fit = true;
			this.$main.find("#itr-density-detailed").addClass("active btn-primary");
			this.$main.find("#itr-density-compact").removeClass("active btn-primary");
			this._render_graph_or_table();
		});
		this.$main.find("#itr-density-compact").on("click", () => {
			this.state.graph_density = "compact";
			this.state.graph_auto_fit = true;
			this.$main.find("#itr-density-compact").addClass("active btn-primary");
			this.$main.find("#itr-density-detailed").removeClass("active btn-primary");
			this._render_graph_or_table();
		});
		this.$main.find("#itr-export-svg").on("click", () => this._export_graph("svg"));
		this.$main.find("#itr-export-png").on("click", () => this._export_graph("png"));

		$(document).off("keydown.itrFullscreen").on("keydown.itrFullscreen", (e) => {
			if (e.key === "Escape" && this.state.graph_fullscreen) {
				this._set_graph_fullscreen(false);
			}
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
				bg: "#f3f3f3",
				border: "#e2e2e2",
				text: "#525252",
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
				bg: "#ffe7e7",
				border: "#ffd8d8",
				text: "#b41d1d",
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
				bg: "#f6e9ff",
				border: "#ecd3ff",
				text: "#6e399d",
			};
		}

		if (node.docstatus === 0 || sLower === "draft") {
			return {
				label: status || __("Draft"),
				cls: "itr-badge-draft",
				bg: "#fff4d3",
				border: "#f6eac0",
				text: "#91400d",
			};
		}

		if (sLower === "closed") {
			return {
				label: status || __("Closed"),
				cls: "itr-badge-neutral",
				bg: "#f3f3f3",
				border: "#e2e2e2",
				text: "#525252",
			};
		}

		if (sLower.includes("partial") || sLower.includes("partly") || sLower === "in process" || sLower === "work in progress" || sLower === "material transferred") {
			return {
				label: status,
				cls: "itr-badge-info",
				bg: "#e6f4ff",
				border: "#d1eaff",
				text: "#0375d3",
			};
		}

		if (
			sLower.startsWith("to ") ||
			sLower === "unpaid" ||
			sLower === "pending" ||
			sLower === "open" ||
			sLower === "not started" ||
			sLower === "on hold" ||
			sLower === "material requested"
		) {
			return {
				label: status,
				cls: "itr-badge-warning",
				bg: "#ffefe4",
				border: "#ffdec5",
				text: "#bd3e0c",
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
				bg: "#e4faeb",
				border: "#bdefcc",
				text: "#14804d",
			};
		}

		return {
			label: status || __("Draft"),
			cls: "itr-badge-neutral",
			bg: "#f3f3f3",
			border: "#e2e2e2",
			text: "#525252",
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

	_has_active_event_filters() {
		const f = this.state.filters || {};
		return Boolean(
			this.state.selected_node_id ||
			f.doctype ||
			f.actor ||
			f.event_type ||
			f.from_date ||
			f.to_date ||
			f.search
		);
	}

	_update_node_event_stats(history, overwrite = false) {
		if (!history || !Array.isArray(history.events)) return;
		if (!overwrite && this._node_event_stats && Object.keys(this._node_event_stats).length) {
			return;
		}
		const stats = {};
		for (const ev of history.events) {
			if (!ev.node_id) continue;
			if (!stats[ev.node_id]) stats[ev.node_id] = { total: 0, comments: 0 };
			stats[ev.node_id].total += 1;
			if (ev.event_type === "Comment") stats[ev.node_id].comments += 1;
		}
		this._node_event_stats = stats;
	}

	_stage_header_label(colNodes) {
		const shortMap = {
			"Material Request": __("Requisition"),
			"Request for Quotation": __("RFQ"),
			"Supplier Quotation": __("Supplier Quote"),
			"Quotation": __("Quotation"),
			"Purchase Order": __("Purchase Order"),
			"Sales Order": __("Sales Order"),
			"Purchase Receipt": __("Receipt"),
			"Stock Entry": __("Stock Entry"),
			"Landed Cost Voucher": __("Landed Cost"),
			"Delivery Note": __("Delivery"),
			"Purchase Invoice": __("Purchase Invoice"),
			"Sales Invoice": __("Sales Invoice"),
			"Production Plan": __("Prod. Plan"),
			"Work Order": __("Work Order"),
			"Job Card": __("Job Card"),
			"Payment Entry": __("Payment"),
		};
		const unique = [];
		for (const n of colNodes) {
			const lbl = shortMap[n.doctype] || n.doctype || __("Stage");
			if (!unique.includes(lbl)) unique.push(lbl);
		}
		return unique.slice(0, 2).join(" / ");
	}

	_format_amount(amount, currency) {
		if (amount === null || amount === undefined || amount === "" || Number.isNaN(Number(amount))) {
			return "";
		}
		const num = Number(amount);
		const cur = currency || frappe.defaults.get_default("currency") || "INR";
		try {
			return new Intl.NumberFormat(cur === "INR" ? "en-IN" : undefined, {
				style: "currency",
				currency: cur,
				maximumFractionDigits: Math.abs(num) % 1 === 0 ? 0 : 2,
			}).format(num);
		} catch (_err) {
			return `${cur} ${num.toLocaleString()}`;
		}
	}

	_date_diff_label(d1, d2) {
		if (!d1 || !d2) return "";
		const t1 = Date.parse(String(d1).slice(0, 10));
		const t2 = Date.parse(String(d2).slice(0, 10));
		if (Number.isNaN(t1) || Number.isNaN(t2)) return "";
		const days = Math.round((t2 - t1) / 86400000);
		if (days === 0) return __("0d");
		return days > 0 ? `+${days}d` : `${days}d`;
	}

	_estimate_pill_w(text, charW = 5.6, pad = 12) {
		return Math.max(30, Math.round(String(text || "").length * charW + pad));
	}

	_get_accent_color(node) {
		if (node.is_restricted) return "#999999";
		if (node.docstatus === 2) return "#e03434";
		if (node.is_return) return "#8e49ca";
		if (node.docstatus === 0) return "#df9311";
		const sLower = String(node.status || "").toLowerCase();
		if (sLower.includes("overdue") || sLower === "rejected" || sLower === "stopped") return "#e03434";
		if (sLower.includes("partial") || sLower.includes("partly") || sLower === "in process" || sLower === "work in progress" || sLower === "material transferred") return "#0d8ef8";
		if (sLower.startsWith("to ") || sLower === "unpaid" || sLower === "pending" || sLower === "open" || sLower === "not started" || sLower === "on hold" || sLower === "material requested") return "#e86c13";
		return "#268c5c";
	}

	_apply_graph_transform() {
		const $stage = this.$main.find("#itr-graph-stage");
		const $sizer = this.$main.find("#itr-graph-sizer");
		const svg = $stage.find(".itr-graph-svg")[0];
		if (!$stage.length || !svg) return;
		const z = this.state.graph_zoom || 1;
		const svgW = Number(svg.getAttribute("width")) || 640;
		const svgH = Number(svg.getAttribute("height")) || 260;
		if ($sizer.length) {
			$sizer.css({
				width: `${Math.ceil(svgW * z)}px`,
				height: `${Math.ceil(svgH * z)}px`,
			});
		}
		$stage.css("transform", `scale(${z})`);
		this.$main.find("#itr-zoom-reset").text(`${Math.round(z * 100)}%`);
	}

	_fit_graph_to_viewport() {
		const $wrap = this.$main.find(".itr-graph-wrap");
		const svg = $wrap.find(".itr-graph-svg")[0];
		if (!$wrap.length || !svg) return;
		const svgW = Number(svg.getAttribute("width")) || 640;
		const svgH = Number(svg.getAttribute("height")) || 260;
		const vw = Math.max(200, $wrap.innerWidth() - 16);
		const vh = Math.max(160, $wrap.innerHeight() - 16);
		const fit = Math.min(1, vw / svgW, vh / svgH);
		this.state.graph_zoom = Math.max(0.35, Math.round(fit * 100) / 100);
		this.state.graph_auto_fit = false;
		this._apply_graph_transform();
		$wrap[0].scrollLeft = 0;
		$wrap[0].scrollTop = 0;
	}

	_zoom_graph_at(newZoom, originX = null, originY = null) {
		const $wrap = this.$main.find(".itr-graph-wrap");
		const wrapEl = $wrap[0];
		const oldZoom = this.state.graph_zoom || 1;
		const clamped = Math.max(0.35, Math.min(2.2, Math.round(newZoom * 100) / 100));
		if (wrapEl) {
			if (originX == null || originY == null) {
				originX = wrapEl.clientWidth / 2;
				originY = wrapEl.clientHeight / 2;
			}
			const contentX = (wrapEl.scrollLeft + originX) / oldZoom;
			const contentY = (wrapEl.scrollTop + originY) / oldZoom;
			this.state.graph_zoom = clamped;
			this.state.graph_auto_fit = false;
			this._apply_graph_transform();
			wrapEl.scrollLeft = Math.max(0, contentX * clamped - originX);
			wrapEl.scrollTop = Math.max(0, contentY * clamped - originY);
		} else {
			this.state.graph_zoom = clamped;
			this.state.graph_auto_fit = false;
			this._apply_graph_transform();
		}
	}

	_set_graph_fullscreen(enabled) {
		this.state.graph_fullscreen = Boolean(enabled);
		this.$main.find("#itr-graph-card").toggleClass("is-fullscreen", this.state.graph_fullscreen);
		$("body").toggleClass("itr-fullscreen-lock", this.state.graph_fullscreen);
		this.$main
			.find("#itr-zoom-fullscreen")
			.attr("title", this.state.graph_fullscreen ? __("Exit Fullscreen (Esc)") : __("Fullscreen"))
			.html(this.state.graph_fullscreen ? "&#x2715;" : "&#x26F6;");
		requestAnimationFrame(() => this._fit_graph_to_viewport());
	}

	_build_export_svg_string() {
		const svgEl = this.$main.find(".itr-graph-svg")[0];
		if (!svgEl) return null;
		const clone = svgEl.cloneNode(true);
		const width = Number(svgEl.getAttribute("width")) || 800;
		const height = Number(svgEl.getAttribute("height")) || 400;
		const cs = getComputedStyle(this.$main.find(".itr-graph-wrap")[0] || document.body);
		const varMap = {
			"--card-bg": cs.getPropertyValue("--card-bg").trim() || "#ffffff",
			"--subtle-bg": cs.getPropertyValue("--subtle-bg").trim() || "#f8f8f8",
			"--bg-color": cs.getPropertyValue("--bg-color").trim() || "#f8f8f8",
			"--blue-50": cs.getPropertyValue("--blue-50").trim() || "#f1f8fe",
			"--border-color": cs.getPropertyValue("--border-color").trim() || "#e2e2e2",
			"--text-color": cs.getPropertyValue("--text-color").trim() || "#171717",
			"--text-muted": cs.getPropertyValue("--text-muted").trim() || "#7c7c7c",
			"--gray-50": cs.getPropertyValue("--gray-50").trim() || "#f8f8f8",
			"--gray-100": cs.getPropertyValue("--gray-100").trim() || "#f3f3f3",
			"--gray-200": cs.getPropertyValue("--gray-200").trim() || "#ededed",
			"--gray-300": cs.getPropertyValue("--gray-300").trim() || "#e2e2e2",
			"--gray-400": cs.getPropertyValue("--gray-400").trim() || "#c7c7c7",
			"--gray-700": cs.getPropertyValue("--gray-700").trim() || "#525252",
			"--gray-900": cs.getPropertyValue("--gray-900").trim() || "#171717",
		};

		// Add solid background rectangle
		const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
		bg.setAttribute("x", "0");
		bg.setAttribute("y", "0");
		bg.setAttribute("width", String(width));
		bg.setAttribute("height", String(height));
		bg.setAttribute("fill", varMap["--blue-50"]);
		clone.insertBefore(bg, clone.firstChild);

		// Inline key class fills/strokes so standalone SVG/PNG renders cleanly outside Desk CSS
		clone.querySelectorAll(".itr-edge-label-bg").forEach((el) => {
			el.setAttribute("fill", varMap["--card-bg"]);
			el.setAttribute("stroke", varMap["--border-color"]);
			el.setAttribute("stroke-width", "0.8");
		});
		clone.querySelectorAll(".itr-stage-header-pill").forEach((el) => {
			el.setAttribute("fill", varMap["--card-bg"]);
			el.setAttribute("stroke", varMap["--border-color"]);
			el.setAttribute("stroke-width", "1");
		});
		clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
		clone.setAttribute("font-family", "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif");

		let serialized = new XMLSerializer().serializeToString(clone);
		Object.entries(varMap).forEach(([k, v]) => {
			const re = new RegExp(`var\\(${k}(?:,\\s*[^)]+)?\\)`, "g");
			serialized = serialized.replace(re, v);
		});
		return { xml: serialized, width, height };
	}

	_export_graph(format) {
		const payload = this._build_export_svg_string();
		if (!payload) {
			frappe.msgprint(__("Switch to Graph View before exporting."));
			return;
		}
		const baseName = `${this.state.doctype || "journey"}-${this.state.name || "export"}`
			.replace(/[^a-zA-Z0-9_-]+/g, "_");
		const svgBlob = new Blob([payload.xml], { type: "image/svg+xml;charset=utf-8" });
		const url = URL.createObjectURL(svgBlob);

		if (format === "svg") {
			const a = document.createElement("a");
			a.href = url;
			a.download = `${baseName}.svg`;
			document.body.appendChild(a);
			a.click();
			a.remove();
			setTimeout(() => URL.revokeObjectURL(url), 1000);
			return;
		}

		// PNG export at 2x DPI
		const img = new Image();
		img.onload = () => {
			const scale = 2;
			const canvas = document.createElement("canvas");
			canvas.width = payload.width * scale;
			canvas.height = payload.height * scale;
			const ctx = canvas.getContext("2d");
			ctx.scale(scale, scale);
			ctx.drawImage(img, 0, 0, payload.width, payload.height);
			URL.revokeObjectURL(url);
			canvas.toBlob((pngBlob) => {
				if (!pngBlob) return;
				const pngUrl = URL.createObjectURL(pngBlob);
				const a = document.createElement("a");
				a.href = pngUrl;
				a.download = `${baseName}.png`;
				document.body.appendChild(a);
				a.click();
				a.remove();
				setTimeout(() => URL.revokeObjectURL(pngUrl), 1000);
			}, "image/png");
		};
		img.onerror = () => {
			URL.revokeObjectURL(url);
			frappe.msgprint(__("Unable to rasterize graph to PNG. Try exporting as SVG."));
		};
		img.src = url;
	}

	_render_svg_graph($container, journey) {
		const allNodes = journey.nodes || [];
		const allEdges = journey.edges || [];
		const filteredNodes = this.state.show_cancelled
			? allNodes
			: allNodes.filter((n) => n.docstatus !== 2 || n.is_start);

		if (!filteredNodes.length) {
			$container.html(`<div class="itr-empty">${__("No nodes to display.")}</div>`);
			return;
		}

		// Group all eligible nodes by stage_order first so we can auto-window >5 columns around START
		const fullStageMap = new Map();
		const fullNodeById = {};
		filteredNodes.forEach((n) => {
			fullNodeById[n.node_id] = n;
			const stage = n.stage_order != null ? n.stage_order : 99;
			if (!fullStageMap.has(stage)) fullStageMap.set(stage, []);
			fullStageMap.get(stage).push(n);
		});
		const allSortedStages = Array.from(fullStageMap.keys()).sort((a, b) => a - b);
		const maxDefaultCols = 5;

		if (allSortedStages.length > maxDefaultCols) {
			if (
				this.state.col_window_start == null ||
				this.state.col_window_end == null ||
				this.state.col_window_start >= allSortedStages.length ||
				this.state.col_window_end >= allSortedStages.length
			) {
				const startNode = filteredNodes.find((n) => n.is_start);
				const startStage = startNode && startNode.stage_order != null ? startNode.stage_order : allSortedStages[0];
				const startIdx = Math.max(0, allSortedStages.indexOf(startStage));
				let wStart = Math.max(0, startIdx - 2);
				let wEnd = Math.min(allSortedStages.length - 1, wStart + maxDefaultCols - 1);
				wStart = Math.max(0, wEnd - maxDefaultCols + 1);
				this.state.col_window_start = wStart;
				this.state.col_window_end = wEnd;
			}
		} else {
			this.state.col_window_start = 0;
			this.state.col_window_end = Math.max(0, allSortedStages.length - 1);
		}

		const wStart = Math.max(0, this.state.col_window_start || 0);
		const wEnd = Math.min(allSortedStages.length - 1, this.state.col_window_end != null ? this.state.col_window_end : allSortedStages.length - 1);
		const hiddenLeftStages = allSortedStages.slice(0, wStart);
		const hiddenRightStages = allSortedStages.slice(wEnd + 1);
		const hasLeftMore = hiddenLeftStages.length > 0;
		const hasRightMore = hiddenRightStages.length > 0;
		const sortedStages = allSortedStages.slice(wStart, wEnd + 1);

		const stageMap = new Map();
		const nodes = [];
		sortedStages.forEach((stage) => {
			const stageNodes = fullStageMap.get(stage) || [];
			stageMap.set(stage, stageNodes);
			stageNodes.forEach((n) => nodes.push(n));
		});
		const visibleNodeIds = new Set(nodes.map((n) => n.node_id));
		const edges = allEdges.filter((e) => visibleNodeIds.has(e.from_node) && visibleNodeIds.has(e.to_node));

		// Also build full graph adjacency so hover-branch info remains accurate across visible nodes
		const isCompact = this.state.graph_density === "compact";
		const collapsedMap = this.state.collapsed_nodes || {};
		const nodeW = isCompact ? 216 : 256;
		const nodeH = isCompact ? 74 : 116;
		const collapsedH = 34;
		const colGap = isCompact ? 116 : 132;
		const rowGap = isCompact ? 22 : 30;
		const headerH = 34;
		const colBtnW = 54;
		const laneOverhang = Math.round(colGap * 0.28);
		const leftMorePad = hasLeftMore ? colBtnW + laneOverhang + 20 : 0;
		const rightMorePad = hasRightMore ? colBtnW + laneOverhang + 20 : 0;
		const padX = 28;
		const padTop = 16;
		const padY = padTop + headerH + 20;

		const nodeById = {};
		const colIndexByNode = {};
		sortedStages.forEach((stage, colIdx) => {
			stageMap.get(stage).forEach((n) => {
				nodeById[n.node_id] = n;
				colIndexByNode[n.node_id] = colIdx;
			});
		});

		const incomingByNode = {};
		const outgoingByNode = {};
		edges.forEach((e) => {
			if (!incomingByNode[e.to_node]) incomingByNode[e.to_node] = [];
			incomingByNode[e.to_node].push(e);
			if (!outgoingByNode[e.from_node]) outgoingByNode[e.from_node] = [];
			outgoingByNode[e.from_node].push(e);
		});

		// Pick nearest upstream parent so child rows align cleanly with their branch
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

		const positions = {};
		let maxBottom = padY + collapsedH;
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
				const h = collapsedMap[n.node_id] ? collapsedH : nodeH;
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
					x: padX + leftMorePad + colIdx * (nodeW + colGap),
					y: desiredY,
					w: nodeW,
					h,
				};
				nextY = desiredY + h + rowGap;
				if (desiredY + h > maxBottom) maxBottom = desiredY + h;
			});
		});

		// Suppress redundant transitive "flow" shortcuts (e.g. PO -> PI when PO -> PR -> PI exists)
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

		// Classify edges so skip-column and same-column edges get dedicated non-overlapping lanes
		const sameColLaneCount = {};
		let maxRightGutterExtra = 0;
		const lastColIdx = sortedStages.length - 1;
		const skipEdges = [];
		visibleEdges.forEach((e) => {
			const c1 = colIndexByNode[e.from_node];
			const c2 = colIndexByNode[e.to_node];
			if (e.from_node === e.to_node || c1 === c2) {
				sameColLaneCount[c1] = (sameColLaneCount[c1] || 0) + 1;
				if (c1 === lastColIdx) {
					maxRightGutterExtra = Math.max(maxRightGutterExtra, 36 + sameColLaneCount[c1] * 18 + 86);
				}
			} else if (c1 != null && c2 != null && Math.abs(c2 - c1) > 1) {
				skipEdges.push(e);
			}
		});

		const bottomChannelExtra = skipEdges.length ? 36 + skipEdges.length * 28 : 26;
		const svgW = Math.max(
			640,
			padX * 2 +
				leftMorePad +
				rightMorePad +
				sortedStages.length * nodeW +
				Math.max(0, sortedStages.length - 1) * colGap +
				maxRightGutterExtra
		);
		const svgH = Math.max(260, maxBottom + bottomChannelExtra);

		// Stage column swimlanes + pill headers (#3)
		const stageHeadersSvg = sortedStages
			.map((stage, colIdx) => {
				const colNodes = stageMap.get(stage);
				const colX = padX + leftMorePad + colIdx * (nodeW + colGap);
				const laneX = colX - colGap * 0.28;
				const laneW = nodeW + colGap * 0.56;
				const label = this._stage_header_label(colNodes);
				const countBadge = `${colNodes.length}`;
				const pillY = padTop;
				return `
					<g class="itr-stage-col-header">
						<rect class="itr-stage-header-pill" x="${colX}" y="${pillY}" width="${nodeW}" height="${headerH - 4}" rx="8" />
						<text x="${colX + 12}" y="${pillY + 19}" font-size="11" font-weight="700" fill="var(--text-color, #171717)">${this._esc(this._truncate(label, isCompact ? 20 : 25))}</text>
						<rect x="${colX + nodeW - 30}" y="${pillY + 6}" width="20" height="18" rx="9" fill="var(--gray-100, #f3f3f3)" stroke="var(--gray-300, #e2e2e2)" stroke-width="0.8" />
						<text x="${colX + nodeW - 20}" y="${pillY + 18.5}" text-anchor="middle" font-size="10" font-weight="700" fill="var(--gray-700, #525252)">${countBadge}</text>
					</g>
				`;
			})
			.join("");

		// Left / right "+ N" column expand controls when >5 columns exist
		const colExpandBtnsSvg = [];
		const midLaneY = Math.round((padY + maxBottom) / 2);
		if (hasLeftMore) {
			const hiddenNames = hiddenLeftStages
				.map((st) => this._stage_header_label(fullStageMap.get(st) || []))
				.join(", ");
			const bx = 12;
			const by = padTop;
			const bh = Math.max(88, svgH - padTop - 16);
			colExpandBtnsSvg.push(`
				<g class="itr-svg-col-btn" data-side="left">
					<title>${this._esc(__("Show more earlier columns: {0} (Shift+click to show all)", [hiddenNames]))}</title>
					<rect x="${bx}" y="${by}" width="${colBtnW}" height="${bh}" rx="10" fill="var(--card-bg, #ffffff)" stroke="var(--gray-300, #e2e2e2)" stroke-dasharray="4,3" stroke-width="1.2" />
					<circle cx="${bx + colBtnW / 2}" cy="${Math.min(midLaneY - 12, by + bh / 2 - 12)}" r="13" fill="var(--gray-100, #f3f3f3)" stroke="var(--gray-400, #c7c7c7)" stroke-width="1" />
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY - 7, by + bh / 2 - 7)}" text-anchor="middle" font-size="16" font-weight="700" fill="var(--gray-900, #171717)">+</text>
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY + 14, by + bh / 2 + 14)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--gray-600, #7c7c7c)">+${hiddenLeftStages.length}</text>
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY + 26, by + bh / 2 + 26)}" text-anchor="middle" font-size="8.5" fill="var(--gray-600, #7c7c7c)">${hiddenLeftStages.length === 1 ? __("col") : __("cols")}</text>
				</g>
			`);
		}
		if (hasRightMore) {
			const hiddenNames = hiddenRightStages
				.map((st) => this._stage_header_label(fullStageMap.get(st) || []))
				.join(", ");
			const bx = svgW - colBtnW - 12;
			const by = padTop;
			const bh = Math.max(88, svgH - padTop - 16);
			colExpandBtnsSvg.push(`
				<g class="itr-svg-col-btn" data-side="right">
					<title>${this._esc(__("Show more later columns: {0} (Shift+click to show all)", [hiddenNames]))}</title>
					<rect x="${bx}" y="${by}" width="${colBtnW}" height="${bh}" rx="10" fill="var(--card-bg, #ffffff)" stroke="var(--gray-300, #e2e2e2)" stroke-dasharray="4,3" stroke-width="1.2" />
					<circle cx="${bx + colBtnW / 2}" cy="${Math.min(midLaneY - 12, by + bh / 2 - 12)}" r="13" fill="var(--gray-100, #f3f3f3)" stroke="var(--gray-400, #c7c7c7)" stroke-width="1" />
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY - 7, by + bh / 2 - 7)}" text-anchor="middle" font-size="16" font-weight="700" fill="var(--gray-900, #171717)">+</text>
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY + 14, by + bh / 2 + 14)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--gray-600, #7c7c7c)">+${hiddenRightStages.length}</text>
					<text x="${bx + colBtnW / 2}" y="${Math.min(midLaneY + 26, by + bh / 2 + 26)}" text-anchor="middle" font-size="8.5" fill="var(--gray-600, #7c7c7c)">${hiddenRightStages.length === 1 ? __("col") : __("cols")}</text>
				</g>
			`);
		}

		const activeEvent = this._current_event();
		const highlightedNodeId = activeEvent ? activeEvent.node_id : null;
		const sameColSeen = {};
		let skipSeenIdx = 0;
		const adjLabelSlots = [];

		const edgesSvg = visibleEdges
			.map((e) => {
				const p1 = positions[e.from_node];
				const p2 = positions[e.to_node];
				if (!p1 || !p2) return "";

				const n1 = nodeById[e.from_node] || {};
				const n2 = nodeById[e.to_node] || {};
				const delta = this._date_diff_label(n1.transaction_date, n2.transaction_date);
				const c1 = colIndexByNode[e.from_node];
				const c2 = colIndexByNode[e.to_node];
				const isSameCol = e.from_node === e.to_node || c1 === c2;
				const isSkipCol = !isSameCol && c1 != null && c2 != null && Math.abs(c2 - c1) > 1;

				let pathD;
				let labelX;
				let labelY;
				let labelAnchor = "middle";
				let shortText = this._truncate(e.label || "", isSkipCol ? 22 : isSameCol ? 13 : 18);
				if (delta && !isSameCol) {
					shortText = shortText ? `${shortText} · ${delta}` : delta;
				} else if (delta && isSameCol) {
					shortText = `${shortText} · ${delta}`;
				}

				if (isSameCol) {
					// Route same-column Amendment / Return links cleanly in the right-side gutter (#1)
					const lane = sameColSeen[c1] || 0;
					sameColSeen[c1] = lane + 1;
					const x1 = p1.x + p1.w;
					const y1 = p1.y + Math.round(p1.h * 0.68);
					const x2 = p2.x + p2.w;
					const y2 = p2.y + Math.round(p2.h * 0.32);
					const gx = p1.x + p1.w + 30 + lane * 20;
					const r = 10;
					const goingDown = y2 >= y1;
					if (goingDown) {
						pathD = `M ${x1} ${y1} L ${gx - r} ${y1} Q ${gx} ${y1} ${gx} ${y1 + r} L ${gx} ${y2 - r} Q ${gx} ${y2} ${gx - r} ${y2} L ${x2} ${y2}`;
					} else {
						pathD = `M ${x1} ${y1} L ${gx - r} ${y1} Q ${gx} ${y1} ${gx} ${y1 - r} L ${gx} ${y2 + r} Q ${gx} ${y2} ${gx - r} ${y2} L ${x2} ${y2}`;
					}
					labelX = gx + 4;
					labelY = Math.round((y1 + y2) / 2);
					labelAnchor = "middle";
				} else if (isSkipCol) {
					// Route skip-column links along a dedicated bottom channel below all cards (#4)
					const chIdx = skipSeenIdx++;
					const channelY = maxBottom + 30 + chIdx * 28;
					const x1 = p1.x + Math.round(p1.w / 2);
					const y1 = p1.y + p1.h;
					const x2 = p2.x + Math.round(p2.w / 2);
					const y2 = p2.y + p2.h;
					const dir = x2 >= x1 ? 1 : -1;
					const r = 12;
					pathD = `M ${x1} ${y1} L ${x1} ${channelY - r} Q ${x1} ${channelY} ${x1 + dir * r} ${channelY} L ${x2 - dir * r} ${channelY} Q ${x2} ${channelY} ${x2} ${channelY - r} L ${x2} ${y2}`;
					labelX = Math.round((x1 + x2) / 2);
					labelY = channelY;
				} else {
					const goingLeft = p2.x < p1.x;
					const x1 = goingLeft ? p1.x : p1.x + p1.w;
					const y1 = p1.y + Math.round(p1.h / 2);
					const x2 = goingLeft ? p2.x + p2.w : p2.x;
					const y2 = p2.y + Math.round(p2.h / 2);
					const dx = Math.max(38, Math.abs(x2 - x1) * 0.45);
					pathD = goingLeft
						? `M ${x1} ${y1} C ${x1 - dx} ${y1}, ${x2 + dx} ${y2}, ${x2} ${y2}`
						: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
					labelX = Math.round((x1 + x2) / 2);
					labelY = Math.round((y1 + y2) / 2) - 10;

					// Simple collision nudge when multiple labels share the same vertical column gap
					for (const slot of adjLabelSlots) {
						if (Math.abs(slot.x - labelX) < 40 && Math.abs(slot.y - labelY) < 18) {
							labelY = slot.y + 18;
						}
					}
					adjLabelSlots.push({ x: labelX, y: labelY });
				}

				const isAmendment = e.edge_kind === "amendment";
				const isReturn = e.edge_kind === "return";
				const isSpecial = isAmendment || isReturn;
				const stroke = isAmendment ? "#e03434" : isReturn ? "#8e49ca" : isSkipCol ? "#c7c7c7" : "#7c7c7c";
				const dash = isSpecial || isSkipCol ? 'stroke-dasharray="5,3"' : "";
				// Matched arrowhead marker color per edge kind (#2)
				const marker = isAmendment
					? "url(#itr-arrow-amendment)"
					: isReturn
					? "url(#itr-arrow-return)"
					: isSkipCol
					? "url(#itr-arrow-skip)"
					: "url(#itr-arrow-flow)";

				const textColor = isAmendment ? "#b41d1d" : isReturn ? "#6e399d" : "var(--text-muted, #7c7c7c)";
				const pillW = this._estimate_pill_w(shortText, 5.2, 12);
				const pillX = labelAnchor === "start" ? labelX - 4 : Math.round(labelX - pillW / 2);
				const pillY = labelY - 8;

				return `
					<g class="itr-edge-group" data-from="${this._esc(e.from_node)}" data-to="${this._esc(e.to_node)}">
						<title>${this._esc(n1.name || e.from_node)} → ${this._esc(n2.name || e.to_node)} (${this._esc(e.label)}${delta ? `, ${delta}` : ""})</title>
						<path d="${pathD}" fill="none" stroke="${stroke}" stroke-width="${isSpecial ? "2" : isSkipCol ? "1.6" : "1.8"}" ${dash} marker-end="${marker}" />
						${
							shortText
								? `<rect class="itr-edge-label-bg" x="${pillX}" y="${pillY}" width="${pillW}" height="16" rx="5" />
								   <text x="${labelAnchor === "start" ? labelX + 2 : labelX}" y="${labelY + 3.2}" text-anchor="${labelAnchor}" font-size="9" font-weight="600" fill="${textColor}">${this._esc(shortText)}</text>`
								: ""
						}
					</g>
				`;
			})
			.join("");

		const statsMap = this._node_event_stats || {};
		const nodesSvg = nodes
			.map((n) => {
				const pos = positions[n.node_id];
				if (!pos) return "";

				const isCancelled = n.docstatus === 2;
				const accent = this._get_accent_color(n);
				const isSelected = this.state.selected_node_id === n.node_id;
				const isEventTarget = highlightedNodeId === n.node_id;
				const borderStroke = isSelected || isEventTarget ? "var(--gray-900, #171717)" : "var(--border-color, #e2e2e2)";
				const borderWidth = isSelected || isEventTarget ? 2.2 : n.is_start ? 1.8 : 1;
				const cardFill = n.is_restricted
					? "var(--gray-100, #f3f3f3)"
					: isCancelled
					? "var(--red-50, #fff5f5)"
					: n.is_return
					? "var(--purple-50, #f8f3fb)"
					: "var(--card-bg, #ffffff)";
				const dash = n.is_restricted || n.docstatus === 0 ? 'stroke-dasharray="5,3"' : "";

				const comp = n.completeness || {};
				const incomplete = !n.is_restricted && comp.status && comp.status !== "complete_tracking";
				const statusTheme = this._get_status_theme(n);
				const statusText = this._truncate(statusTheme.label, isCompact ? 16 : 20);
				const pillW = Math.min(pos.w - 110, Math.max(48, Math.round(statusText.length * 5.8) + 16));
				const amountText = n.is_restricted
					? ""
					: this._format_amount(n.amount, n.currency) || n.metric_label || "";

				const st = statsMap[n.node_id] || { total: 0, comments: 0 };
				const evPillText = st.total ? `${st.total} ${st.total === 1 ? __("event") : __("events")}` : "";
				const evTooltip = st.comments
					? __("{0} total events (including {1} comment(s))", [st.total, st.comments])
					: __("{0} total event(s)", [st.total]);
				const cmtTooltip = __("{0} comment(s) — click to filter comments", [st.comments]);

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
				const titleDecoration = isCancelled ? 'text-decoration="line-through"' : "";
				const idColor = n.is_restricted ? "var(--text-color, #171717)" : isCancelled ? "#b41d1d" : "var(--text-color, #171717)";

				// Right-aligned top badge area (collapse − / START / event count / comment count)
				let topRightSvg = "";
				const badgeY = pos.y + 8;
				const badgeH = 17;
				let rxCursor = pos.x + pos.w - 10;
				const isCollapsed = Boolean(collapsedMap[n.node_id]);

				// Always place the minimize/expand (− / +) button in the exact same top-right slot
				const cBtnSize = 17;
				rxCursor -= cBtnSize;
				const cBtnX = rxCursor;
				const cBtnY = badgeY;
				const collapseTitle = isCollapsed ? __("Expand card") : __("Minimize card");
				const collapseSymbol = isCollapsed ? "+" : "−";
				topRightSvg += `<g class="itr-svg-collapse-btn" data-nid="${this._esc(n.node_id)}"><title>${this._esc(collapseTitle)}</title><rect x="${cBtnX}" y="${cBtnY}" width="${cBtnSize}" height="${cBtnSize}" rx="5" fill="var(--gray-50, #f8f8f8)" stroke="var(--gray-300, #e2e2e2)" stroke-width="0.9"/><text x="${cBtnX + cBtnSize / 2}" y="${cBtnY + 12.2}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--gray-700, #525252)">${collapseSymbol}</text></g>`;
				rxCursor -= 5;

				const clipId = `itr-clip-${this._esc(n.node_id).replace(/[^a-zA-Z0-9_-]/g, "_")}`;

				if (isCollapsed) {
					return `
						<g class="itr-node-group is-collapsed ${isCancelled ? "is-cancelled" : ""}" data-nid="${this._esc(n.node_id)}" data-restricted="${n.is_restricted ? "1" : "0"}">
							<title>${this._esc(n.doctype)}: ${this._esc(n.name)} (${this._esc(statusTheme.label)})${amountText ? " — " + this._esc(amountText) : ""} — ${__("Minimized (click + to expand)")}</title>
							<defs><clipPath id="${clipId}"><rect x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="8" /></clipPath></defs>
							<rect class="itr-node-card" x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="8" fill="${cardFill}" stroke="${borderStroke}" stroke-width="${borderWidth}" ${dash} />
							<rect x="${pos.x}" y="${pos.y}" width="5" height="${pos.h}" fill="${accent}" clip-path="url(#${clipId})" />
							${
								n.is_restricted
									? `<text x="${pos.x + 12}" y="${pos.y + 21}" font-size="10.5" font-weight="700" fill="${idColor}">${this._esc(this._truncate(n.name, isCompact ? 18 : 22))}</text>`
									: `<g class="itr-svg-open-doc" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}">
										<title>${__("Open {0} {1}", [n.doctype, n.name])}</title>
										<rect x="${pos.x + 8}" y="${pos.y + 7}" width="${pos.w - 42}" height="20" rx="4" fill="transparent" />
										<text x="${pos.x + 12}" y="${pos.y + 21}" font-size="10.5" font-weight="700" fill="${idColor}" ${titleDecoration}>${this._esc(this._truncate(n.name, isCompact ? 18 : 24))} ↗</text>
									</g>`
							}
							${topRightSvg}
						</g>
					`;
				}

				if (n.is_start) {
					const w = 40;
					rxCursor -= w;
					topRightSvg += `<rect x="${rxCursor}" y="${badgeY}" width="${w}" height="${badgeH}" rx="8.5" fill="var(--gray-900, #171717)"/><text x="${rxCursor + w / 2}" y="${badgeY + 11.5}" text-anchor="middle" font-size="8.5" font-weight="700" fill="#ffffff">START</text>`;
					rxCursor -= 5;
				}
				if (!n.is_restricted && evPillText) {
					const displayEv = evPillText;
					const w = Math.max(50, Math.round(displayEv.length * 5.2 + 14));
					rxCursor -= w;
					topRightSvg += `<g class="itr-svg-ev-pill"><title>${this._esc(evTooltip)}</title><rect x="${rxCursor}" y="${badgeY}" width="${w}" height="${badgeH}" rx="8.5" fill="var(--gray-100, #f3f3f3)" stroke="var(--gray-300, #e2e2e2)" stroke-width="0.8"/><text x="${rxCursor + w / 2}" y="${badgeY + 11.5}" text-anchor="middle" font-size="8.8" font-weight="600" fill="var(--gray-700, #525252)">${this._esc(displayEv)}</text></g>`;
					rxCursor -= 5;
				}
				if (!n.is_restricted && !isCompact && st.comments) {
					const countStr = String(st.comments);
					const w = Math.max(34, 24 + countStr.length * 5.5);
					rxCursor -= w;
					const iconX = rxCursor + 7.5;
					const iconY = badgeY + 3;
					topRightSvg += `<g class="itr-svg-cmt-pill" data-nid="${this._esc(n.node_id)}" style="cursor:pointer;"><title>${this._esc(cmtTooltip)}</title><rect x="${rxCursor}" y="${badgeY}" width="${w}" height="${badgeH}" rx="8.5" fill="var(--blue-50, #f1f8fe)" stroke="var(--blue-200, #d1eaff)" stroke-width="0.8"/><path d="M ${iconX} ${iconY + 1.5} h 7.5 a 1.5 1.5 0 0 1 1.5 1.5 v 3.5 a 1.5 1.5 0 0 1 -1.5 1.5 h -4 l -2.2 2 v -2 h -1.3 a 1.5 1.5 0 0 1 -1.5 -1.5 v -3.5 a 1.5 1.5 0 0 1 1.5 -1.5 z" fill="none" stroke="#0375d3" stroke-width="1" stroke-linejoin="round" /><text x="${rxCursor + w - 9.5}" y="${badgeY + 11.6}" text-anchor="middle" font-size="9" font-weight="700" fill="#0375d3">${this._esc(countStr)}</text></g>`;
				}

				if (isCompact) {
					return `
						<g class="itr-node-group ${isCancelled ? "is-cancelled" : ""}" data-nid="${this._esc(n.node_id)}" data-restricted="${n.is_restricted ? "1" : "0"}">
							<title>${this._esc(n.doctype)}: ${this._esc(n.name)} (${this._esc(statusTheme.label)})${amountText ? " — " + this._esc(amountText) : ""}${this._esc(parentTooltip)}${incomplete ? " — " + this._esc(comp.message) : ""}</title>
							<defs><clipPath id="${clipId}"><rect x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="9" /></clipPath></defs>
							<rect class="itr-node-card" x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="9" fill="${cardFill}" stroke="${borderStroke}" stroke-width="${borderWidth}" ${dash} />
							<rect x="${pos.x}" y="${pos.y}" width="5" height="${pos.h}" fill="${accent}" clip-path="url(#${clipId})" />
							<text x="${pos.x + 12}" y="${pos.y + 18}" font-size="9.5" font-weight="700" fill="var(--text-muted, #64748b)">${this._esc(this._truncate(n.doctype, n.is_start ? 13 : 16))}</text>
							${topRightSvg}
							${
								n.is_restricted
									? `<text x="${pos.x + 12}" y="${pos.y + 37}" font-size="11.5" font-weight="700" fill="${idColor}">${this._esc(this._truncate(n.name, 22))}</text>`
									: `<g class="itr-svg-open-doc" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}">
										<title>${__("Open {0} {1}", [n.doctype, n.name])}</title>
										<rect x="${pos.x + 8}" y="${pos.y + 24}" width="${pos.w - 16}" height="18" rx="4" fill="transparent" />
										<text x="${pos.x + 12}" y="${pos.y + 37}" font-size="11.5" font-weight="700" fill="${idColor}" ${titleDecoration}>${this._esc(this._truncate(n.name, 22))} ↗</text>
									</g>`
							}
							<rect x="${pos.x + 12}" y="${pos.y + 47}" width="${pillW}" height="18" rx="9" fill="${statusTheme.bg}" stroke="${statusTheme.border}" stroke-width="0.9" />
							<text x="${pos.x + 20}" y="${pos.y + 59.5}" font-size="9.5" font-weight="700" fill="${statusTheme.text}">${this._esc(statusText)}</text>
							${amountText ? `<text x="${pos.x + pos.w - 10}" y="${pos.y + 60}" text-anchor="end" font-size="10.5" font-weight="700" fill="var(--text-color, #0f172a)">${this._esc(amountText)}</text>` : ""}
							${incomplete ? `<circle cx="${pos.x + pos.w - 10}" cy="${pos.y + pos.h - 10}" r="6" fill="#e86c13"><title>${this._esc(comp.message || __("History Incomplete"))}</title></circle><text x="${pos.x + pos.w - 10}" y="${pos.y + pos.h - 7}" text-anchor="middle" font-size="8.5" font-weight="700" fill="#ffffff">!</text>` : ""}
						</g>
					`;
				}

				return `
					<g class="itr-node-group ${isCancelled ? "is-cancelled" : ""}" data-nid="${this._esc(n.node_id)}" data-restricted="${n.is_restricted ? "1" : "0"}">
						<title>${this._esc(n.doctype)}: ${this._esc(n.name)} (${this._esc(statusTheme.label)})${amountText ? " — " + this._esc(amountText) : ""}${this._esc(parentTooltip)}${incomplete ? " — " + this._esc(comp.message) : ""}</title>
						<defs><clipPath id="${clipId}"><rect x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="10" /></clipPath></defs>
						<rect class="itr-node-card" x="${pos.x}" y="${pos.y}" width="${pos.w}" height="${pos.h}" rx="10" fill="${cardFill}" stroke="${borderStroke}" stroke-width="${borderWidth}" ${dash} />
						<rect x="${pos.x}" y="${pos.y}" width="5.5" height="${pos.h}" fill="${accent}" clip-path="url(#${clipId})" />
						<text x="${pos.x + 13}" y="${pos.y + 19}" font-size="10" font-weight="700" letter-spacing="0.02em" fill="var(--text-muted, #64748b)">${this._esc(this._truncate(n.doctype, 21))}</text>
						${topRightSvg}
						${
							n.is_restricted
								? `<text x="${pos.x + 13}" y="${pos.y + 40}" font-size="12" font-weight="700" fill="${idColor}">${this._esc(this._truncate(n.name, 24))}</text>`
								: `<g class="itr-svg-open-doc" data-doctype="${this._esc(n.doctype)}" data-name="${this._esc(n.name)}">
									<title>${__("Open {0} {1}", [n.doctype, n.name])}</title>
									<rect x="${pos.x + 9}" y="${pos.y + 26}" width="${pos.w - 18}" height="20" rx="4" fill="transparent" />
									<text x="${pos.x + 13}" y="${pos.y + 40}" font-size="12" font-weight="700" fill="${idColor}" ${titleDecoration}>${this._esc(this._truncate(n.name, 24))} ↗</text>
								</g>`
						}
						<rect x="${pos.x + 13}" y="${pos.y + 50}" width="${pillW}" height="19" rx="9.5" fill="${statusTheme.bg}" stroke="${statusTheme.border}" stroke-width="0.9" />
						<text x="${pos.x + 21}" y="${pos.y + 63}" font-size="10" font-weight="700" fill="${statusTheme.text}">${this._esc(statusText)}</text>
						${amountText ? `<text x="${pos.x + pos.w - 12}" y="${pos.y + 63.5}" text-anchor="end" font-size="11.5" font-weight="700" fill="var(--text-color, #0f172a)">${this._esc(amountText)}</text>` : ""}
						<line x1="${pos.x + 13}" y1="${pos.y + 78}" x2="${pos.x + pos.w - 12}" y2="${pos.y + 78}" stroke="var(--border-color, #e2e8f0)" stroke-width="0.8" />
						${
							parentLineText
								? `<text x="${pos.x + 13}" y="${pos.y + 92}" font-size="9.5" font-weight="600" fill="var(--text-color, #334155)">${this._esc(this._truncate(parentLineText, 30))}</text>
								   <text x="${pos.x + 13}" y="${pos.y + 106}" font-size="9.5" fill="var(--text-muted, #64748b)">${this._esc(this._truncate(footerParts, 31))}</text>`
								: `<text x="${pos.x + 13}" y="${pos.y + 99}" font-size="9.5" fill="var(--text-muted, #64748b)">${this._esc(this._truncate(footerParts, 31))}</text>`
						}
						${incomplete ? `<circle cx="${pos.x + pos.w - 14}" cy="${pos.y + pos.h - 14}" r="7.5" fill="#e86c13"><title>${this._esc(comp.message || __("History Incomplete"))}</title></circle><text x="${pos.x + pos.w - 14}" y="${pos.y + pos.h - 10.5}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#ffffff">!</text>` : ""}
					</g>
				`;
			})
			.join("");

		const hiddenCancelledCount = !this.state.show_cancelled
			? allNodes.filter((n) => n.docstatus === 2 && !n.is_start).length
			: 0;
		const minimizedCount = Object.keys(collapsedMap).filter((k) => collapsedMap[k]).length;
		const hasColWindowToggle = allSortedStages.length > maxDefaultCols;
		const isAllColsVisible = sortedStages.length === allSortedStages.length;

		$container.html(`
			<div class="itr-graph-legend">
				<span class="itr-legend-item"><span class="itr-legend-line"></span> ${__("Flow")}</span>
				<span class="itr-legend-item"><span class="itr-legend-line is-skip"></span> ${__("Skip Link")}</span>
				<span class="itr-legend-item"><span class="itr-legend-line is-amendment"></span> ${__("Amendment")}</span>
				<span class="itr-legend-item"><span class="itr-legend-line is-return"></span> ${__("Return / Note")}</span>
				<span style="color:var(--border-color, #e2e2e2);">|</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-start"></span> ${__("Start")}</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-submitted"></span> ${__("Submitted")}</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-draft"></span> ${__("Draft")}</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-cancelled"></span> ${__("Cancelled")}</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-return"></span> ${__("Return")}</span>
				<span class="itr-legend-item"><span class="itr-legend-swatch is-incomplete"></span> ${__("Incomplete")}</span>
				<span style="margin-left:auto; display:inline-flex; gap:6px; align-items:center; flex-wrap:wrap;">
					${hiddenCancelledCount ? `<span class="itr-badge itr-badge-neutral">${__("{0} cancelled hidden", [hiddenCancelledCount])}</span>` : ""}
					${hasColWindowToggle ? `<button class="btn btn-default btn-xs" id="itr-toggle-col-window">${isAllColsVisible ? __("Focus 5 Cols") : __("Show All ({0} cols)", [allSortedStages.length])}</button>` : ""}
					${minimizedCount ? `<button class="btn btn-default btn-xs" id="itr-expand-all-cards">${__("Expand All ({0})", [minimizedCount])}</button>` : ""}
				</span>
			</div>
			<div class="itr-graph-shell">
				<div class="itr-zoom-controls">
					<button class="btn btn-default btn-xs" id="itr-zoom-out" title="${__("Zoom Out")}">&minus;</button>
					<button class="btn btn-default btn-xs itr-zoom-readout" id="itr-zoom-reset" title="${__("Reset to 100%")}">100%</button>
					<button class="btn btn-default btn-xs" id="itr-zoom-in" title="${__("Zoom In")}">+</button>
					<button class="btn btn-default btn-xs" id="itr-zoom-fit" title="${__("Fit to View")}">${__("Fit")}</button>
					<button class="btn btn-default btn-xs" id="itr-zoom-fullscreen" title="${this.state.graph_fullscreen ? __("Exit Fullscreen (Esc)") : __("Fullscreen")}">${this.state.graph_fullscreen ? "&#x2715;" : "&#x26F6;"}</button>
				</div>
				<div class="itr-graph-wrap" id="itr-graph-wrap">
					<div class="itr-graph-sizer" id="itr-graph-sizer">
						<div class="itr-graph-stage" id="itr-graph-stage">
							<svg class="itr-graph-svg" width="${svgW}" height="${svgH}" viewBox="0 0 ${svgW} ${svgH}">
								<defs>
									<marker id="itr-arrow-flow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
										<path d="M 0 1 L 10 5 L 0 9 z" fill="#7c7c7c"></path>
									</marker>
									<marker id="itr-arrow-skip" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
										<path d="M 0 1 L 10 5 L 0 9 z" fill="#c7c7c7"></path>
									</marker>
									<marker id="itr-arrow-amendment" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
										<path d="M 0 1 L 10 5 L 0 9 z" fill="#e03434"></path>
									</marker>
									<marker id="itr-arrow-return" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
										<path d="M 0 1 L 10 5 L 0 9 z" fill="#8e49ca"></path>
									</marker>
									<marker id="itr-arrow-active" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
										<path d="M 0 1 L 10 5 L 0 9 z" fill="#171717"></path>
									</marker>
								</defs>
								${stageHeadersSvg}
								${colExpandBtnsSvg.join("")}
								${edgesSvg}
								${nodesSvg}
							</svg>
						</div>
					</div>
				</div>
			</div>
			<div class="text-muted" style="font-size:11.5px; margin-top:6px;">
				${__("Drag to pan, Ctrl+scroll to zoom, hover a document to trace its branch, click a name (↗) to open it, or click a card to filter the timeline.")}
			</div>
		`);

		// Apply fit-to-view on initial load / density change, or restore current pan/zoom
		if (this.state.graph_auto_fit) {
			requestAnimationFrame(() => this._fit_graph_to_viewport());
		} else {
			this._apply_graph_transform();
		}

		// Zoom / Fit / Fullscreen controls (#7)
		$container.find("#itr-zoom-in").on("click", () => this._zoom_graph_at((this.state.graph_zoom || 1) + 0.15));
		$container.find("#itr-zoom-out").on("click", () => this._zoom_graph_at((this.state.graph_zoom || 1) - 0.15));
		$container.find("#itr-zoom-reset").on("click", () => {
			this.state.graph_zoom = 1;
			this.state.graph_auto_fit = false;
			this._apply_graph_transform();
			const wrapEl = this.$main.find("#itr-graph-wrap")[0];
			if (wrapEl) {
				wrapEl.scrollLeft = 0;
				wrapEl.scrollTop = 0;
			}
		});
		$container.find("#itr-zoom-fit").on("click", () => this._fit_graph_to_viewport());
		$container.find("#itr-zoom-fullscreen").on("click", () => this._set_graph_fullscreen(!this.state.graph_fullscreen));

		// Drag-to-pan (native scrollLeft/scrollTop so scrollbars stay in sync!)
		const $wrap = $container.find("#itr-graph-wrap");
		const wrapEl = $wrap[0];
		let isDragging = false;
		let didPan = false;
		let startX = 0;
		let startY = 0;
		let origScrollLeft = 0;
		let origScrollTop = 0;

		$wrap.on("pointerdown", (e) => {
			if (e.button !== 0 || $(e.target).closest(".itr-zoom-controls, .itr-svg-open-doc, .itr-svg-cmt-pill, .itr-svg-collapse-btn, .itr-svg-col-btn").length) return;
			isDragging = true;
			didPan = false;
			startX = e.clientX;
			startY = e.clientY;
			origScrollLeft = wrapEl ? wrapEl.scrollLeft : 0;
			origScrollTop = wrapEl ? wrapEl.scrollTop : 0;
			$wrap.addClass("is-panning");
		});
		$(window).off("pointermove.itrPan pointerup.itrPan")
			.on("pointermove.itrPan", (e) => {
				if (!isDragging || !wrapEl) return;
				const dx = e.clientX - startX;
				const dy = e.clientY - startY;
				if (Math.hypot(dx, dy) > 5) didPan = true;
				if (didPan) {
					wrapEl.scrollLeft = origScrollLeft - dx;
					wrapEl.scrollTop = origScrollTop - dy;
					this.state.graph_auto_fit = false;
				}
			})
			.on("pointerup.itrPan", () => {
				if (!isDragging) return;
				isDragging = false;
				$wrap.removeClass("is-panning");
				if (didPan) {
					setTimeout(() => {
						didPan = false;
					}, 30);
				}
			});

		$wrap.on("wheel", (e) => {
			const ev = e.originalEvent || e;
			if (!ev.ctrlKey && !ev.metaKey && !this.state.graph_fullscreen) return;
			ev.preventDefault();
			const rect = $wrap[0].getBoundingClientRect();
			const px = ev.clientX - rect.left;
			const py = ev.clientY - rect.top;
			const delta = ev.deltaY < 0 ? 0.12 : -0.12;
			this._zoom_graph_at((this.state.graph_zoom || 1) + delta, px, py);
		});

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
			if (isDragging) return;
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
				$el.find("path").attr("marker-end", onBranch ? "url(#itr-arrow-active)" : $el.attr("data-marker") || "url(#itr-arrow-flow)");
			});
		});

		// Store original marker-end on each edge so mouseleave restores the exact colored arrowhead
		$container.find(".itr-edge-group").each((_, el) => {
			const $el = $(el);
			$el.attr("data-marker", $el.find("path").attr("marker-end") || "url(#itr-arrow-flow)");
		});

		$container.find(".itr-graph-svg").on("mouseleave", () => {
			$container.find(".itr-node-group").removeClass("is-dimmed");
			$container.find(".itr-edge-group").each((_, el) => {
				const $el = $(el);
				$el.removeClass("is-dimmed is-highlighted");
				$el.find("path").attr("marker-end", $el.attr("data-marker") || "url(#itr-arrow-flow)");
			});
		});

		$container.find(".itr-svg-open-doc").on("click", (e) => {
			if (didPan) return;
			e.stopPropagation();
			const $el = $(e.currentTarget);
			this._open_document($el.attr("data-doctype"), $el.attr("data-name"));
		});

		$container.find(".itr-svg-cmt-pill").on("click", (e) => {
			if (didPan) return;
			e.stopPropagation();
			const nid = $(e.currentTarget).attr("data-nid");
			const sameToggle = this.state.selected_node_id === nid && this.state.filters.event_type === "Comment";
			this.state.selected_node_id = nid;
			this.state.filters.event_type = sameToggle ? "" : "Comment";
			this.$main.find("#itr-flt-type").val(this.state.filters.event_type);
			this._reload_events_only();
		});

		$container.find(".itr-svg-collapse-btn").on("click", (e) => {
			if (didPan) return;
			e.stopPropagation();
			const nid = $(e.currentTarget).attr("data-nid");
			if (!nid) return;
			if (!this.state.collapsed_nodes) this.state.collapsed_nodes = {};
			if (this.state.collapsed_nodes[nid]) {
				delete this.state.collapsed_nodes[nid];
			} else {
				this.state.collapsed_nodes[nid] = true;
			}
			this.state.graph_auto_fit = false;
			this._render_graph_or_table();
		});

		$container.find(".itr-svg-col-btn").on("click", (e) => {
			if (didPan) return;
			e.stopPropagation();
			const side = $(e.currentTarget).attr("data-side");
			if (side === "left") {
				this.state.col_window_start = e.shiftKey ? 0 : Math.max(0, wStart - 1);
			} else if (side === "right") {
				this.state.col_window_end = e.shiftKey ? allSortedStages.length - 1 : Math.min(allSortedStages.length - 1, wEnd + 1);
			}
			this.state.graph_auto_fit = true;
			this._render_graph_or_table();
		});

		$container.find("#itr-toggle-col-window").on("click", () => {
			if (isAllColsVisible) {
				this.state.col_window_start = null;
				this.state.col_window_end = null;
			} else {
				this.state.col_window_start = 0;
				this.state.col_window_end = Math.max(0, allSortedStages.length - 1);
			}
			this.state.graph_auto_fit = true;
			this._render_graph_or_table();
		});

		$container.find("#itr-expand-all-cards").on("click", () => {
			this.state.collapsed_nodes = {};
			this.state.graph_auto_fit = false;
			this._render_graph_or_table();
		});

		$container.find(".itr-node-group").on("click", (e) => {
			if (didPan) return;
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
