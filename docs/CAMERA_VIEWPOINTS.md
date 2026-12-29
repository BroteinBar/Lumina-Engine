# Explicit Camera Space: `viewpoint`

`space: viewpoint` lets a choreography specify an explicit camera position (`eye`) and look target (`aim`) as world-space `[x, y, z]` vectors, with optional `eye_slot` and `aim_slot` actor/formation anchors to offset each endpoint independently from live actor positions.

All existing camera spaces (`neutral_25d`, `midpoint`, `caster_relative`, `world`) are preserved unchanged.

---

## Schema Fields

| Field | Type | Required | Description |
|---|---|---|---|
| `space` | `"viewpoint"` | Yes | Selects explicit viewpoint evaluation. |
| `eye` | `[x, y, z]` (finite floats) | Yes | Camera position in world space, or offset added to `eye_slot`'s live world position. |
| `aim` | `[x, y, z]` (finite floats) | Yes | Look target in world space, or offset added to `aim_slot`'s live world position. |
| `eye_slot` | `caster` \| `target` \| `left_N` \| `right_N` | No | Optional actor/formation slot whose live 3D world position is added to `eye`. |
| `aim_slot` | `caster` \| `target` \| `left_N` \| `right_N` | No | Optional actor/formation slot whose live 3D world position is added to `aim`. |
| `fov` | float (`1..179`) | No | Vertical FOV in degrees (inherited if omitted). |
| `roll_deg` | float | No | Camera Dutch roll in degrees. |
| `z_flatten` | float | No | Depth flattening factor. |
| `blend_ticks` | int (`>= 0`) | No | Blend duration from previous live camera state (`0` = instant). |
| `ease` | `linear` \| `ease_in` \| `ease_out` \| `ease_in_out` \| `step` | No | Blend curve. |
| `cut` | bool | No | `true` forces a hard cut regardless of `blend_ticks`. |

---

## Behavior Notes

- **Other places than the front pair:** between two fighters of opposite teams, `eye` and `aim` belong to the line from caster to target, seen from the left team; see "From any place to any other" in the choreography schema.
- **Independent slot offsets:** `eye_slot` and `aim_slot` resolve independently against `ctx["caster"]`, `ctx["target"]`, or `ctx["slots"][slot_name]`. For example, `eye_slot: caster` + `aim_slot: target` places an over-the-shoulder camera behind the caster aiming at the target, tracking both actors live as they move.
- **No stale slot inheritance:** Each new `space: viewpoint` entry clears any unmentioned `eye_slot` / `aim_slot` from earlier entries, so switching from a slot-anchored shot to a world-space `viewpoint` does not inherit old anchors. Switching away from `viewpoint` clears `eye`, `aim`, `eye_slot`, and `aim_slot`.
- **Blending, cuts, and seek:** Evaluation is a pure function of `(tick, ctx)`. Blends interpolate `pos`, `look`, `fov`, `roll`, and `z_flatten` continuously against the previous entry's live state; `cut: true` or `blend_ticks: 0` snaps immediately; `seek_tick()` reproduces identical states in any order.
- **Degenerate vector safety:**
  - Schema validation (`lumina_compiler.schemas.validate_choreography`) rejects non-finite coordinates, missing `eye`/`aim`, invalid slot names, and coincident `eye == aim` when `eye_slot == aim_slot`.
  - At runtime, if `pos` and `look` coincide (`distance_squared < 1e-8`), `LuminaCameraRig` falls back to looking along `-Z`; if `look - pos` is parallel to `Vector3.UP`, `apply()` falls back to `Vector3.FORWARD` as the up vector so `Basis.looking_at` never produces NaNs.

---

## Example Choreography Track

```yaml
tracks:
  camera:
    - {t: 0,  space: neutral_25d, distance: 8.0, height: 1.15, fov: 24}
    - {t: 12, space: viewpoint, eye: [0.0, 2.2, 5.5], aim: [0.0, 1.1, 0.0], fov: 30, blend_ticks: 10, ease: ease_in_out}
    - {t: 28, space: viewpoint, eye_slot: caster, eye: [-1.1, 1.5, 2.2], aim_slot: target, aim: [0.0, 1.2, 0.0], cut: true, fov: 26}
    - {t: 52, space: neutral_25d, distance: 8.0, height: 1.15, fov: 24, blend_ticks: 14, ease: ease_out}
```

