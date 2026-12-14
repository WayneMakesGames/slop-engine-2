extends RefCounted
## Texture resolver: real PNGs dropped into `shared/assets/` win, otherwise
## PixelArt.gd generates the Bubblegum-16 texture procedurally.
##
## Override filenames (first match wins, case-sensitive on purpose):
##   backdrop_<biome>.png / biome_<biome>.png / <biome>.png
##   actor_<name>.png / actor_<archetype>.png        (160x54, 4 frames, 40x54 each)
##   portrait_<name>_<mood>.png / portrait_<archetype>_<mood>.png / portrait_<archetype>.png
##   prop_<prop>.png / <prop>.png                    (24x26)
##   particle_<shape>.png                            (dot/bubble/streak/soft/ember/rain/spark)
##   planet_<style>.png                              (earth/sun/moon/gas/planet)
##   light.png                                       (64x64 radial falloff mask)

const PA := preload("res://PixelArt.gd")

static var _cache: Dictionary = {}
static var _dir: String = ""


static func assets_dir() -> String:
	if _dir == "":
		var root := ProjectSettings.globalize_path("res://")
		_dir = root.path_join("../shared/assets").simplify_path()
	return _dir


static func _slug(raw) -> String:
	return PA.normalize_biome(raw).replace(" ", "_").to_lower()


static func _load_png(path: String) -> Texture2D:
	if not FileAccess.file_exists(path):
		return null
	var img: Image = Image.load_from_file(path)
	if img == null:
		return null
	return ImageTexture.create_from_image(img)


static func _find(keys: Array) -> Texture2D:
	var base := assets_dir()
	for k in keys:
		var name := str(k)
		if name == "":
			continue
		var tex := _load_png(base.path_join(name))
		if tex != null:
			return tex
	return null


static func _cache_get(key: String) -> Texture2D:
	if _cache.has(key):
		return _cache[key]
	return null


static func backdrop(biome) -> Texture2D:
	var b: String = PA.normalize_biome(biome)
	var key := "backdrop:" + b
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["backdrop_" + b + ".png", "biome_" + b + ".png", b + ".png"])
	if tex == null:
		tex = PA.make_backdrop(b)
	_cache[key] = tex
	return tex


static func actor_sheet(spec: Dictionary) -> Texture2D:
	var arch: String = spec.get("archetype", "civilian")
	var nm: String = _slug(spec.get("name", ""))
	var key := "actor:" + arch + ":" + nm
	if _cache.has(key):
		return _cache[key]
	var keys: Array = []
	if nm != "":
		keys.append("actor_" + nm + ".png")
		keys.append(nm + "_sheet.png")
	keys.append("actor_" + arch + ".png")
	keys.append(arch + "_sheet.png")
	var tex := _find(keys)
	if tex == null:
		tex = PA.make_actor_sheet(spec)
	_cache[key] = tex
	return tex


static func portrait_frames(spec: Dictionary, mood: String = "talking") -> Array:
	var arch: String = spec.get("archetype", "civilian")
	var nm: String = _slug(spec.get("name", ""))
	var m: String = mood.to_lower()
	if not m in PA.MOODS:
		m = "talking"
	var key := "portrait:" + arch + ":" + nm + ":" + m
	if _cache.has(key):
		# return a copy: StageHud owns (and clears) the array it receives
		return (_cache[key] as Array).duplicate()
	var keys: Array = []
	if nm != "":
		keys.append("portrait_" + nm + "_" + m + ".png")
		keys.append("portrait_" + nm + ".png")
	keys.append("portrait_" + arch + "_" + m + ".png")
	keys.append("portrait_" + arch + ".png")
	keys.append(arch + "_" + m + ".png")
	var tex := _find(keys)
	var frames: Array = []
	if tex != null:
		frames = [tex, tex]
	else:
		frames = PA.make_portrait_frames(spec, m)
	_cache[key] = frames.duplicate()
	return frames


static func prop_texture(prop, accent_hex: String = "#ffd100", primary_hex: String = "#ffd100", secondary_hex: String = "#430067") -> Texture2D:
	var raw := str(prop if prop != null else "").strip_edges().to_lower()
	var p: String = PA.PROP_ALIASES.get(raw, raw if raw in PA.PROPS else raw)
	var key := "prop:" + p
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["prop_" + p + ".png", p + ".png"])
	if tex == null:
		tex = PA.make_prop_texture(p, accent_hex, primary_hex, secondary_hex)
	_cache[key] = tex
	return tex


static func particle(shape: String) -> Texture2D:
	var key := "particle:" + shape
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["particle_" + shape + ".png", "p_" + shape + ".png"])
	if tex == null:
		tex = PA.make_particle_texture(shape)
	_cache[key] = tex
	return tex


static func planet(radius: int, base_hex: String, style: String = "planet") -> Texture2D:
	var st := style.strip_edges().to_lower()
	if st == "":
		st = "planet"
	var key := "planet:" + st + ":" + str(radius) + ":" + PA.snap_hex(base_hex)
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["planet_" + st + ".png", st + ".png"])
	if tex == null:
		tex = PA.make_planet_texture(radius, base_hex, st)
	_cache[key] = tex
	return tex


static func light() -> Texture2D:
	var key := "light"
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["light.png", "light_mask.png"])
	if tex == null:
		tex = PA.make_light_texture()
	_cache[key] = tex
	return tex


static func tileset(biome) -> Texture2D:
	## 8x4 atlas of 40x30 isometric tiles (shared/assets/tiles_<biome>.png wins).
	var b: String = PA.normalize_biome(biome)
	var key := "tiles:" + b
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["tiles_" + b + ".png", "tileset_" + b + ".png"])
	if tex == null:
		tex = PA.make_tileset(b)
	_cache[key] = tex
	return tex


static func creature(kind: String) -> Texture2D:
	## 4-frame horizontal creature/subject sheet (shared/assets/creature_<kind>.png wins).
	var k: String = kind.strip_edges().to_lower()
	var key := "creature:" + k
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["creature_" + k + ".png", "subject_" + k + ".png", k + ".png"])
	if tex == null:
		tex = PA.make_creature_sheet(k)
	_cache[key] = tex
	return tex


static func shadow() -> Texture2D:
	var key := "shadow"
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["shadow.png"])
	if tex == null:
		tex = PA.make_shadow_texture()
	_cache[key] = tex
	return tex


static func jet(hex: String = "#68aed4") -> Texture2D:
	var key := "jet:" + PA.snap_hex(hex)
	if _cache.has(key):
		return _cache[key]
	var tex := _find(["jet.png"])
	if tex == null:
		tex = PA.make_jet_texture(PA.snap_hex(hex))
	_cache[key] = tex
	return tex


static func manifest() -> Dictionary:
	var p := assets_dir().path_join("manifest.json")
	if not FileAccess.file_exists(p):
		return {}
	var f := FileAccess.open(p, FileAccess.READ)
	if f == null:
		return {}
	var parsed = JSON.parse_string(f.get_as_text())
	return parsed if parsed is Dictionary else {}


static func asset_count() -> int:
	var n := 0
	var d := DirAccess.open(assets_dir())
	if d == null:
		return 0
	for sub in d.get_directories():
		var sd := DirAccess.open(assets_dir().path_join(sub))
		if sd != null:
			for fn in sd.get_files():
				if fn.to_lower().ends_with(".png"):
					n += 1
	for fn in d.get_files():
		if fn.to_lower().ends_with(".png"):
			n += 1
	return n
