extends Node2D
## Dedicated animated non-human subject for ocean / cosmos beats.
## Kinds: anglerfish, fish, shark, whale, jellyfish, octopus, turtle, submarine,
## quasar, black_hole, rocket, satellite, comet, star, planet.
## Every subject is a real node tree (Sprite2D sheet + additive glow + quasar
## twin jets) that stays centered in y=40..340 and is never replaced by a human.

const PA := preload("res://PixelArt.gd")
const StageAssets := preload("res://StageAssets.gd")

var kind := "fish"
var sid := ""
var cfg: Dictionary = {}
var base_pos := Vector2(135, 185)
var target_pos := Vector2.ZERO
var has_target := false
var base_scale := 1.0
var phase := 0.0
var delay := 0.0
var speed := 0.6
var face_left := false

var sprite: Sprite2D
var glow: Sprite2D
var jet_up: Sprite2D
var jet_down: Sprite2D
var frame_w := 16.0
var frame_h := 16.0
var spin := 0.0
var glow_alpha_base := 0.35
var _add_mat: CanvasItemMaterial


func setup(config: Dictionary) -> void:
	cfg = config.duplicate(true)
	kind = str(cfg.get("kind", "fish")).strip_edges().to_lower()
	sid = str(cfg.get("id", kind))
	var p = cfg.get("pos", null)
	if p is Array and p.size() >= 2:
		base_pos = Vector2(float(p[0]), float(p[1]))
	base_pos = _clamp_stage(base_pos)
	base_scale = float(cfg.get("scale", 1.0))
	facing_update(str(cfg.get("facing", "right")))
	phase = deg_to_rad(float(cfg.get("phase", 0.0)))
	delay = float(cfg.get("delay", 0.0))
	speed = float(cfg.get("speed", 0.6))
	spin = float(cfg.get("spin", 0.0))
	has_target = str(cfg.get("target", "")) != ""

	_add_mat = CanvasItemMaterial.new()
	_add_mat.blend_mode = CanvasItemMaterial.BLEND_MODE_ADD

	var tex: Texture2D = StageAssets.creature(kind)
	sprite = Sprite2D.new()
	sprite.name = "Sheet"
	sprite.texture = tex
	sprite.centered = true
	sprite.hframes = 4
	sprite.vframes = 1
	sprite.frame = 0
	sprite.flip_h = face_left
	sprite.scale = Vector2(base_scale, base_scale)
	add_child(sprite)
	if tex != null:
		frame_w = float(tex.get_width()) / 4.0
		frame_h = float(tex.get_height())

	# additive glow halo (gas-lamp / quasar / anglerfish lure bloom)
	var glow_col := "#ffd100"
	var glow_scale := 1.4
	var glow_alpha := 0.35
	match kind:
		"anglerfish":
			glow_col = str((cfg.get("lure", {}) as Dictionary).get("color", "#bfff3c"))
			glow_scale = 2.3
			glow_alpha = 0.75
		"fish":
			glow_col = "#68aed4"
			glow_scale = 0.7
			glow_alpha = 0.14
		"quasar":
			glow_col = "#ffd100"
			glow_scale = 3.4
			glow_alpha = 0.5
		"black_hole":
			glow_col = "#ff2674"
			glow_scale = 3.0
			glow_alpha = 0.4
		"jellyfish":
			glow_col = "#ff80a4"
			glow_scale = 1.3
			glow_alpha = 0.4
		"rocket":
			glow_col = "#ff8426"
			glow_scale = 1.1
			glow_alpha = 0.6
		"submarine":
			glow_col = "#ffd100"
			glow_scale = 1.6
			glow_alpha = 0.35
		"star":
			glow_col = "#ffd100"
			glow_scale = 1.0
			glow_alpha = 0.7
	glow = Sprite2D.new()
	glow.name = "Glow"
	glow.texture = StageAssets.light()
	glow.material = _add_mat
	glow_alpha_base = glow_alpha
	glow.modulate = Color(Color(glow_col).r, Color(glow_col).g, Color(glow_col).b, glow_alpha)
	var gpos := Vector2.ZERO
	if kind == "anglerfish":
		# lure bulb lives at frame-local (56, 7) of the 64x44 sheet
		gpos = Vector2((56.0 - frame_w * 0.5) * (-1.0 if face_left else 1.0), 7.0 - frame_h * 0.5)
	glow.position = gpos
	glow.scale = Vector2(glow_scale, glow_scale)
	glow.z_index = 1
	add_child(glow)

	if kind == "quasar":
		jet_up = _make_jet(Vector2(0, -18), 0.0)
		jet_down = _make_jet(Vector2(0, 18), PI)
		add_child(jet_up)
		add_child(jet_down)


