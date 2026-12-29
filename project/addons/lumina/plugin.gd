# SPDX-License-Identifier: MPL-2.0
@tool
extends EditorPlugin
## Lumina editor plugin.
##
## The runtime itself is plain GDScript classes (`class_name` globals) and needs no editor
## integration; the plugin only lets the addon be switched on in the project settings.
## The stage is a scene to instance: res://addons/lumina/stage/lumina_stage.tscn


func _get_plugin_name() -> String:
	return "Lumina"
