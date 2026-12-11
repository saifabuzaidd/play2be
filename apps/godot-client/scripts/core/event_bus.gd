extends Node
## EventBus (autoload): decoupled, game-wide signals.
## Systems emit here instead of reaching into each other's nodes. Gameplay evaluation stays inside
## QuestManager + objective handlers; this bus only carries cross-system notifications that the
## HUD, the QuestStoryHub, AudioManager (event-driven SFX) and analytics react to.

# ---- connectivity / delivery --------------------------------------------------------------------
## Connection to the teacher backend changed. state: "online" | "offline" | "syncing".
signal connection_state_changed(state: String)
## A quest document (already validated) is ready to be staged. source: "active" | "assigned" | "sample" | "cache" | "bundled" | "chain" | "campaign" | "hub".
signal quest_payload_ready(quest: Dictionary, source: String)
## No playable quest is available right now (waiting for the teacher, or locked by prerequisites).
signal quest_unavailable(reason: String)
signal quest_started(quest_id: String)
signal quest_finished(quest_id: String, success: bool)
## Short on-screen feedback. kind: "info" | "success" | "warning" | "hint" | "error".
signal toast_requested(text: String, kind: String)
## Skill points gained on quest completion: {engineering, logic, creativity, mathematics, planning}.
signal skills_gained(gains: Dictionary)
## Telemetry flush finished (accepted = events acknowledged by the backend).
signal telemetry_flushed(accepted: int)
signal graphics_preset_changed(preset: String)

# ---- quest plugin lifecycle (emitted by QuestManager / QuestStoryHub) ----------------------------
## The student picked a quest in the hub. source: "teacher" | "campaign" | "replay".
signal quest_selected(quest_id: String, source: String)
signal objective_progressed(quest_id: String, objective_id: String, current: int, required: int)
signal objective_completed(quest_id: String, objective_id: String, index: int)
## A wrong action was detected by a handler / misconception map. kind e.g. "wrong_zone", "sequence_wrong_order".
signal wrong_action_triggered(kind: String, details: Dictionary)
## A hint was shown. source: "timer" | "request" | "socratic" | "misconception".
signal hint_triggered(text: String, source: String)
signal quest_completed(quest_id: String, summary: Dictionary)

# ---- world interaction (emitted by Player / VoxelManager / QuestManager) -------------------------
## The player walked one stride (~1.6 m) on the ground.
signal player_stepped(position: Vector3)
## action: "mined" | "harvested" | "placed" | "crafted" | "sign_read" | "activated".
signal item_interacted(action: String, item_id: String, position: Vector3)
## The 3D waypoint beacon moved to a new target (or was hidden).
signal waypoint_moved(position: Vector3, visible: bool)

# ---- UI / profile ---------------------------------------------------------------------------------
## Generic UI cue for buttons / panels: "click" | "open" | "close" | "travel" | "quest_start".
signal ui_sound_requested(cue: String)
## The active student profile changed (class join, guest mode, switch student).
signal student_changed(profile: Dictionary)
## Ask the main level to open the QuestStoryHub on a tab ("teacher" | "story").
signal hub_requested(tab: String)
## Ask the main level to open the ClassJoinOverlay ("👤 تبديل الطالب").
signal join_requested()
signal world_loaded(world_id: String)
signal ui_state_changed(state_name: String)