func _make_jet(pos: Vector2, rot: float) -> Sprite2D:
	var j := Sprite2D.new()
	j.texture = StageAssets.jet("#68aed4")
	j.material = _add_mat
	j.position = pos
	j.rotation = rot
	j.scale = Vector2(2.6, 2.2)
	j.z_index = -1
	return j


func facing_update(face: String) -> void:
	face_left = face.strip_edges().to_lower() == "left"


func set_target(p: Vector2) -> void:
	target_pos = p


func center() -> Vector2:
	return position


func _clamp_stage(p: Vector2) -> Vector2:
	return Vector2(clampf(p.x, 24.0, 246.0), clampf(p.y, 36.0, 330.0))


func set_time(t: float, clock: float) -> void:
	var tt: float = t - delay
	if tt < 0.0:
		tt = 0.0
	var pos := base_pos
	var facing_now := face_left
	var phase_t: float = tt * speed + phase
	if has_target:
		var orb = cfg.get("orbit", [34.0, 20.0])
		var rx: float = 34.0
		var ry: float = 20.0
		if orb is Array and orb.size() >= 2:
			rx = float(orb[0])
			ry = float(orb[1])
		var a: float = phase_t * 1.35 + phase
		var off := Vector2(cos(a) * rx, sin(a) * ry * 0.7)
		pos = target_pos + off + Vector2(0.0, sin(a * 2.0) * 3.0)
		facing_now = sin(a) > 0.0
	elif cfg.has("swim"):
		var sw = cfg.get("swim", [24.0, 8.0])
		if sw is Array and sw.size() >= 2:
			var ax := float(sw[0])
			var ay := float(sw[1])
			var vx: float = cos(phase_t) * ax
			pos = base_pos + Vector2(sin(phase_t) * ax, cos(phase_t * 0.8 + phase) * ay)
			facing_now = vx < -0.5
	elif cfg.has("rise"):
		var rs = cfg.get("rise", [0.0, -28.0])
		var k: float = clampf(tt / 4.0, 0.0, 1.0)
		if rs is Array and rs.size() >= 2:
			pos = base_pos + Vector2(float(rs[0]), float(rs[1])) * k
	elif cfg.has("bob"):
		pos = base_pos + Vector2(0.0, sin(phase_t) * float(cfg.get("bob", 6.0)) * 0.18)
	position = _clamp_stage(pos)

	if sprite != null:
		sprite.flip_h = facing_now
		var fps: float = 8.0 if kind in ["fish", "anglerfish", "shark", "whale", "submarine", "rocket", "bird", "turtle"] else 5.0
		sprite.frame = int(floor(tt * fps + phase)) % 4
		if spin != 0.0:
			sprite.rotation = tt * spin
		if glow != null:
			var pulse: float = 1.0 + sin(clock * 5.2 + phase) * 0.12
			var gm: Color = glow.modulate
			glow.modulate = Color(gm.r, gm.g, gm.b, clampf(glow_alpha_base * pulse, 0.05, 0.95))
	if jet_up != null:
		var jp: float = 0.82 + 0.30 * absf(sin(clock * 7.0 + phase))
		jet_up.scale = Vector2(2.6, 2.2 * jp)
		jet_down.scale = Vector2(2.6, 2.2 * (1.64 - jp))
