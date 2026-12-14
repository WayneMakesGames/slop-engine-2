extends Node2D
## JSON-driven cutscene Director for the Bubblegum-16 Godot 4 stage.
##
## Usage:
##   godot --path godot_stage -- --script-json res://stage_script.json
##   godot --path godot_stage --write-movie out.avi --fixed-fps 30 -- --script-json script.json
##
## Real engine nodes: Camera2D (zoom/pan/impact shake), CanvasModulate +
## PointLight2D per-biome lighting, CPUParticles2D (accretion disk swirl,
## polar jets, bubbles, rain/fog, sparks/embers), Sprite2D actors, props,
## cosmic bodies with parent_id orbits, and a CanvasLayer PMD dialogue HUD.

const PA := preload("res://PixelArt.gd")
const StageAssets := preload("res://StageAssets.gd")
const StageHudScript := preload("res://StageHud.gd")
const GroundScript := preload("res://Ground.gd")
const SubjectScript := preload("res://Subject.gd")

const DIR8 := ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

const DEFAULT_SCRIPT := "res://stage_script.json"
# Hard stage rules: every positioned item defaults to (135,185) and is clamped
# into x 24..246, y 36..330 (the HUD owns y 356..474).
const STAGE_DEFAULT_POS := Vector2(135.0, 185.0)
const STAGE_POS_MIN := Vector2(24.0, 36.0)
const STAGE_POS_MAX := Vector2(246.0, 330.0)

const DEFAULT_LIGHTS := {
	"cosmos": [{"pos": [135, 130], "color": "#ff80a4", "energy": 0.5, "scale": 5.0, "flicker": 0.08}],
	"alley": [{"pos": [196, 178], "color": "#ffd100", "energy": 0.55, "scale": 4.5, "flicker": 0.10}],
	"ocean": [{"pos": [135, 96], "color": "#68aed4", "energy": 0.5, "scale": 5.0, "flicker": 0.05}],
	"study": [{"pos": [135, 226], "color": "#ffd100", "energy": 0.55, "scale": 4.0, "flicker": 0.06}],
	"forest": [{"pos": [135, 168], "color": "#10d275", "energy": 0.5, "scale": 5.0, "flicker": 0.07}],
	"castle": [{"pos": [135, 228], "color": "#d62411", "energy": 0.55, "scale": 4.0, "flicker": 0.14}],
	"dock": [{"pos": [135, 150], "color": "#ff8426", "energy": 0.55, "scale": 5.0, "flicker": 0.05}],
	"micro": [{"pos": [135, 170], "color": "#ff2674", "energy": 0.5, "scale": 5.0, "flicker": 0.08}],
}

const DEFAULT_PARTICLES := {
	"cosmos": [{"mode": "spark", "pos": [0, 0], "size": [460, 400], "count": 26, "color": "#fafdff", "lifetime": 3.2, "scale": 1.0}],
	"alley": [
		{"mode": "fog", "pos": [10, 120], "size": [320, 120], "count": 12, "color": "#68aed4", "lifetime": 5.0, "scale": 9.0},
		{"mode": "rain", "pos": [0, -120], "size": [320, 260], "count": 46, "color": "#68aed4", "lifetime": 0.95, "scale": 1.0},
	],
	"ocean": [{"mode": "bubble", "pos": [0, 60], "size": [300, 260], "count": 28, "color": "#68aed4", "lifetime": 4.2, "scale": 1.6}],
	"study": [{"mode": "dust", "pos": [0, 40], "size": [300, 220], "count": 18, "color": "#ffd100", "lifetime": 4.0, "scale": 1.0}],
	"forest": [{"mode": "spark", "pos": [0, 80], "size": [320, 260], "count": 24, "color": "#bfff3c", "lifetime": 3.6, "scale": 1.2}],
	"castle": [{"mode": "ember", "pos": [0, 160], "size": [320, 120], "count": 24, "color": "#ff8426", "lifetime": 2.4, "scale": 1.4}],
	"dock": [{"mode": "spark", "pos": [0, 60], "size": [340, 220], "count": 20, "color": "#ffd100", "lifetime": 3.4, "scale": 1.0}],
	"micro": [{"mode": "bubble", "pos": [0, 20], "size": [340, 300], "count": 34, "color": "#ff80a4", "lifetime": 3.8, "scale": 1.2}],
}

var data: Dictionary = {}
var beats: Array = []
var timeline: Array = []
var cast_defs: Dictionary = {}
var script_path := ""

var beat_index := -1
var beat_t := 0.0
var beat_dur := 3.5
var beat_abs_start := 0.0
var beat_transition := "cut"
var beat_trans_dur := 0.3
var beat_biome := "cosmos"
var total_dur := 0.0
var clock := 0.0
var playing := true
var ended := false
var movie_mode := false
var quit_at_end := false
var quit_timer := 0.2

var world: Node2D
var backdrop: Sprite2D
var ground_layer: Node2D
var dyn_layer: Node2D
var prop_layer: Node2D
var actor_layer: Node2D
var subject_layer: Node2D
var fx_layer: Node2D
var light_layer: Node2D
var cam: Camera2D
var ambient: CanvasModulate
var env_node: WorldEnvironment
var hud_layer: CanvasLayer
var hud

var ground = null
var bodies: Array = []
var orbit_rings: Array = []
var actors: Array = []
var subjects: Array = []
var props: Array = []
var lights: Array = []
var spinners: Array = []
var pulsers: Array = []
var cam_cfg: Dictionary = {}
var body_map: Dictionary = {}
var subject_map: Dictionary = {}
var cam_whip := 1.0
var _cam_track_pos = null
var _fade_last := -1.0
var _fade_col_last := ""
var debug_log := false


