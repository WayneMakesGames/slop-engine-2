extends Control
## PMD-style dialogue HUD (270x480 base space, bottom 108 px).
## Draws the double-bordered box, 64x64 animated-mouth portrait, typewriter
## text (word-boundary aware), blinking arrow and beat transition overlay.

const PA := preload("res://PixelArt.gd")
const StageAssets := preload("res://StageAssets.gd")

var active := false
var speaker := ""
var clean := ""
var mood := "talking"
var accent := Color("#ff2674")
var accent_ramp: Array = []
var lines: Array = []
var text_x := 84
var portrait_tex: Texture2D = null
var frames: Array = []
var total_chars := 0
var char_times: Array = []
var use_words := false
var type_start := 0.18
var type_span := 1.4
var visible_chars := 0
var show_arrow := false
var mouth_open := false
var last_t := 0.0
var fade_alpha := 0.0
var fade_color := Color(PA.BLACK_HEX)
var _y_text := 400


func _ready() -> void:
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	position = Vector2.ZERO
	size = Vector2(PA.BASE_W, PA.BASE_H)
	set_process(false)


func clear() -> void:
	active = false
	speaker = ""
	clean = ""
	lines.clear()
	char_times.clear()
	portrait_tex = null
	frames = []
	visible_chars = 0
	show_arrow = false
	mouth_open = false
	queue_redraw()


func set_fade(alpha: float, color_hex: String = "") -> void:
	fade_alpha = clampf(alpha, 0.0, 1.0)
	if color_hex != "":
		fade_color = Color(PA.snap_hex(color_hex))
	queue_redraw()


func configure(dialogue: Dictionary, spec: Dictionary, beat_start_abs: float, duration: float) -> void:
	var mode := "portrait"
	var use_portrait := bool(dialogue.get("portrait", true))
	if use_portrait and not spec.is_empty():
		mood = str(dialogue.get("mood", "talking")).strip_edges().to_lower()
		if not mood in PA.MOODS:
			mood = "talking"
		frames = StageAssets.portrait_frames(spec, mood)
		portrait_tex = frames[0] if frames.size() > 0 else null
		text_x = 84
	else:
		portrait_tex = null
		frames = []
		mood = "talking"
		text_x = 14
		mode = "plain"
	speaker = PA.clean_text(str(dialogue.get("speaker", spec.get("name", "")))).strip_edges()
	var raw_text := str(dialogue.get("text", dialogue.get("dialogue", "")))
	clean = PA.clean_text(raw_text)
	total_chars = clean.length()
	var max_chars := 28 if mode == "portrait" else 40
	lines = PA.wrap_text(clean, max_chars, 4)
	var acc_hex: String = PA.snap_hex(dialogue.get("accent", spec.get("accent", "#ff2674")))
	accent = Color(acc_hex)
	accent_ramp = PA.ramp_cols(acc_hex)
	_y_text = 386 if speaker != "" else 370
	# ---- WordBoundary driven typewriter ----
	var words: Array = dialogue.get("words", [])
	if not (words is Array):
		words = []
	var offset: float = float(dialogue.get("time_offset", beat_start_abs))
	char_times.clear()
	use_words = false
	if words.size() > 0 and total_chars > 0:
		var times: Array = []
		times.resize(total_chars)
		for i in range(total_chars):
			times[i] = -1.0
		var cursor := 0
		var matched := 0
		for w in words:
			if not (w is Array) or w.size() < 3:
				continue
			var ws := maxf(0.0, float(w[0]) - offset)
			var we := maxf(ws, float(w[1]) - offset)
			var token := PA.clean_text(str(w[2])).strip_edges()
			if token == "":
				continue
			var idx := clean.find(token, cursor)
			if idx < 0:
				idx = clean.find(token)
			if idx < 0:
				continue
			matched += 1
			var n := token.length()
			for k in range(n):
				times[idx + k] = ws + (we - ws) * float(k) / float(maxi(1, n))
			cursor = idx + n
		if matched > 0:
			use_words = true
			var last := 0.0
			for i in range(total_chars):
				if float(times[i]) < 0.0:
					times[i] = last
				else:
					last = float(times[i])
			char_times = times
		type_start = 0.18
		type_span = minf(1.8, maxf(0.45, duration - 0.65))
	else:
		type_start = 0.18
		type_span = minf(1.8, maxf(0.45, duration - 0.65))
	active = total_chars > 0 or speaker != "" or bool(dialogue.get("force", false))
	update(0.0)


