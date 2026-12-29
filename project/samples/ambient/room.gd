# SPDX-License-Identifier: MPL-2.0
extends Node3D
## Sample host for a seated lobby, inspect, reveal and offer. All geometry belongs to the host.
var stage: LuminaStage
var director := LuminaAmbientDirector.new()
var seats := {}
var barrels := []
var prop: MeshInstance3D
var counter: Node3D
var mode := "lobby"
var starts := []



func _part(mesh: PrimitiveMesh, color: String, pos: Vector3, parent: Node3D) -> MeshInstance3D:
	var mat := StandardMaterial3D.new()
	mat.albedo_color = Color(color)
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mesh.material = mat
	var node := MeshInstance3D.new()
	node.mesh = mesh
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(node)
	node.position = pos
	return node


func _box(pos: Vector3, size: Vector3, color: String, parent: Node3D) -> MeshInstance3D:
	var mesh := BoxMesh.new()
	mesh.size = size
	return _part(mesh,color,pos,parent)


func _room() -> void:
	_box(Vector3(0,1,-2.1),Vector3(18,7,.15),"583843",self)
	for i in range(-10,11):
		_box(Vector3(i*.57,-.042,0),Vector3(.563,.09,8),"905b45" if i%2 else "83533e",self)
	_box(Vector3(0,.45,-1.98),Vector3(18,.9,.16),"492d35",self)
	_box(Vector3(0,.94,-1.91),Vector3(18,.09,.2),"986045",self)
	for x in [-4.5,-2.25,0,2.25,4.5]:
		_box(Vector3(x,1,-1.88),Vector3(.18,5,.22),"372333",self)
	for x in [-3.375,-1.125,1.125,3.375]:
		_box(Vector3(x,1.88,-1.97),Vector3(1.42,1.69,.1),"342536",self)
		for row in 3:
			for col in 2:
				_box(Vector3(x-.327+col*.654,1.37+row*.51,-1.90),Vector3(.605,.466,.04),
					["e99055","ffc875","fff1bd"][row],self)
		_box(Vector3(x,1.05,-1.85),Vector3(1.61,.09,.22),"bf8050",self)
	for side in [-1,1]:
		var barrel := Node3D.new()
		add_child(barrel)
		barrels.append(barrel)
		barrel.position = Vector3(side*.75,0,-.08)
		for y in [0.0,.09,.46,.545]:
			var cylinder := CylinderMesh.new()
			cylinder.height = .54 if y == 0 else .045
			cylinder.top_radius = .32 if y == 0 else .328
			cylinder.bottom_radius = cylinder.top_radius
			_part(cylinder, "a8653c" if y == 0 else ("cc8750" if y > .5 else "362a39"),
				Vector3(0,.27 if y == 0 else y,0),barrel)
	counter = Node3D.new()
	add_child(counter)
	_box(Vector3(0,.36,.61),Vector3(4,.72,.42),"653c32",counter)
	_box(Vector3(0,.755,.61),Vector3(4.1,.07,.51),"c08352",counter)
	_box(Vector3(0,.63,.83),Vector3(4,.025,.02),"d69a54",counter)
	var gem := SphereMesh.new()
	gem.radius = .068
	gem.height = .18
	gem.radial_segments = 6
	gem.rings = 2
	prop = _part(gem,"52f7dc",Vector3.ZERO,self)
	var collar := CylinderMesh.new()
	collar.top_radius = .049
	collar.bottom_radius = .049
	collar.height = .025
	_part(collar,"ffbc45",Vector3(0,.065,0),prop)


func setup(a: String, b: String) -> bool:
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	add_child(stage)
	if RenderingServer.get_current_rendering_method() != "gl_compatibility":
		stage.set_quality_profile("balanced")
	if stage.spawn_actor(&"left_0",a) == null or stage.spawn_actor(&"right_0",b) == null:
		return false
	var cfg = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/room.json"))
	if not cfg is Dictionary or not director.configure(cfg):
		return false
	stage.ambient = director
	director.special_started.connect(func(id, action, at): starts.append([id,action,at]))
	_room()
	seats = {"west":Transform3D(Basis(Vector3.UP,.72),Vector3(-.69,.66,0)),
		"east":Transform3D(Basis(Vector3.UP,-.72),Vector3(.69,.66,0)),
		"display":Transform3D(Basis.IDENTITY,Vector3.ZERO),
		"offstage":Transform3D(Basis.IDENTITY,Vector3(-6,0,0))}
	return show_screen("lobby")


func show_screen(screen: String) -> bool:
	if screen not in ["lobby","inspect","reveal","offer"]:
		return false
	mode = screen
	director.release_prop(prop)
	prop.visible = false
	counter.visible = screen == "offer"
	var lobby := screen == "lobby"
	for barrel in barrels:
		barrel.visible = lobby
	stage.get_actor(&"left_0").visible = lobby
	if lobby:
		return director.place_at("left_0","west","sit",seats) and director.place_at("right_0","east","sit",seats)
	if not director.place_at("left_0","offstage","stand",seats) or not director.place_at("right_0","display","stand",seats):
		return false
	if screen == "offer":
		prop.show()
		if not director.hold_prop(prop,stage.get_actor(&"right_0"),"right",Transform3D(Basis.IDENTITY,Vector3(0,-.135,0))):
			return false
	return director.gesture("right_0", {"inspect":"nod","reveal":"raise_hand","offer":"present_palm"}[screen])


func step() -> void:
	stage.step_tick()
	var camera := stage.camera
	var focus := Vector3(0,.84,0)
	var distance := 4.7
	if mode != "lobby":
		distance = 3.1 if mode == "inspect" else 4.25
		focus = Vector3(.43 if mode == "inspect" else 0.0,1.23 if mode == "inspect" else .95,0)
	camera.position = focus + Vector3(0,.56,distance)
	camera.look_at(focus)
	camera.fov = 28.0
