extends SceneTree

func _pal_set(PA) -> Dictionary:
	var out := {}
	for h in PA.PALETTE_HEX:
		out[str(h).to_lower()] = true
	return out

func _check(PA, label: String, tex: Texture2D, pal: Dictionary) -> void:
	var img: Image = tex.get_image()
	var bad := 0
	for y in range(0, img.get_height(), 2):
		for x in range(0, img.get_width(), 2):
			var c: Color = img.get_pixel(x, y)
			if c.a < 0.01:
				continue
			var hx := "#" + c.to_html(false).to_lower()
			if not pal.has(hx):
				bad += 1
				if bad <= 3:
					print("  off-palette in ", label, ": ", hx, " at ", x, ",", y)
	print(label, " ", img.get_width(), "x", img.get_height(), " bad=", bad)

func _init() -> void:
	var PA = load("res://PixelArt.gd")
	if PA == null:
		print("FAILED to load PixelArt.gd")
		quit(1)
		return
	var pal := _pal_set(PA)
	for b in ["cosmos", "alley", "ocean", "study", "forest", "castle", "dock", "micro"]:
		var tex: ImageTexture = PA.make_backdrop(b)
		_check(PA, "backdrop " + b, tex, pal)
		tex.get_image().save_png("user://bg_" + b + ".png")
	var char_spec: Dictionary = PA.normalize_char({"name": "INSPECTOR", "archetype": "detective", "primary": "#430067"})
	_check(PA, "actor_sheet", PA.make_actor_sheet(char_spec), pal)
	for arch in ["detective", "scientist", "shadow_figure", "soldier", "king", "civilian"]:
		var sp: Dictionary = PA.normalize_char({"name": arch, "archetype": arch})
		for mood in ["talking", "shocked", "smug", "deadpan"]:
			var frames: Array = PA.make_portrait_frames(sp, mood)
			_check(PA, "portrait " + arch + "/" + mood, frames[0], pal)
		_check(PA, "sheet " + arch, PA.make_actor_sheet(sp), pal)
	for pr in PA.PROPS:
		_check(PA, "prop " + pr, PA.make_prop_texture(pr), pal)
	_check(PA, "light", PA.make_light_texture(), pal)
	for sh in ["dot", "bubble", "streak", "soft", "ember", "rain", "spark"]:
		_check(PA, "particle " + sh, PA.make_particle_texture(sh), pal)
	_check(PA, "planet earth", PA.make_planet_texture(40, "#68aed4", "earth"), pal)
	_check(PA, "planet sun", PA.make_planet_texture(28, "#ffd100", "sun"), pal)
	_check(PA, "planet gas", PA.make_planet_texture(18, "#ff80a4", "gas"), pal)
	_check(PA, "orbit", PA.make_orbit_texture(90, 34, Color("#68aed4")), pal)
	for bio in ["alley", "study", "forest", "castle", "dock"]:
		_check(PA, "tiles " + bio, PA.make_tileset(bio), pal)
	for kind in ["anglerfish", "fish", "quasar", "black_hole", "planet", "rocket", "submarine", "whale", "shark", "jellyfish", "octopus", "turtle", "satellite", "star", "comet"]:
		_check(PA, "creature " + kind, PA.make_creature_sheet(kind), pal)
	_check(PA, "shadow", PA.make_shadow_texture(), pal)
	_check(PA, "jet", PA.make_jet_texture("#68aed4"), pal)
	var SA = load("res://StageAssets.gd")
	if SA != null:
		for bio in ["alley", "study", "forest", "castle", "dock"]:
			_check(PA, "asset tiles " + bio, SA.tileset(bio), pal)
		for kind in ["anglerfish", "fish", "quasar", "black_hole", "planet", "rocket", "submarine"]:
			_check(PA, "asset creature " + kind, SA.creature(kind), pal)
		var sp2: Dictionary = PA.normalize_char({"name": "X", "archetype": "detective"})
		_check(PA, "asset actor detective", SA.actor_sheet(sp2), pal)
		print("StageAssets count=", SA.asset_count())
	print("ARTSELFTEST DONE")
	quit()
