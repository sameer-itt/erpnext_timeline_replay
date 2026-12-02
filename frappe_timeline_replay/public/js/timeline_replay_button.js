/* Interactive Timeline Replay - Form Action Registration */
(function () {
	function register_replay_action(doctype) {
		if (!doctype || !frappe.ui || !frappe.ui.form) return;
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				if (frm.is_new()) return;
				const can_read = frm.perm && frm.perm[0] && frm.perm[0].read;
				if (!can_read) return;

				frm.add_custom_button(__("Replay Journey"), function () {
					frappe.set_route("timeline-replay", frm.doctype, frm.docname);
				});
			},
		});
	}

	function init_replay_buttons() {
		const doctypes = (frappe.boot && frappe.boot.timeline_replay_doctypes) || [];
		doctypes.forEach(register_replay_action);
	}

	if (window.frappe && frappe.boot) {
		init_replay_buttons();
	} else {
		$(document).on("startup", init_replay_buttons);
	}
})();