func update(t: float) -> void:
	last_t = t
	if not active:
		return
	var vis_n := 0
	var talking_now := false
	if total_chars > 0:
		if use_words:
			for i in range(total_chars):
				if float(char_times[i]) <= t:
					vis_n += 1
				else:
					break
		elif t >= type_start:
			vis_n = int((t - type_start) / type_span * float(total_chars + 1))
		vis_n = clampi(vis_n, 0, total_chars)
		talking_now = vis_n > 0 and vis_n < total_chars
	visible_chars = vis_n
	show_arrow = total_chars > 0 and vis_n >= total_chars
	mouth_open = talking_now and mood == "talking" and fmod(t * 7.0, 1.0) < 0.55
	if frames.size() >= 2:
		portrait_tex = frames[1] if mouth_open else frames[0]
	queue_redraw()


const HUD_Y := 356.0
const HUD_BOTTOM := 474.0


func _rect(x: float, y: float, w: float, h: float, c: Color) -> void:
	draw_rect(Rect2(x, y, w, h), c)


func _draw() -> void:
	if active:
		_draw_box()
	if fade_alpha > 0.001:
		var fc := Color(fade_color.r, fade_color.g, fade_color.b, fade_alpha)
		draw_rect(Rect2(0, 0, PA.BASE_W, PA.BASE_H), fc)


func _draw_box() -> void:
	## PMD dialogue HUD occupying the hard band y 356..474 (never lower).
	var bk := Color(PA.BLACK_HEX)
	var wh := Color(PA.WHITE_HEX)
	var panel := Color("#002859")
	var line_c := Color("#234975")
	var dy := HUD_Y
	# accent header strip (highlight + accent rows + dark edge + black seam)
	_rect(0, dy, 270, 4, accent)
	_rect(0, dy, 270, 1, accent_ramp[0])
	_rect(0, dy + 3, 270, 1, accent_ramp[2])
	_rect(0, dy + 4, 270, 1, bk)
	# PMD double border: black outer, white frame, deep-blue panel, inset line
	_rect(3, dy + 5, 264, 111, bk)
	_rect(4, dy + 6, 262, 109, wh)
	_rect(5, dy + 7, 260, 107, panel)
	_rect(9, dy + 11, 250, 1, line_c)
	_rect(9, dy + 110, 250, 1, line_c)
	_rect(8, dy + 12, 1, 98, line_c)
	_rect(261, dy + 12, 1, 98, line_c)
	for p in [[7, dy + 10], [262, dy + 10], [7, dy + 111], [262, dy + 111]]:
		_rect(p[0], p[1], 1, 1, accent_ramp[0])
	# portrait box (64x64 CC0 portrait frame)
	if portrait_tex != null:
		_rect(7, dy + 16, 71, 71, bk)
		_rect(7, dy + 16, 71, 1, line_c)
		_rect(7, dy + 86, 71, 1, line_c)
		_rect(7, dy + 16, 1, 71, line_c)
		_rect(77, dy + 16, 1, 71, line_c)
		draw_texture(portrait_tex, Vector2(10, dy + 19))
	# speaker name row
	if speaker != "":
		_rect(text_x - 4, dy + 14, 1, 1, accent_ramp[0])
		_rect(text_x - 2, dy + 15, 3, 3, accent)
		PA.draw_pixel_text(self, text_x + 1, dy + 12, speaker, bk, 1)
		PA.draw_pixel_text(self, text_x, dy + 11, speaker, accent, 1)
		_rect(text_x, dy + 21, 258 - text_x, 1, line_c)
		_rect(256, dy + 21, 1, 1, accent_ramp[0])
		_rect(258, dy + 21, 1, 1, accent_ramp[0])
	# typewriter-clipped pre-wrapped lines
	var remaining := visible_chars
	var shown: Array = []
	for ln in lines:
		if remaining <= 0:
			break
		var s := str(ln)
		if remaining >= s.length():
			shown.append(s)
			remaining -= s.length() + 1
		else:
			shown.append(s.substr(0, remaining))
			remaining = 0
	for i in range(shown.size()):
		var ly := _y_text + i * 11
		if ly + 7 > int(HUD_BOTTOM) - 8:
			break
		PA.draw_pixel_text(self, text_x + 1, ly + 1, str(shown[i]), bk, 1)
		PA.draw_pixel_text(self, text_x, ly, str(shown[i]), wh, 1)
	# blinking down arrow
	if show_arrow and fmod(last_t * 2.2, 1.0) < 0.66:
		var ax := 250.0
		var ay := dy + 96.0
		for row in range(6):
			_rect(ax + row, ay + row, 10 - row * 2, 1, accent)
		_rect(ax + 1, ay, 6, 1, wh)
		_rect(ax + 4, ay + 5, 1, 1, accent_ramp[2])
	# bottom seam exactly on the band edge
	_rect(0, HUD_BOTTOM - 1.0, 270, 1, bk)