func _ready() -> void:
	var args := OS.get_cmdline_args()
	var user_args := OS.get_cmdline_user_args()
	debug_log = args.has("--verbose") or user_args.has("--verbose") or OS.has_environment("STAGE_VERBOSE")
	movie_mode = OS.has_feature("movie") or args.has("--write-movie")
	script_path = _find_arg(args, "--script-json")
	if script_path == "":
		script_path = _find_arg(user_args, "--script-json")
	if script_path == "":
		script_path = DEFAULT_SCRIPT
	quit_at_end = movie_mode or args.has("--quit-at-end") or user_args.has("--quit-at-end")
	if not _load_script(script_path):
		get_tree().quit(1)
		return
	_index_cast()
	_build_timeline()
	_build_stage()
	if timeline.is_empty():
		if debug_log:
			print("DIRECTOR: no beats in ", script_path)
		get_tree().quit(1)
		return
	if debug_log:
		print("DIRECTOR: loaded ", script_path, " beats=", timeline.size(), " duration=", snappedf(total_dur, 0.01), " movie=", movie_mode)
	_start_beat(0)


func _find_arg(list: PackedStringArray, key: String) -> String:
	var n := list.size()
	for i in range(n):
		var a := str(list[i])
		if a == key and i + 1 < n:
			return str(list[i + 1])
		if a.begins_with(key + "="):
			return a.substr(key.length() + 1)
	return ""


func _load_script(path: String) -> bool:
	var try_paths: Array = [path]
	if not path.begins_with("res://") and not path.begins_with("user://") and not path.is_absolute_path():
		try_paths.append("res://" + path)
	var txt := ""
	for p in try_paths:
		if FileAccess.file_exists(str(p)):
			var f := FileAccess.open(str(p), FileAccess.READ)
			if f != null:
				txt = f.get_as_text()
				script_path = str(p)
				break
	if txt == "":
		print("DIRECTOR ERROR: unable to read script json: ", path)
		return false
	var parsed = JSON.parse_string(txt)
	if not (parsed is Dictionary):
		print("DIRECTOR ERROR: script json is not an object: ", path)
		return false
	data = parsed
	var raw_beats = data.get("beats", [])
	if raw_beats is Array:
		beats = raw_beats
	else:
		beats = []
	return true


func _index_cast() -> void:
	cast_defs = {}
	var raw = data.get("cast", data.get("characters", {}))
	if raw is Dictionary:
		for k in raw:
			var d = raw[k]
			if d is Dictionary:
				var dd: Dictionary = (d as Dictionary).duplicate(true)
				if not dd.has("id"):
					dd["id"] = str(k)
				cast_defs[str(k)] = dd
			elif d is String:
				cast_defs[str(k)] = {"id": str(k), "name": str(d)}
	elif raw is Array:
		for item in raw:
			if item is Dictionary and item.has("id"):
				cast_defs[str(item["id"])] = item


func _build_timeline() -> void:
	timeline.clear()
	beats = []
	var cursor := 0.0
	for i in range(data.get("beats", []).size()):
		var raw_b = data["beats"][i]
		if not (raw_b is Dictionary):
			continue
		var b: Dictionary = raw_b
		beats.append(b)
		var dur: float = maxf(0.4, float(b.get("duration", 3.5)))
		var start: float = float(b.get("start", cursor))
		if b.has("end"):
			dur = maxf(0.4, float(b.get("end", start + dur)) - start)
		timeline.append({"start": start, "end": start + dur, "duration": dur, "beat": b, "index": beats.size() - 1})
		cursor = maxf(cursor, start + dur)
	total_dur = cursor


func _build_stage() -> void:
	world = Node2D.new()
	world.name = "World"
	add_child(world)
	backdrop = Sprite2D.new()
	backdrop.name = "Backdrop"
	backdrop.centered = false
	backdrop.offset = Vector2(-float(PA.BG_OX), -float(PA.BG_OY))
	backdrop.z_index = -100
	world.add_child(backdrop)
	ground_layer = Node2D.new()
	ground_layer.name = "Ground"
	world.add_child(ground_layer)
	dyn_layer = Node2D.new()
	dyn_layer.name = "Objects"
	world.add_child(dyn_layer)
	subject_layer = Node2D.new()
	subject_layer.name = "Subjects"
	subject_layer.z_index = 1
	world.add_child(subject_layer)
	prop_layer = Node2D.new()
	prop_layer.name = "Props"
	prop_layer.z_index = 2
	world.add_child(prop_layer)
	actor_layer = Node2D.new()
	actor_layer.name = "Actors"
	actor_layer.z_index = 3
	world.add_child(actor_layer)
	light_layer = Node2D.new()
	light_layer.name = "Lights"
	world.add_child(light_layer)
	fx_layer = Node2D.new()
	fx_layer.name = "FX"
	fx_layer.z_index = 6
	world.add_child(fx_layer)
	ambient = CanvasModulate.new()
	ambient.name = "Ambient"
	ambient.color = Color(1, 1, 1)
	world.add_child(ambient)
	# WorldEnvironment: Canvas background + subtle HDR bloom (gas lamps, quasar
	# jets, candle flames and anglerfish lures glow like Dead Cells / Octopath).
	var we := get_node_or_null("WorldEnvironment")
	if we == null:
		we = WorldEnvironment.new()
		we.name = "WorldEnvironment"
		add_child(we)
	env_node = we
	if env_node.environment == null:
		var env := Environment.new()
		env.background_mode = Environment.BG_CANVAS
		env.glow_enabled = true
		env.glow_intensity = 0.55
		env.glow_strength = 0.9
		env.glow_bloom = 0.18
		env.glow_blend_mode = Environment.GLOW_BLEND_MODE_ADDITIVE
		env.glow_hdr_threshold = 0.85
		env.glow_hdr_scale = 2.0
		env_node.environment = env
	cam = Camera2D.new()
	cam.name = "StageCamera"
	cam.position = Vector2(135, 210)
	add_child(cam)
	cam.enabled = true
	cam.make_current()
	hud_layer = CanvasLayer.new()
	hud_layer.name = "HudLayer"
	hud_layer.layer = 10
	add_child(hud_layer)
	hud = StageHudScript.new()
	hud.name = "StageHud"
	hud_layer.add_child(hud)


