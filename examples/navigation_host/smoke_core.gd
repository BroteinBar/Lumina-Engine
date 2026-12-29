# SPDX-License-Identifier: MPL-2.0
extends SceneTree

func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var probe := preload("res://navigation.gd").new()
	root.add_child(probe)
	var cfg = JSON.parse_string(FileAccess.get_file_as_string("res://navigation.json"))
	var ok := await probe.run(cfg.paths,cfg.opts,cfg.combo,3,false)
	var report := {"ok":ok,"phase":probe.phase,"nodes":probe.counts,"hits":probe.hits,"audio":probe.audio}
	print(JSON.stringify(report))
	var args := OS.get_cmdline_user_args()
	if args.has("--report"):
		var file := FileAccess.open(args[args.find("--report")+1],FileAccess.WRITE)
		file.store_string(JSON.stringify(report))
		file.close()
	quit(0 if ok else 1)
