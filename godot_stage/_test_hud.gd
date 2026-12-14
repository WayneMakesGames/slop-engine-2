extends SceneTree
## Self-test: the HUD typewriter must reveal every WordBoundary token by its exact
## boundary end time (sentence-literal sync check for the emitted stage script).
##
## Usage: godot --headless --path godot_stage --script res://_test_hud.gd [-- res://stage_script.json]

const PA := preload("res://PixelArt.gd")
const HUD := preload("res://StageHud.gd")


func _initialize() -> void:
	var path := "res://stage_script.json"
	for a in OS.get_cmdline_user_args():
		if str(a).ends_with(".json"):
			path = str(a)
	if not FileAccess.file_exists(path):
		print("HUDTEST SKIP no file ", path)
		quit(0)
		return
	var f := FileAccess.open(path, FileAccess.READ)
	var data = JSON.parse_string(f.get_as_text())
	if not (data is Dictionary):
		print("HUDTEST FAIL bad json")
		quit(1)
		return
	var cast: Dictionary = data.get("cast", {})
	var beats: Array = data.get("beats", [])
	var hud = HUD.new()
	root.add_child(hud)
	var bad := 0
	var checked := 0
	for bi in range(beats.size()):
		var beat: Dictionary = beats[bi]
		var dlg: Dictionary = beat.get("dialogue", {})
		var spec: Dictionary = {}
		var sid := str(dlg.get("speaker_id", ""))
		if cast.has(sid):
			spec = PA.normalize_char(cast[sid])
		hud.clear()
		hud.configure(dlg, spec, float(beat.get("start", 0.0)), float(beat.get("duration", 1.0)))
		var offset := float(dlg.get("time_offset", beat.get("start", 0.0)))
		var words: Array = dlg.get("words", [])
		if words.size() > 0 and not hud.use_words:
			print("HUDTEST beat ", bi, " WordBoundary tokens did not match dialogue text")
			bad += 1
		var cursor := 0
		for w in words:
			if not (w is Array) or w.size() < 3:
				continue
			var tok := PA.clean_text(str(w[2])).strip_edges()
			if tok == "":
				continue
			var idx: int = hud.clean.find(tok, cursor)
			if idx < 0:
				idx = hud.clean.find(tok)
			if idx < 0:
				print("HUDTEST beat ", bi, " token not in clean text: ", tok)
				bad += 1
				continue
			cursor = idx + tok.length()
			var t_rel: float = maxf(0.0, float(w[1]) - offset) + 0.001
			hud.update(t_rel)
			checked += 1
			if hud.visible_chars < idx + tok.length():
				print("HUDTEST beat ", bi, " early reveal at ", t_rel, " token=", tok,
					" visible=", hud.visible_chars, " need=", idx + tok.length())
				bad += 1
		hud.update(maxf(0.0, float(beat.get("duration", 1.0)) - 0.01))
		if hud.total_chars > 0 and hud.visible_chars < hud.total_chars:
			print("HUDTEST beat ", bi, " text incomplete at beat end: ", hud.visible_chars, "/", hud.total_chars)
			bad += 1
		print("HUDTEST beat ", bi, " use_words=", hud.use_words, " chars=", hud.visible_chars, "/", hud.total_chars)
	print("HUDTEST DONE checked=", checked, " bad=", bad)
	quit(1 if bad > 0 else 0)