func _clear_dynamic() -> void:
	for layer in [ground_layer, dyn_layer, subject_layer, prop_layer, actor_layer, light_layer, fx_layer]:
		if layer == null:
			continue
		for c in layer.get_children():
			layer.remove_child(c)
			c.queue_free()
	ground = null
	bodies.clear()
	body_map.clear()
	orbit_rings.clear()
	actors.clear()
	subjects.clear()
	subject_map.clear()
	props.clear()
	lights.clear()
	spinners.clear()
	pulsers.clear()
	_cam_track_pos = null
	cam_whip = 1.0


func _start_beat(index: int) -> void:
	if index < 0 or index >= timeline.size():
		return
	beat_index = index
	var entry: Dictionary = timeline[index]
	var beat: Dictionary = entry["beat"]
	beat_t = 0.0
	beat_dur = float(entry["duration"])
	beat_abs_start = float(entry["start"])
	beat_transition = str(beat.get("transition", "cut")).strip_edges().to_lower()
	beat_trans_dur = clampf(float(beat.get("transition_dur", 0.3)), 0.05, 1.5)
	_fade_last = 1.0
	if debug_log:
		print("DIRECTOR beat %d/%d abs=%.3f dur=%.3f biome=%s" % [index + 1, timeline.size(), beat_abs_start, beat_dur, str(beat.get("biome", ""))])
	_clear_dynamic()
	if hud != null:
		hud.clear()
	_setup_backdrop(beat)
	_setup_ground(beat)
	_setup_lighting(beat)
	_setup_objects(beat)
	_setup_subjects(beat)
	_setup_actors(beat)
	_setup_props(beat)
	_setup_particles(beat)
	_setup_camera(beat)
	_setup_dialogue(beat)
	_apply_time(0.0, 0.0)


func _process(delta: float) -> void:
	if timeline.is_empty():
		return
	clock += delta
	if playing:
		beat_t += delta
		if beat_t >= beat_dur:
			if beat_index + 1 < timeline.size():
				_start_beat(beat_index + 1)
			else:
				beat_t = beat_dur
				playing = false
				ended = true
	_apply_time(beat_t, delta)
	if ended and quit_at_end:
		quit_timer -= delta
		if quit_timer <= 0.0:
			quit_at_end = false
			get_tree().quit()


func _unhandled_input(event: InputEvent) -> void:
	if not (event is InputEventKey):
		return
	var ke: InputEventKey = event
	if not ke.pressed or ke.echo:
		return
	if ke.keycode == KEY_SPACE or ke.keycode == KEY_ENTER:
		playing = not playing
	elif ke.keycode == KEY_R:
		ended = false
		playing = true
		_start_beat(0)
	elif ke.keycode == KEY_RIGHT:
		if beat_index + 1 < timeline.size():
			_start_beat(beat_index + 1)
	elif ke.keycode == KEY_ESCAPE:
		get_tree().quit()


func _vec2(v, fallback: Vector2 = Vector2.ZERO) -> Vector2:
	if v is Array and v.size() >= 2:
		return Vector2(float(v[0]), float(v[1]))
	if v is Vector2:
		return v
	if v is Dictionary:
		return Vector2(float(v.get("x", fallback.x)), float(v.get("y", fallback.y)))
	return fallback


func _stage_pos(v, fallback: Vector2 = STAGE_DEFAULT_POS) -> Vector2:
	## Unset positions fall back to (135,185); every item is clamped inside the
	## stage safe box (x 24..246, y 36..330) above the HUD.
	var p := _vec2(v, fallback)
	return Vector2(clampf(p.x, STAGE_POS_MIN.x, STAGE_POS_MAX.x),
		clampf(p.y, STAGE_POS_MIN.y, STAGE_POS_MAX.y))


func _setup_backdrop(beat: Dictionary) -> void:
	beat_biome = PA.normalize_biome(beat.get("biome", beat.get("setting", "cosmos")))
	backdrop.texture = StageAssets.backdrop(beat_biome)
	backdrop.position = Vector2.ZERO
	backdrop.modulate = Color(1, 1, 1, 1)


func _setup_ground(beat: Dictionary) -> void:
	# Grounded extruded isometric tiles for land biomes only. Ocean / cosmos /
	# micro NEVER create a floating floor diamond.
	ground = null
	if beat_biome in ["ocean", "cosmos", "micro"]:
		return
	var raw = beat.get("ground", null)
	if not (raw is Dictionary):
		return
	var g = GroundScript.new()
	g.name = "TileField"
	ground_layer.add_child(g)
	g.configure(raw)
	g.z_index = -10
	ground = g


