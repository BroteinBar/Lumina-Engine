# Interrupts: when a move does not get to finish

Lumina was built for turn-based battles, where the outcome is known before anything plays. It can also be told in the middle of a move
that somebody was hit. The move stops there, what it had not done yet never happens, and the body eases out of the swing. That is the
piece a fighting or action game needs first. No finished game uses it yet; `project/tests/interrupt_check.gd` shows and tests all of this.

## Making a move that can be stopped

Say so on the move:

```yaml
tracks:
  moves:
    - stage_id: cut
      actor: left_0
      move: blade_horizontal_slash
      style: light_quick
      t: 6
      interruptible: true
      hit: {at: contact, id: cut, hit_index: 1, target_reaction: hit_light}
```

Without the flag a move always finishes. It works on entries of the `moves` track; clips placed by hand under `clips` have no such window.

## Stopping it while the game runs

```gdscript
stage.hit_frame.connect(_on_hit)                        # a blow lands now: this is where your game takes damage off
stage.play_choreography(strike, {"caster": "left_0", "target": "right_0"})

# in your own rules, when the other player's blow connects first
stage.trigger_target_reaction(&"left_0", &"hit_light")
```

| You send | A move that can be stopped |
|---|---|
| `hit_light`, `hit_heavy`, `knockdown`, `ko` | stops |
| `guard`, `evade` | goes on |

- Stopped **before** contact, its `hit_frame` never comes, nor its later effects, sounds and camera cues.
- Stopped **after** contact, the hit that landed stays. Effects already in the air finish.
- Two hits on the same tick both count: a trade.
- The striker blends out of the swing in `recovery_ticks` (6 by default, `stage.configure_idle`); 0 switches at once.
- A follow-up (`after: cut`) still comes, unless it says `cancel_with_parent: true`.

The same can be written into the timeline as a `hit_frame` event on the striker, if you know beforehand that it will happen. Only that
form survives `seek_tick`: a jump plays the timeline again and knows nothing of what your game called in between.

## What a fighting game still has to bring

Your game owns these, and always will: input, health, hit boxes, who wins an exchange. `resolve_anchor` gives you the place of a blade
tip or a chest at the present tick if you want to measure reach; Lumina checks no collisions.

These are gaps in Lumina, in the order in which we would close them:

1. **One play at a time.** A stage plays one choreography. Starting another one puts both fighters back in their places and in their
   idles: in the test the one who had just been hit jumps 0.45 m. An answer therefore looks right only after the recoil is over, or
   where you cut the camera. Two players who attack independently need moves that can be added to a running play. That is not there yet.
2. **No cancel into another move.** A stopped move goes to idle. Going from a light cut straight into a heavy one on a button press needs
   the first gap closed as well.
3. **No walking about under the player's control.** Fighters stand in formation places and move with their moves.
4. **No rollback.** The simulation runs in fixed ticks, 60 a second, and the same play gives the same frames, but what the game called
   while it ran is not recorded, so a tick with live interrupts cannot be returned to.

If you want to take one of these on, start at `_interrupt` and `play_choreography` in `project/addons/lumina/stage/lumina_stage.gd`, and
extend `interrupt_check.gd` first.
