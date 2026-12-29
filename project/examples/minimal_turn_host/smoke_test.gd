# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## — headless smoke test for the minimal host example. Runs a full three-turn mock
## battle on MockBattleHost with manual (deterministic) stepping and verifies the host rules:
## HP accounting, KO at zero HP, a declared winner and the expected hit count. Any engine
## error shows up as SCRIPT ERROR / push_error output; this script also exits non-zero on a
## failed assertion so CI can gate on it.
##
## Usage (from the repo root):
##   redot --headless --path project --script res://examples/minimal_turn_host/smoke_test.gd

var failures := PackedStringArray()


func _check(name: String, ok: bool, detail := "") -> void:
	if ok:
		print("PASS  ", name, "  ", detail)
	else:
		failures.append(name + ("  " + detail if detail != "" else ""))
		print("FAIL  ", name, "  ", detail)


func _init() -> void:
	var host = load("res://examples/minimal_turn_host/mock_battle_host.tscn").instantiate()
	host.manual_stepping = true
	root.add_child(host)
	# _ready() is a coroutine (it waits one frame for the stage build); let it finish.
	for i in 4:
		await process_frame
	_check("battle_started", host.stage != null and host.hp.size() == 2 and host.playing,
		"hp=%s turn=%d" % [str(host.hp), host.turn_index])
	var ticks := 0
	while not host.finished and ticks < 3000:
		host.stage.step_tick(1)
		ticks += 1
		if ticks % 120 == 0:
			await process_frame
	_check("battle_finished", host.finished, "ticks=%d" % ticks)
	# three turns: two full attacker turns plus the killing turn (turn_index stays 2 on a KO)
	_check("three_turns_played", host.turn_index == 2, "turn_index=%d" % host.turn_index)
	_check("ko_at_zero_hp", host.hp["left_0"] > 0 and host.hp["right_0"] <= 0, str(host.hp))
	_check("winner_declared", host.winner == "left_0", host.winner)
	# turn 1: 2 hits, turn 2: 2 hits, turn 3: the killing blow only (battle ends at 0 HP)
	_check("hits_landed", host.hits_landed == 5, "hits=%d" % host.hits_landed)
	_check("stage_at_final_tick", host.stage.get_tick() > 0, "tick=%d" % host.stage.get_tick())
	print("smoke: %s (ticks=%d hp=%s winner=%s hits=%d)" % [
		"OK" if failures.is_empty() else "FAILED", ticks, str(host.hp), host.winner, host.hits_landed])
	quit(0 if failures.is_empty() else 1)