func _setup_lighting(beat: Dictionary) -> void:
	var raw = beat.get("lighting", null)
	var amb_hex := "#ffffff"
	var list: Array = []
	if raw is Dictionary:
		var ld: Dictionary = raw
		amb_hex = str(ld.get("ambient", ld.get("ambient_color", "#ffffff")))
		var sub = ld.get("lights", null)
		if sub is Array:
			list = sub
	elif raw is Array:
		list = raw
	if list.is_empty() and raw == null:
		var defs = DEFAULT_LIGHTS.get(beat_biome, [])
		if defs is Array:
			list = defs
	if str(amb_hex).strip_edges().to_lower() in ["#ffffff", "#fff", "white"]:
		ambient.color = Color(1, 1, 1, 1)
	else:
		ambient.color = Color(PA.snap_hex(amb_hex, "#fafdff"))
	for i in range(list.size()):
		var c = list[i]
		if not (c is Dictionary):
			continue
		var cd: Dictionary = c
		var pos := _stage_pos(cd.get("pos", cd.get("position", STAGE_DEFAULT_POS)), STAGE_DEFAULT_POS)
		var lc := PointLight2D.new()
		lc.texture = StageAssets.light()
		lc.color = Color(PA.snap_hex(cd.get("color", "#ffd100")))
		var base_e := float(cd.get("energy", 0.55))
		lc.energy = base_e
		lc.texture_scale = float(cd.get("scale", cd.get("texture_scale", 5.0)))
		lc.position = pos
		lc.name = "Light%d" % i
		light_layer.add_child(lc)
		lights.append({"node": lc, "base_energy": base_e, "flicker": float(cd.get("flicker", 0.0)), "phase": float(i) * 2.17})


func _setup_objects(beat: Dictionary) -> void:
	var raw = beat.get("bodies", beat.get("objects", []))
	if not (raw is Array):
		return
	for i in range(raw.size()):
		var b = raw[i]
		if not (b is Dictionary):
			continue
		var bd: Dictionary = b
		var style := str(bd.get("style", bd.get("kind", "planet"))).strip_edges().to_lower()
		var radius := int(bd.get("radius", bd.get("r", 12)))
		var hex: String = PA.snap_hex(bd.get("color", bd.get("hex", "#68aed4")))
		var pos := _stage_pos(bd.get("pos", bd.get("position", STAGE_DEFAULT_POS)), STAGE_DEFAULT_POS)
		var node := Sprite2D.new()
		node.texture = StageAssets.planet(radius, hex, style)
		node.position = pos
		node.name = "Body%d" % i
		dyn_layer.add_child(node)
		var rec := {
			"id": str(bd.get("id", "body_%d" % i)),
			"node": node,
			"pos": pos,
			"parent_id": str(bd.get("parent_id", bd.get("parent", ""))),
			"rx": 0.0,
			"ry": 0.0,
			"speed": float(bd.get("speed", 0.6)),
			"phase": deg_to_rad(float(bd.get("phase", 0.0))),
			"spin": float(bd.get("spin", 0.0)),
			"pulse": float(bd.get("pulse", 0.0)),
			"base_scale": float(bd.get("scale", 1.0)),
		}
		var orb = bd.get("orbit", null)
		if orb is Dictionary:
			var od: Dictionary = orb
			rec["rx"] = float(od.get("rx", od.get("r", 60.0)))
			rec["ry"] = float(od.get("ry", od.get("rx", 60.0)))
			rec["speed"] = float(od.get("speed", rec["speed"]))
			if od.has("phase"):
				rec["phase"] = deg_to_rad(float(od["phase"]))
		elif orb is Array and orb.size() >= 2:
			rec["rx"] = float(orb[0])
			rec["ry"] = float(orb[1])
		elif bd.has("rx") or bd.has("ry"):
			rec["rx"] = float(bd.get("rx", bd.get("ry", 60.0)))
			rec["ry"] = float(bd.get("ry", rec["rx"]))
		node.scale = Vector2(rec["base_scale"], rec["base_scale"])
		bodies.append(rec)
		body_map[rec["id"]] = rec
		if float(rec["rx"]) > 0.0 or float(rec["ry"]) > 0.0:
			var ring := Sprite2D.new()
			ring.texture = PA.make_orbit_texture(float(rec["rx"]), float(rec["ry"]), Color(hex))
			ring.name = "Orbit%d" % i
			ring.z_index = -1
			dyn_layer.add_child(ring)
			orbit_rings.append({"node": ring, "rec": rec})


func _setup_subjects(beat: Dictionary) -> void:
	var raw = beat.get("subjects", [])
	if not (raw is Array):
		return
	for i in range(raw.size()):
		var c = raw[i]
		if not (c is Dictionary):
			continue
		var cfg: Dictionary = c
		var s = SubjectScript.new()
		s.name = "Subject_%s" % str(cfg.get("id", str(i)))
		subject_layer.add_child(s)
		s.setup(cfg)
		var rec := {
			"id": str(cfg.get("id", "subject_%d" % i)),
			"node": s,
			"cfg": cfg,
			"target": str(cfg.get("target", "")),
		}
		subjects.append(rec)
		subject_map[rec["id"]] = rec


func _orbit_offset(rec: Dictionary, t: float) -> Vector2:
	var rx: float = float(rec["rx"])
	var ry: float = float(rec["ry"])
	if rx <= 0.0 and ry <= 0.0:
		return Vector2.ZERO
	var a: float = float(rec["phase"]) + t * float(rec["speed"])
	return Vector2(cos(a) * rx, sin(a) * ry)


func _body_anchor(rec: Dictionary, t: float = 0.0, depth: int = 0) -> Vector2:
	# stage_engine emits absolute anchors (never (0,0)) for every body
	return rec["pos"]


func _body_center(rec: Dictionary, t: float, depth: int = 0) -> Vector2:
	var p: Vector2 = rec["pos"] + _orbit_offset(rec, t)
	return Vector2(clampf(p.x, STAGE_POS_MIN.x, STAGE_POS_MAX.x),
		clampf(p.y, STAGE_POS_MIN.y, STAGE_POS_MAX.y))


func _dir_index(delta: Vector2) -> int:
	if delta.length() < 0.001:
		return 4
	var ang: float = rad_to_deg(atan2(delta.y, delta.x))
	return posmod(int(round(ang / 45.0)) + 2, 8)


