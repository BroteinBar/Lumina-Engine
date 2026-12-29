# Around the blows: panels, status, sound, waves

What your game exchanges with a stage besides attacks. The game decides rules, targets, results and the order of waves; Lumina shows what was decided. Setting a stage up is in the
[host integration guide](sdk/HOST_INTEGRATION_GUIDE.md); stopping a move half way is in [Interrupts](INTERRUPTS.md).

Samples to run: [a boss and his helpers](../project/samples/choreography/boss_relay.yaml), several hit at once ([check](../project/tests/test_aoe_simultaneous.gd)), [panels](../project/tests/battle_panels_check.gd).

## Panel reservations

The game owns every Control, including icons, tooltips, health bars and counters.
After the camera updates, supply one measured panel size per slot, in priority order.
Include both status rows in that size. Pass visible HUD obstacles and the usable
screen rectangle in **camera viewport coordinates**. Transform all rectangles if the
game displays this viewport scaled or letterboxed inside another canvas.

```gdscript
var sizes := {}
for slot in panels:
    sizes[slot] = panels[slot].get_combined_minimum_size()
var boxes := stage.layout_panels(sizes, [turn_strip, skill_bar], safe_rect, 8.0)
for slot in panels:
    var panel: Control = panels[slot]
    panel.visible = boxes.has(slot)
    if panel.visible:
        panel.position = boxes[slot].position
        panel.size = boxes[slot].size
```

Use a free-positioned parent. A Container may override the placement. The layout
clamps horizontally and stacks upward above the head. It omits panels that cannot
fit. Keep full status details accessible through the roster or inspection UI.
This helper moves panels only. It does not change camera framing, detect mesh
occlusion or reserve space for hair. Use a larger gap for tall headwear.
For custom layouts, `ui_anchor(slot, "head")` returns position, world, ko and
actor_id, or an empty dictionary for hidden, missing or out-of-frustum actors.
Use actor_id to discard stale UI when the same slot gets a different occupant.

## Status and turn state

```gdscript
stage.sync_statuses(slot, [
    {"id":"weaken", "category":"debuff", "stacks":2},
    {"id":"ward", "category":"buff", "persistent":"shell", "priority":10}
])
stage.refresh_status(slot, "ward", {"turns_left":2})
stage.update_status_stacks(slot, "weaken", 3)
```

Use unique nonempty string IDs, category buff/debuff/neutral, positive integer
stacks and integer priority. The host supplies remaining turns and resolves
expiry. Sync replaces a whole slot atomically. apply_status replaces one entry,
refresh_status merges fields, remove_status deletes one and clear_statuses empties
the slot. get_statuses returns a copy for UI. status_visuals(slot, limit) selects
up to two persistent effect descriptors by default, highest priority first with
ID tie breaks. The stage renders up to two registered scenes, skipping unknown scene IDs before applying the cap.
Unillustrated statuses remain available to UI. Reapply authoritative snapshots
after reconnect or historical seek. Actor removal clears all entries.

Pass `{"preserve_ko":true}` to play_choreography on subsequent turns to retain
fallen actors at their current offset. Seeking reconstructs the start-of-play
snapshot. Call revive_actor before the next play to reset to idle. This is an
immediate transition. The host must supply valid living casters and reissue
external commands when rebuilding history. Default playback resets for previews.

## Audio

Listen to sfx_cue for one-shots. Reconcile active_audio_loops() after stepping,
stopping, actor changes and seeking. Key voices by slot and cue. Each record
includes chest position, start_tick, end_tick and elapsed_ticks. Divide elapsed
ticks by 60 for source seconds and wrap within the chosen audio asset. Stop
absent voices. The game supplies playback, mixing, pitch and pause policy.
See [choreography](../project/samples/choreography/SCHEMA.md) for timing.

Regression scripts are [battle panels](../project/tests/battle_panels_check.gd)
and [audio cues](../project/tests/test_sfx_cue.gd). The latter takes seed_san,
anime_sword_1h, the motions directory and combo_3hit_1h.yaml as external inputs.

## Persistent scenes and waves

Register a reusable PackedScene with a Node3D root before applying statuses.

```gdscript
stage.register_status_visual("shell", load("res://samples/status_ring.tscn"))
stage.apply_status("left_0", {"id":"ward", "persistent":"shell", "anchor":"chest"})
var replaced := stage.replace_wave(["right_0", "right_1"], {"right_0": boss_bundle}, 18)
```

The ring is a diagnostic asset. A scene's root position is a world-space offset
from chest (default), head or root. Put animated transforms on child nodes.
Optional configure_status(entry) receives a copy on reconciliation. Optional
sample_status(tick) receives the action clock, which restarts at each play.
KO hides the nodes. Removing, replacing or suppressing an effect detaches it.
The host re-sends status snapshots after historical seeks.

replace_wave takes outgoing slots, incoming slot-to-bundle paths and a nonnegative
entrance duration. It prepares all new default skins before stopping the current
action and releasing old actors. A failed preparation keeps the old roster.
Choose the formation separately. Allow the entrance ticks to run before playing
another action. Survivors retain statuses. Use preserve_ko for continuity.
The default entrance moves 1.6 world units inward with a shallow arc.

## From your server's events to a stage

A turn-based game usually has a list of events by the time anything plays. This division has worked:

| Event | What the game does with it |
|---|---|
| wave, skill, damage, damage over time, death, revival, healing, end | choose slots, play the skill, replace the wave, clear the stage at the end |
| status gained, lost or stacked | `sync_statuses`; counters and icons are the game's own |
| blocked, resisted, evaded | a cue on that fighter; an evade can start the `evade` reaction without damage |
| whose turn, counters, follow-ups | the game's own display; the skill that answers is played as a skill |

`stage.get_hits()` says before a skill plays which hits it has, on which tick, and what share of the damage each deals. Take the number off when `hit_frame` arrives, not before.
Clear a fallen fighter's statuses yourself, and send a full snapshot after every jump in time.
