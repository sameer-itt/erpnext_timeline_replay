# Copyright (c) 2026, Custom and contributors
# For license information, please see license.txt

import frappe

from frappe_timeline_replay.services.config_service import get_replay_action_doctypes


def extend_bootinfo(bootinfo):
	"""Expose configured Replay Journey DocTypes to Desk."""
	try:
		bootinfo.timeline_replay_doctypes = get_replay_action_doctypes()
	except Exception:
		bootinfo.timeline_replay_doctypes = []