func _dir_name_index(dir_name: String) -> int:
	var idx: int = DIR8.find(dir_name.strip_edges().to_upper())
	return idx if idx >= 0 else 4


func _make_shadow() -> Sprite2D:
	var sh := Sprite2D.new()
	sh.texture = StageAssets.shadow()
	sh.visible = ground != null
	return sh


func _setup_actors(beat: Dictionary) -> void:
	var raw = beat.get("actors", beat.get("characters", []))
	if not (raw is Array):
		return
	var n: int = raw.size()
	for i in range(n):
		var ent = raw[i]
		var entry: Dictionary = {}
		if ent is Dictionary:
			entry = (ent as Dictionary).duplicate(true)
		elif ent is String:
			entry = {"id": str(ent)}
		else:
			continue
		var cid := str(entry.get("id", entry.get("cast", entry.get("ref", entry.get("name", "")))))
		var base: Dictionary = {}
		if cast_defs.has(cid):
			base = (cast_defs[cid] as Dictionary).duplicate(true)
		for k in entry:
			base[k] = entry[k]
		if not base.has("id") and cid != "":
			base["id"] = cid
		var spec: Dictionary = PA.normalize_char(base)
		var pos := _stage_pos(base.get("pos", base.get("position", STAGE_DEFAULT_POS)), STAGE_DEFAULT_POS)
		var from_pos := pos
		var to_pos := pos
		var has_walk: bool = base.has("from") and base.has("to")
		var dir_idx := 4
		if has_walk:
			from_pos = _stage_pos(base.get("from"), pos)
			to_pos = _stage_pos(base.get("to"), pos)
			dir_idx = _dir_index(to_pos - from_pos)
		elif base.has("dir"):
			dir_idx = _dir_name_index(str(base.get("dir", "S")))
		else:
			dir_idx = 5 if bool(base.get("flip_h", base.get("flip", pos.x > 135.0))) else 3
		var node := Sprite2D.new()
		node.texture = StageAssets.actor_sheet(spec)
		node.hframes = 4
		node.vframes = 8
		node.frame_coords = Vector2i(0, dir_idx)
		node.centered = false
		node.offset = Vector2(-float(PA.ACTOR_FRAME_W) * 0.5, -float(PA.ACTOR_FRAME_H))
		node.position = pos
		var sc := float(base.get("scale", 1.1))
		node.scale = Vector2(sc, sc)
		if base.has("modulate") or base.has("tint"):
			node.modulate = Color(PA.snap_hex(base.get("modulate", base.get("tint", "#fafdff"))))
		node.name = "Actor%d" % i
		node.z_index = int(clampf(pos.y, 0.0, 360.0))
		actor_layer.add_child(node)
		var shadow: Sprite2D = null
		if ground != null:
			shadow = _make_shadow()
			shadow.position = pos + Vector2(0, -2)
			shadow.z_index = int(clampf(pos.y, 0.0, 360.0)) - 1
			actor_layer.add_child(shadow)
		var enter := str(base.get("enter", base.get("enter_from", ""))).strip_edges().to_lower()
		var enter_off := Vector2.ZERO
		if enter == "left":
			enter_off = Vector2(-74, 0)
		elif enter == "right":
			enter_off = Vector2(74, 0)
		elif enter == "up":
			enter_off = Vector2(0, -60)
		elif enter == "down" or enter == "rise":
			enter_off = Vector2(0, 44)
		var anim := str(base.get("anim", "idle")).strip_edges().to_lower()
		var fps := float(base.get("fps", 2.2))
		if anim == "walk":
			fps = float(base.get("fps", 8.0))
		elif anim == "run":
			fps = float(base.get("fps", 12.0))
		elif anim == "talk":
			fps = float(base.get("fps", 6.0))
		actors.append({
			"node": node,
			"shadow": shadow,
			"spec": spec,
			"base_pos": pos,
			"from_pos": from_pos,
			"to_pos": to_pos,
			"has_walk": has_walk,
			"walk_dur": maxf(0.2, float(base.get("walk_dur", 0.95))),
			"dir_idx": dir_idx,
			"phase": float(base.get("phase", float(i) * 1.37)),
			"enter": enter,
			"enter_off": enter_off,
			"delay": float(base.get("delay", 0.0)),
			"fps": fps,
			"anim": anim,
			"bob": float(base.get("bob", 0.0)),
			"hop": bool(base.get("hop", false)),
		})


func _setup_props(beat: Dictionary) -> void:
	var raw = beat.get("props", [])
	if not (raw is Array):
		return
	for i in range(raw.size()):
		var ent = raw[i]
		var entry: Dictionary = {}
		if ent is Dictionary:
			entry = ent
		elif ent is String:
			entry = {"prop": str(ent)}
		else:
			continue
		var pname := str(entry.get("prop", entry.get("type", entry.get("name", "coin"))))
		var acc: String = PA.snap_hex(entry.get("accent", "#ffd100"))
		var pri: String = PA.snap_hex(entry.get("primary", "#ffd100"))
		var sec: String = PA.snap_hex(entry.get("secondary", "#430067"))
		var tex: Texture2D = StageAssets.prop_texture(pname, acc, pri, sec)
		var node := Sprite2D.new()
		node.texture = tex
		var pos := _stage_pos(entry.get("pos", entry.get("position", STAGE_DEFAULT_POS)), STAGE_DEFAULT_POS)
		node.centered = false
		var tw: float = float(tex.get_width()) if tex != null else 24.0
		var th: float = float(tex.get_height()) if tex != null else 26.0
		node.offset = Vector2(-tw * 0.5, -th)
		node.position = pos
		var sc := float(entry.get("scale", 1.0))
		node.scale = Vector2(sc, sc)
		if entry.has("flip_h"):
			node.flip_h = bool(entry.get("flip_h"))
		node.name = "Prop%d" % i
		node.z_index = int(clampf(pos.y, 0.0, 360.0))
		prop_layer.add_child(node)
		var shadow: Sprite2D = null
		if ground != null:
			shadow = _make_shadow()
			shadow.position = pos + Vector2(0, -2)
			shadow.z_index = int(clampf(pos.y, 0.0, 360.0)) - 1
			prop_layer.add_child(shadow)
		props.append({
			"node": node,
			"shadow": shadow,
			"base_pos": pos,
			"bob": float(entry.get("bob", 0.0)),
			"freq": float(entry.get("freq", 2.2)),
			"phase": float(entry.get("phase", float(i) * 1.9)),
			"spin": float(entry.get("spin", 0.0)),
			"base_rot": float(entry.get("rot", 0.0)),
		})