---

## Verification Commands

```bash
# Python schema validation suite
.venv/bin/python -m pytest -q tests/test_viewpoint.py tests/test_choreography_schema.py

# In the engine, without a display
$REDOT --headless --audio-driver Dummy --path project --script res://tests/viewpoint_check.gd -- --report "$PWD/viewpoint_check.json"
```

## Eight-actor review

Run [the cinematic ultimate](../project/samples/choreography/cinematic_ultimate_4v4.yaml)
through the same host as the original AoE example. Review ticks 28 and 48
for the low tracking shot, 64 for the reverse across the attacker, 82 and
95 for the overhead sigils and 160 for the restored formation view.
The attacking slot is left_1, while the sample's caster role resolves to
left_0. Choose the specific slot when these differ. The shot changes also
expose background edges and other actors that can obscure the foreground.
Test each formation separately. For overlapping fighters, see the foreground option below.

The sample adds braking, weight transfer and recovery keys around existing
clips. They are fixed-tick animation cues. A future combo system needs to
resolve contact and recovery markers per actor style, then schedule camera
cuts, effects, reactions and repositioning against those resolved times.
Validate overlap and duration before playback. Check seeking across every
cut, hitstop and interruption. A camera should follow the resolved pose
without changing movement or hit timing.

## Clearing the foreground

Set `clear_foreground: true` on a camera entry or marker-relative
camera cue for a duel shot. The stage protects the caster and target
roles, even when an eye or aim is anchored to a different slot. A
closer bystander covering more than 4% of either projected body box
fades over three ticks. Explicitly set the flag to false when returning
to the wide shot. The option follows normal sticky camera settings.
It does not test scenery, effects, weapons or secondary targets. Check
the actual caster role before using it in a multi-actor action.

### Isolating both fighters

Use `isolate_duel: true` on a directed camera cue to fade every other
fighter and its contact shadow over three ticks. This takes precedence
over `clear_foreground`. All actors keep simulating. Set
`isolate_duel: false` explicitly on the wide return cue because the option
is sticky. See the marker combo sample for a transition through paired
viewpoints. Use selective foreground clearing for group attacks where
the other actors still need to be seen. Effects remain independent.

### Keeping a raised blade in frame

Set `frame_blade: true` on a camera cue to widen the authored field of view
when the caster's blade base or tip approaches the frame edge. The marker
combo enables this during the aerial wind-up and clears it on the impact
cut. Like other sticky camera settings, it stays active until cleared.

The fit uses the viewport aspect ratio after camera shake and roll. It aims
for a 5% margin, adds at most 16 degrees and ignores sockets inside the near
plane or behind the camera. It does not track the trail or the other fighters.
Free and character cameras retain their own lenses. Inspect the transition
in motion because a fast blade can change the field of view between ticks.

### Framing large actors

```yaml
camera:
  - {t: 0, space: world, pos: [0, 2.8, 8], look_at: [0, 1.1, 0], fov: 20, frame_actor: caster}
```

Use `frame_actor` on a camera key or marker-relative camera cue. Choose
`caster`, `target`, or a slot such as `right_0`. Omission on the next key ends
the request. After camera motion, the runtime projects the subject's live
skeleton joints and, for a creature with `rest_height`, the scaled bottom and
top of its standing height including hover clearance. Combining with
`frame_blade: true` also includes the caster's blade endpoints.

The framing pass aims for a 5% screen margin and widens by at most 16 degrees
above the authored field of view. It leaves the aim point unchanged. It skips
points behind the near plane and does not run in free or character camera mode.
Check silhouettes, equipment, other actors and aspect ratios visually. An
off-axis subject, a wide shoulder plate or fast movement can exceed these bounds.