const PARTICLE_MODES := {
	"spark": {"shape": "spark", "dir": [0, -1], "spread": 175.0, "vel": [6.0, 22.0], "grav": [0, -2], "scale": 1.0, "alpha": 0.9, "color": "#fafdff"},
	"ember": {"shape": "ember", "dir": [0, -1], "spread": 38.0, "vel": [14.0, 34.0], "grav": [0, -14], "scale": 1.2, "alpha": 0.95, "color": "#ff8426"},
	"rain": {"shape": "rain", "dir": [0.22, 1], "spread": 5.0, "vel": [150.0, 230.0], "grav": [0, 140], "scale": 1.0, "alpha": 0.6, "color": "#68aed4"},
	"fog": {"shape": "soft", "dir": [1, 0], "spread": 18.0, "vel": [4.0, 12.0], "grav": [0, 0], "scale": 9.0, "alpha": 0.32, "color": "#68aed4"},
	"bubble": {"shape": "bubble", "dir": [0, -1], "spread": 26.0, "vel": [10.0, 26.0], "grav": [0, -6], "scale": 1.6, "alpha": 0.6, "color": "#68aed4"},
	"dust": {"shape": "dot", "dir": [0.4, -1], "spread": 130.0, "vel": [2.0, 8.0], "grav": [0, 1], "scale": 1.0, "alpha": 0.7, "color": "#ffd100"},
	"streak": {"shape": "streak", "dir": [1, 0], "spread": 8.0, "vel": [26.0, 60.0], "grav": [0, 0], "scale": 1.0, "alpha": 0.8, "color": "#fafdff"},
	"snow": {"shape": "soft", "dir": [0.2, 1], "spread": 22.0, "vel": [10.0, 26.0], "grav": [0, 8], "scale": 2.0, "alpha": 0.7, "color": "#fafdff"},
}


func _setup_particles(beat: Dictionary) -> void:
	var raw = beat.get("particles", null)
	if raw == null:
		raw = DEFAULT_PARTICLES.get(beat_biome, [])
	if not (raw is Array):
		return
	for i in range(raw.size()):
		var c = raw[i]
		if not (c is Dictionary):
			continue
		var cd: Dictionary = c
		var mode := str(cd.get("mode", cd.get("type", "spark"))).strip_edges().to_lower()
		if not PARTICLE_MODES.has(mode):
			mode = "spark"
		var def: Dictionary = PARTICLE_MODES[mode]
		var p := CPUParticles2D.new()
		p.texture = StageAssets.particle(str(cd.get("shape", def["shape"])))
		var size := _vec2(cd.get("size", cd.get("area", [320, 240])), Vector2(320, 240))
		p.position = _stage_pos(cd.get("pos", cd.get("position", STAGE_DEFAULT_POS)), STAGE_DEFAULT_POS)
		p.amount = clampi(int(cd.get("count", cd.get("amount", 24))), 1, 256)
		p.lifetime = maxf(0.2, float(cd.get("lifetime", 3.2)))
		p.preprocess = p.lifetime * float(cd.get("preprocess", 0.6))
		p.emission_shape = CPUParticles2D.EMISSION_SHAPE_RECTANGLE
		p.emission_rect_extents = size * 0.5
		var dir := _vec2(cd.get("direction", def["dir"]), Vector2(0, -1)).normalized()
		if dir == Vector2.ZERO:
			dir = Vector2(0, -1)
		p.direction = dir
		p.spread = float(cd.get("spread", def["spread"]))
		p.gravity = _vec2(cd.get("gravity", def["grav"]), Vector2.ZERO)
		var vel: Array = def["vel"]
		p.initial_velocity_min = float(cd.get("velocity_min", vel[0]))
		p.initial_velocity_max = float(cd.get("velocity_max", vel[1]))
		var sc := float(cd.get("scale", def["scale"]))
		p.scale_amount_min = sc * float(cd.get("scale_min", 0.65))
		p.scale_amount_max = sc * float(cd.get("scale_max", 1.25))
		p.angular_velocity_min = float(cd.get("spin_min", -30.0))
		p.angular_velocity_max = float(cd.get("spin_max", 30.0))
		var alpha := clampf(float(cd.get("alpha", def["alpha"])), 0.0, 1.0)
		var col := Color(PA.snap_hex(cd.get("color", def["color"])))
		p.color = Color(col.r, col.g, col.b, alpha)
		p.emitting = true
		p.local_coords = true
		p.name = "Particles%d" % i
		fx_layer.add_child(p)


func _setup_camera(beat: Dictionary) -> void:
	var raw = beat.get("camera", {})
	var cd: Dictionary = raw if raw is Dictionary else {}
	var base_pos := _vec2(cd.get("pos", cd.get("position", [135, 210])), Vector2(135, 210))
	var pan_raw = cd.get("pan", cd.get("to", null))
	var has_pan: bool = pan_raw != null
	var pan_to := _vec2(pan_raw, base_pos) if has_pan else base_pos
	var track = cd.get("track", null)
	var track_cfg: Dictionary = {}
	if track is Dictionary:
		track_cfg = {
			"type": str((track as Dictionary).get("type", "")),
			"id": str((track as Dictionary).get("id", "")),
			"offset": _vec2((track as Dictionary).get("offset", [0, 0]), Vector2.ZERO),
		}
	cam_cfg = {
		"pos": base_pos,
		"has_pan": has_pan,
		"pan_to": pan_to,
		"zoom": float(cd.get("zoom", 1.0)),
		"zoom_to": float(cd.get("zoom_to", cd.get("zoom", 1.0))),
		"drift": _vec2(cd.get("drift", [0, 0]), Vector2.ZERO),
		"shake": float(cd.get("shake", 0.0)),
		"rumble": float(cd.get("rumble", 0.0)),
		"ease": str(cd.get("ease", "smooth")).strip_edges().to_lower(),
		"track": track_cfg,
		"whip": bool(cd.get("whip", false)),
	}
	cam.position = base_pos
	cam.zoom = Vector2(cam_cfg["zoom"], cam_cfg["zoom"])
	cam.offset = Vector2.ZERO
	_cam_track_pos = null
	cam_whip = 1.0
	if bool(cam_cfg["whip"]):
		# eased cubic Tween whip-zoom on reveals
		cam_whip = 1.42
		var tw := create_tween()
		tw.set_trans(Tween.TRANS_CUBIC)
		tw.set_ease(Tween.EASE_OUT)
		tw.tween_property(self, "cam_whip", 1.0, 0.55)


func _setup_dialogue(beat: Dictionary) -> void:
	var raw = beat.get("dialogue", null)
	if not (raw is Dictionary):
		return
	var dlg: Dictionary = (raw as Dictionary).duplicate(true)
	var sid := str(dlg.get("speaker_id", dlg.get("id", dlg.get("cast", dlg.get("speaker", "")))))
	var spec: Dictionary = {}
	if cast_defs.has(sid):
		spec = PA.normalize_char(cast_defs[sid])
	if not spec.is_empty() and str(dlg.get("speaker", "")) == "":
		dlg["speaker"] = spec.get("name", "")
	if not dlg.has("accent") and not spec.is_empty():
		dlg["accent"] = spec.get("accent", "#ff2674")
	hud.configure(dlg, spec, beat_abs_start, beat_dur)


func _apply_time(t: float, delta: float = 0.0333) -> void:
	if backdrop == null:
		return
	for rec in bodies:
		var node: Sprite2D = rec["node"]
		node.position = _body_center(rec, t)
		var bs: float = float(rec["base_scale"])
		var s := bs
		if float(rec["pulse"]) > 0.0:
			s = bs * (1.0 + sin(clock * 2.6 + float(rec["phase"])) * float(rec["pulse"]))
		node.scale = Vector2(s, s)
		if float(rec["spin"]) != 0.0:
			node.rotation = t * float(rec["spin"])
	for rr in orbit_rings:
		rr["node"].position = _body_anchor(rr["rec"], t)
	# dedicated subjects: update anchors first, then let every subject animate
	for rec in subjects:
		if str(rec["target"]) == "":
			(rec["node"] as Node2D).call("set_time", t, clock)
	for rec in subjects:
		var target_id: String = str(rec["target"])
		if target_id != "":
			if subject_map.has(target_id):
				var trec: Dictionary = subject_map[target_id]
				(rec["node"] as Node2D).call("set_target", (trec["node"] as Node2D).position)
			(rec["node"] as Node2D).call("set_time", t, clock)
	# actors: 8-way directional sheets, walk from -> to with cubic ease
	for a in actors:
		var an: Sprite2D = a["node"]
		var tt: float = t - float(a["delay"])
		var base_p: Vector2 = a["base_pos"]
		if bool(a["has_walk"]):
			var kw: float = clampf(tt / float(a["walk_dur"]), 0.0, 1.0)
			kw = 1.0 - pow(1.0 - kw, 3.0)
			base_p = (a["from_pos"] as Vector2).lerp(a["to_pos"], kw)
		var off := Vector2.ZERO
		if str(a["enter"]) != "" and not bool(a["has_walk"]):
			var k: float = clampf(tt / 0.36, 0.0, 1.0)
			k = 1.0 - pow(1.0 - k, 3.0)
			off = (a["enter_off"] as Vector2) * (1.0 - k)
		var bob := 0.0
		if float(a["bob"]) > 0.0:
			bob = -absf(sin(t * 3.4 + float(a["phase"]))) * float(a["bob"])
		elif bool(a["hop"]):
			bob = -absf(sin(t * 3.4 + float(a["phase"]))) * 2.0
		var ap: Vector2 = base_p + off + Vector2(0, bob)
		an.position = ap
		an.z_index = int(clampf(ap.y, 0.0, 360.0))
		var walking: bool = bool(a["has_walk"]) and tt < float(a["walk_dur"])
		var fps: float = float(a["fps"]) if (walking or str(a["anim"]) != "idle") else 2.2
		var frame := 0
		if tt >= 0.0:
			frame = int(floor(tt * fps + float(a["phase"]))) % 4
		an.frame_coords = Vector2i(frame, int(a["dir_idx"]))
		if a["shadow"] != null:
			var sh: Sprite2D = a["shadow"]
			sh.position = Vector2(ap.x, base_p.y - 2.0) + off
			sh.z_index = int(clampf(ap.y, 0.0, 360.0)) - 1
	for pr in props:
		var pn: Sprite2D = pr["node"]
		var poff := Vector2.ZERO
		if float(pr["bob"]) > 0.0:
			poff.y = sin(t * float(pr["freq"]) + float(pr["phase"])) * float(pr["bob"])
		pn.position = pr["base_pos"] + poff
		var rot: float = float(pr["base_rot"])
		if float(pr["spin"]) != 0.0:
			rot += t * float(pr["spin"])
		pn.rotation = rot
		if pr["shadow"] != null:
			(pr["shadow"] as Sprite2D).position = Vector2(pr["base_pos"].x + poff.x, pr["base_pos"].y - 2.0)
	for l in lights:
		var fl: float = float(l["flicker"])
		if fl > 0.0:
			var lnode: PointLight2D = l["node"]
			var ph: float = float(l["phase"])
			lnode.energy = float(l["base_energy"]) * (1.0 + sin(clock * 11.3 + ph) * fl + sin(clock * 24.7 + ph * 1.7) * fl * 0.5)
	_apply_camera(t, delta)
	if hud != null:
		hud.update(t)
		_apply_transition(t)


func _track_target_pos(t: float):
	var tr: Dictionary = cam_cfg.get("track", {})
	if tr.is_empty():
		return null
	var tid: String = str(tr.get("id", ""))
	var typ: String = str(tr.get("type", ""))
	if tid == "":
		return null
	if typ == "subject" and subject_map.has(tid):
		return (subject_map[tid]["node"] as Node2D).position
	if typ == "body" and body_map.has(tid):
		return _body_center(body_map[tid], t)
	if typ == "actor":
		for a in actors:
			if str((a["spec"] as Dictionary).get("id", "")) == tid:
				return (a["node"] as Sprite2D).position + Vector2(0, -24)
		if actors.size() > 0:
			return (actors[0]["node"] as Sprite2D).position + Vector2(0, -24)
	return null


func _apply_camera(t: float, delta: float = 0.0333) -> void:
	if cam == null or cam_cfg.is_empty():
		return
	var dur: float = maxf(0.001, beat_dur)
	var u: float = clampf(t / dur, 0.0, 1.0)
	var mode := str(cam_cfg.get("ease", "smooth"))
	var e: float = u * u * (3.0 - 2.0 * u)
	if mode == "out":
		e = 1.0 - pow(1.0 - u, 3.0)
	elif mode == "in":
		e = u * u * u
	elif mode == "whip":
		if u < 0.5:
			e = 4.0 * u * u * u
		else:
			e = 1.0 - pow(-2.0 * u + 2.0, 3.0) * 0.5
	var p: Vector2 = cam_cfg["pos"]
	if bool(cam_cfg["has_pan"]):
		p = p.lerp(cam_cfg["pan_to"], e)
	var drift: Vector2 = cam_cfg["drift"]
	p += drift * (u - 0.5)
	var tpos = _track_target_pos(t)
	if tpos != null and delta > 0.0:
		var off: Vector2 = (cam_cfg.get("track", {}) as Dictionary).get("offset", Vector2.ZERO)
		var want: Vector2 = (tpos as Vector2) + off
		if _cam_track_pos == null:
			_cam_track_pos = want
		var k: float = clampf(1.0 - pow(0.002, delta), 0.0, 1.0)
		_cam_track_pos = (_cam_track_pos as Vector2).lerp(want, clampf(k * 1.25, 0.0, 1.0))
		p = p.lerp(_cam_track_pos, clampf(t / 0.30, 0.0, 1.0))
	p.x = clampf(p.x, 95.0, 175.0)
	p.y = clampf(p.y, 165.0, 255.0)
	var z: float = float(cam_cfg["zoom"])
	if float(cam_cfg["zoom_to"]) != z:
		z = lerpf(z, float(cam_cfg["zoom_to"]), e)
	z *= cam_whip
	cam.position = p
	cam.zoom = Vector2(z, z)
	var amp: float = 0.0
	var sh: float = float(cam_cfg["shake"])
	if sh > 0.0:
		amp += sh * exp(-t * 5.5)
	var rum: float = float(cam_cfg["rumble"])
	if rum > 0.0:
		amp += rum
	if amp > 0.0:
		cam.offset = Vector2(sin(clock * 71.0) * amp, cos(clock * 57.0) * amp * 0.7)
	else:
		cam.offset = Vector2.ZERO
	# subtle parallax: the backdrop lags behind the camera
	if backdrop != null:
		var d: Vector2 = p - Vector2(135.0, 210.0)
		backdrop.position = Vector2(clampf(-d.x * 0.22, -18.0, 18.0), clampf(-d.y * 0.16, -14.0, 14.0))


func _apply_transition(t: float) -> void:
	if hud == null:
		return
	var fa := 0.0
	var fh := ""
	if beat_transition == "fade":
		var fin: float = minf(beat_trans_dur, beat_dur * 0.35)
		var fout: float = minf(beat_trans_dur * 0.9, beat_dur * 0.25)
		if fin > 0.001 and t < fin:
			fa = 1.0 - t / fin
		elif beat_index >= timeline.size() - 1 and fout > 0.001 and t > beat_dur - fout:
			fa = clampf((t - (beat_dur - fout)) / fout, 0.0, 1.0)
		fh = PA.BLACK_HEX
	elif beat_transition == "flash" or beat_transition == "white":
		# clean 2-frame impact flash on twists (locked to 30 fps frames)
		var two_frames: float = 2.0 / 30.0
		var hold: float = maxf(two_frames, beat_trans_dur)
		if t < hold:
			fa = 1.0
		fh = PA.WHITE_HEX
	if fa > 0.001 or _fade_last > 0.001:
		hud.set_fade(clampf(fa, 0.0, 1.0), fh)
		_fade_last = fa
