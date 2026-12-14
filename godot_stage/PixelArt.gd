extends RefCounted
## Bubblegum-16 procedural pixel-art factory for the Godot cutscene stage.
## Every texture is generated in GDScript with NEAREST-crisp palette-exact pixels,
## unless a real sprite sheet is dropped into shared/assets/.

const BASE_W := 270
const BASE_H := 480
const HUD_Y := 356
const IMG_W := 460
const IMG_H := 760
const BG_OX := 95
const BG_OY := 140

const PALETTE_HEX: Array = [
	"#16171a", "#7f0622", "#d62411", "#ff8426", "#ffd100", "#fafdff",
	"#ff80a4", "#ff2674", "#94216a", "#430067", "#234975", "#68aed4",
	"#bfff3c", "#10d275", "#007899", "#002859",
]
const BLACK_HEX := "#16171a"
const WHITE_HEX := "#fafdff"
const RAMPS_HEX := {
	"#16171a": ["#234975", "#16171a", "#16171a"],
	"#7f0622": ["#d62411", "#7f0622", "#430067"],
	"#d62411": ["#ff8426", "#d62411", "#7f0622"],
	"#ff8426": ["#ffd100", "#ff8426", "#d62411"],
	"#ffd100": ["#fafdff", "#ffd100", "#ff8426"],
	"#fafdff": ["#fafdff", "#fafdff", "#68aed4"],
	"#ff80a4": ["#fafdff", "#ff80a4", "#ff2674"],
	"#ff2674": ["#ff80a4", "#ff2674", "#94216a"],
	"#94216a": ["#ff2674", "#94216a", "#430067"],
	"#430067": ["#94216a", "#430067", "#16171a"],
	"#234975": ["#68aed4", "#234975", "#002859"],
	"#68aed4": ["#fafdff", "#68aed4", "#234975"],
	"#bfff3c": ["#fafdff", "#bfff3c", "#10d275"],
	"#10d275": ["#bfff3c", "#10d275", "#007899"],
	"#007899": ["#68aed4", "#007899", "#002859"],
	"#002859": ["#234975", "#002859", "#16171a"],
}
const ARCH_DEFAULTS := {
	"detective": {"primary": "#7f0622", "secondary": "#430067", "skin": "#ff8426", "accent": "#ffd100", "prop": "lamp"},
	"shadow_figure": {"primary": "#16171a", "secondary": "#430067", "skin": "#94216a", "accent": "#bfff3c", "prop": ""},
	"scientist": {"primary": "#fafdff", "secondary": "#68aed4", "skin": "#ff80a4", "accent": "#bfff3c", "prop": "flask"},
	"soldier": {"primary": "#234975", "secondary": "#68aed4", "skin": "#ff8426", "accent": "#d62411", "prop": "sword"},
	"king": {"primary": "#94216a", "secondary": "#7f0622", "skin": "#ff80a4", "accent": "#ffd100", "prop": "chest"},
	"civilian": {"primary": "#007899", "secondary": "#68aed4", "skin": "#ffd100", "accent": "#ff8426", "prop": ""},
}
const ARCH_ALIASES := {
	"ripper": "shadow_figure", "killer": "shadow_figure", "villain": "shadow_figure",
	"suspect": "shadow_figure", "ghost": "shadow_figure", "assassin": "shadow_figure",
	"cloak": "shadow_figure", "wraith": "shadow_figure",
	"investigator": "detective", "police": "detective", "inspector": "detective", "reporter": "detective",
	"doctor": "scientist", "professor": "scientist", "engineer": "scientist", "researcher": "scientist", "astronomer": "scientist",
	"guard": "soldier", "knight": "soldier", "warrior": "soldier", "general": "soldier",
	"queen": "king", "royal": "king", "monarch": "king", "ruler": "king",
	"person": "civilian", "villager": "civilian", "astronaut": "civilian", "pilot": "civilian", "child": "civilian",
}
const PROP_ALIASES := {
	"lantern": "lamp", "streetlamp": "lamp", "torch": "lamp",
	"envelope": "letter", "note": "letter", "scroll": "letter", "paper": "letter",
	"fruit": "apple", "explosive": "bomb", "tome": "book", "journal": "book", "diary": "book",
	"treasure": "chest", "box": "chest", "blade": "sword", "knife": "sword", "dagger": "sword",
	"skeleton": "skull", "bone": "skull", "money": "coin", "gold": "coin", "medal": "coin",
	"potion": "flask", "vial": "flask", "bottle": "flask",
}
const PROPS := ["lamp", "letter", "apple", "bomb", "book", "chest", "sword", "skull", "coin", "flask"]
const MOODS := ["talking", "shocked", "smug", "deadpan"]
const BIOME_ALIASES := {
	"street": "alley", "city": "alley", "london": "alley", "fog": "alley", "alleyway": "alley",
	"space": "cosmos", "cosmic": "cosmos", "nebula": "cosmos", "quasar": "cosmos", "galaxy": "cosmos", "stars": "cosmos", "void": "cosmos",
	"abyss": "ocean", "underwater": "ocean", "deep_sea": "ocean", "sea": "ocean", "trench": "ocean", "lake": "ocean",
	"library": "study", "lab": "study", "laboratory": "study", "office": "study", "desk": "study", "classroom": "study",
	"woods": "forest", "jungle": "forest", "trees": "forest", "clearing": "forest",
	"dungeon": "castle", "throne": "castle", "throne_room": "castle", "fortress": "castle",
	"harbor": "dock", "harbour": "dock", "pier": "dock", "ship": "dock", "port": "dock",
	"microscope": "micro", "cell": "micro", "atomic": "micro", "molecule": "micro", "petri": "micro",
}

const FONT_5X7 := {
	"A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
	"C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
	"E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
	"G": "01110 10001 10000 10111 10001 10001 01110", "H": "10001 10001 10001 11111 10001 10001 10001",
	"I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
	"K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
	"M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 11001 10101 10011 10001 10001 10001",
	"O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
	"Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
	"S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
	"U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
	"W": "10001 10001 10001 10101 10101 11011 10001", "X": "10001 10001 01010 00100 01010 10001 10001",
	"Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
	"0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
	"2": "01110 10001 00001 00010 00100 01000 11111", "3": "11110 00001 00001 01110 00001 00001 11110",
	"4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
	"6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
	"8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
	" ": "00000 00000 00000 00000 00000 00000 00000", ".": "00000 00000 00000 00000 00000 00100 00100",
	",": "00000 00000 00000 00000 00000 00100 01000", "!": "00100 00100 00100 00100 00100 00000 00100",
	"?": "01110 10001 00001 00010 00100 00000 00100", "'": "00100 00100 00000 00000 00000 00000 00000",
	"\"": "01010 01010 00000 00000 00000 00000 00000", "-": "00000 00000 00000 11111 00000 00000 00000",
	":": "00000 00100 00000 00000 00100 00000 00000", ";": "00000 00100 00000 00000 00100 01000 00000",
	"/": "00001 00001 00010 00100 01000 10000 10000", "(": "00010 00100 01000 01000 01000 00100 00010",
	")": "01000 00100 00010 00010 00010 00100 01000", "+": "00000 00100 00100 11111 00100 00100 00000",
	"=": "00000 00000 11111 00000 11111 00000 00000", "%": "11001 11010 00010 00100 01000 01011 10011",
	"&": "01100 10010 10100 01000 10101 10010 01101", "*": "00000 10101 01110 11111 01110 10101 00000",
	"<": "00010 00100 01000 10000 01000 00100 00010", ">": "01000 00100 00010 00001 00010 00100 01000",
	"_": "00000 00000 00000 00000 00000 00000 11111", "#": "01010 01010 11111 01010 11111 01010 01010",
	"@": "01110 10001 10111 10101 10111 10000 01110", "[": "01110 01000 01000 01000 01000 01000 01110",
	"]": "01110 00010 00010 00010 00010 00010 01110", "$": "00100 01111 10100 01110 00101 11110 00100",
	"^": "00100 01010 10001 00000 00000 00000 00000", "|": "00100 00100 00100 00100 00100 00100 00100",
	"~": "00000 00000 01000 10101 00010 00000 00000",
}

static var _font_rows: Dictionary = {}
static var _palette_rgb: Array = []


static func col(hex: String) -> Color:
	return Color(hex)


static func _ensure_font() -> void:
	if not _font_rows.is_empty():
		return
	for k in FONT_5X7:
		var rows: Array = []
		for r in str(FONT_5X7[k]).split(" "):
			rows.append(str(r).bin_to_int())
		_font_rows[k] = rows
	if _palette_rgb.is_empty():
		for h in PALETTE_HEX:
			_palette_rgb.append(Color(h))


static func h01(i: int, salt: int = 1) -> float:
	return fposmod(sin(float(i) * 12.9898 + float(salt) * 78.233) * 43758.5453, 1.0)


static func snap_hex(raw, fallback: String = "#fafdff") -> String:
	_ensure_font()
	var c := Color(fallback)
	if raw is String:
		var s: String = str(raw).strip_edges().to_lower()
		if s.length() == 4 and s.begins_with("#"):
			s = "#" + s[1] + s[1] + s[2] + s[2] + s[3] + s[3]
		if s.length() == 6 and not s.begins_with("#"):
			s = "#" + s
		if s.length() == 7 and s.begins_with("#"):
			c = Color(s)
	elif raw is Array and raw.size() >= 3:
		c = Color(float(raw[0]) / 255.0, float(raw[1]) / 255.0, float(raw[2]) / 255.0)
	var best: String = PALETTE_HEX[0]
	var best_d := 1.0e30
	for i in range(_palette_rgb.size()):
		var p: Color = _palette_rgb[i]
		var dr: float = p.r - c.r
		var dg: float = p.g - c.g
		var db: float = p.b - c.b
		var d: float = dr * dr * 2.0 + dg * dg * 4.0 + db * db * 3.0
		if d < best_d:
			best_d = d
			best = PALETTE_HEX[i]
	return best


static func ramp(hex: String) -> Array:
	var mid := snap_hex(hex)
	if RAMPS_HEX.has(mid):
		return RAMPS_HEX[mid]
	return [WHITE_HEX, mid, BLACK_HEX]


static func ramp_cols(hex: String) -> Array:
	var out: Array = []
	for h in ramp(hex):
		out.append(Color(h))
	return out


static func normalize_biome(name) -> String:
	var s := str(name if name != null else "").strip_edges().to_lower().replace("-", "_").replace(" ", "_")
	if s in ["cosmos", "alley", "ocean", "castle", "study", "forest", "dock", "micro"]:
		return s
	if BIOME_ALIASES.has(s):
		return BIOME_ALIASES[s]
	for b in ["cosmos", "alley", "ocean", "castle", "study", "forest", "dock", "micro"]:
		if s.contains(b):
			return b
	return "cosmos"


static func _raw_color(spec: Dictionary, names: Array) -> String:
	for n in names:
		if spec.has(n) and spec[n] != null:
			var v = spec[n]
			if (v is String and str(v).strip_edges() != "") or (v is Array and v.size() >= 3):
				return snap_hex(v)
	for container in ["palette", "colors", "colours"]:
		if spec.has(container) and spec[container] is Dictionary:
			var sub: Dictionary = spec[container]
			for n in names:
				if sub.has(n) and sub[n] != null:
					var v = sub[n]
					if (v is String and str(v).strip_edges() != "") or (v is Array and v.size() >= 3):
						return snap_hex(v)
	return ""


static func normalize_char(raw) -> Dictionary:
	var d: Dictionary = raw if raw is Dictionary else {}
	var arch_raw := str(d.get("archetype", d.get("role", d.get("type", "civilian")))).strip_edges().to_lower()
	var arch: String = ARCH_ALIASES.get(arch_raw, arch_raw if ARCH_DEFAULTS.has(arch_raw) else "civilian")
	var defs: Dictionary = ARCH_DEFAULTS[arch]
	var out: Dictionary = d.duplicate(true)
	var nm := str(d.get("name", d.get("speaker", "FIGURA"))).strip_edges()
	out["name"] = nm if nm != "" else "FIGURA"
	out["archetype"] = arch
	for key in ["primary", "secondary", "skin", "accent"]:
		var aliases: Array = [key]
		if key == "primary":
			aliases = ["primary", "primary_color", "primaryColor", "main", "coat"]
		elif key == "secondary":
			aliases = ["secondary", "secondary_color", "secondaryColor", "alt", "trim"]
		elif key == "skin":
			aliases = ["skin", "skin_tone", "skinTone", "face"]
		elif key == "accent":
			aliases = ["accent", "accent_color", "accentColor", "highlight"]
		var found := _raw_color(d, aliases)
		out[key] = found if found != "" else snap_hex(defs[key])
	var prop_raw = d.get("prop", defs.get("prop", ""))
	var prop_clean := str(prop_raw if prop_raw != null else "").strip_edges().to_lower()
	var prop: String = PROP_ALIASES.get(prop_clean, prop_clean if prop_clean in PROPS else "")
	out["prop"] = prop
	var em_raw = d.get("emote", null)
	var em := str(em_raw).strip_edges() if em_raw != null else ""
	if em == "." or em == ".." or em.to_lower() == "dots":
		em = "..."
	if not em in ["!", "?", "..."]:
		em = ""
	out["emote"] = em
	out["scale"] = 1.0
	return out


static func clean_text(text: String) -> String:
	var s := text
	for pair in [["…", "..."], ["—", "-"], ["–", "-"], ["’", "'"], ["‘", "'"], ["“", "\""], ["”", "\""], ["•", "*"], ["\n", " "], ["\t", " "]]:
		s = s.replace(pair[0], pair[1])
	s = s.to_upper()
	var out := ""
	for ch in s:
		out += ch if FONT_5X7.has(ch) else "?"
	return out


static func wrap_text(text: String, max_chars: int = 28, max_lines: int = 4) -> Array:
	var s := str(text if text != null else "").replace("\r", "").replace("\n", " ")
	var words := s.split(" ", false)
	var lines: Array = []
	var cur := ""
	for w in words:
		var word := str(w)
		if cur == "":
			cur = word
		elif cur.length() + 1 + word.length() <= max_chars:
			cur += " " + word
		else:
			lines.append(cur)
			cur = word
		if lines.size() >= max_lines:
			break
	if cur != "" and lines.size() < max_lines:
		lines.append(cur)
	return lines


static func draw_pixel_text(canvas: CanvasItem, x: float, y: float, text: String, color: Color, scale: int = 1) -> void:
	_ensure_font()
	var cx := int(round(x))
	var cy := int(round(y))
	var cleaned := str(text).to_upper()
	for raw_ch in cleaned:
		var ch := str(raw_ch)
		if not FONT_5X7.has(ch):
			ch = "?"
		var rows: Array = _font_rows[ch]
		for ry in range(7):
			var bits: int = rows[ry]
			for rx in range(5):
				if bits & (1 << (4 - rx)) != 0:
					canvas.draw_rect(Rect2(cx + rx * scale, cy + ry * scale, scale, scale), color)
		cx += 6 * scale


# ---------------------------------------------------------------------------
# Low-level pixel image helpers (all coordinates are integer pixels).
# ---------------------------------------------------------------------------

const BAYER4 := [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]


static func irect(img: Image, x: int, y: int, w: int, h: int, c: Color) -> void:
	var x0: int = maxi(0, x)
	var y0: int = maxi(0, y)
	var x1: int = mini(img.get_width(), x + w)
	var y1: int = mini(img.get_height(), y + h)
	if x1 <= x0 or y1 <= y0:
		return
	img.fill_rect(Rect2i(x0, y0, x1 - x0, y1 - y0), c)


static func iellipse(img: Image, cx: int, cy: int, rx: int, ry: int, c: Color) -> void:
	if rx <= 0 or ry <= 0:
		return
	var y0: int = maxi(0, cy - ry)
	var y1: int = mini(img.get_height() - 1, cy + ry)
	var x0: int = maxi(0, cx - rx)
	var x1: int = mini(img.get_width() - 1, cx + rx)
	var irx := 1.0 / float(rx)
	var iry := 1.0 / float(ry)
	for yy in range(y0, y1 + 1):
		var dy: float = float(yy - cy) * iry
		for xx in range(x0, x1 + 1):
			var dx: float = float(xx - cx) * irx
			if dx * dx + dy * dy <= 1.0:
				img.set_pixel(xx, yy, c)


static func idither_ellipse(img: Image, cx: int, cy: int, rx: int, ry: int, c: Color, density: float = 0.5, inner: float = 0.0) -> void:
	if rx <= 0 or ry <= 0:
		return
	var y0: int = maxi(0, cy - ry)
	var y1: int = mini(img.get_height() - 1, cy + ry)
	var x0: int = maxi(0, cx - rx)
	var x1: int = mini(img.get_width() - 1, cx + rx)
	var irx := 1.0 / float(rx)
	var iry := 1.0 / float(ry)
	for yy in range(y0, y1 + 1):
		var dy: float = float(yy - cy) * iry
		for xx in range(x0, x1 + 1):
			var dx: float = float(xx - cx) * irx
			var d2: float = dx * dx + dy * dy
			if d2 > 1.0:
				continue
			var d: float = sqrt(d2)
			if d < inner:
				continue
			var radial: float = 1.0 - (d - inner) / maxf(0.000001, 1.0 - inner)
			var thresh: int = int(16.0 * clampf(radial * density, 0.0, 1.0) + 0.5)
			if BAYER4[(yy & 3) * 4 + (xx & 3)] < thresh:
				img.set_pixel(xx, yy, c)


static func auto_outline(img: Image, outline_hex: String = BLACK_HEX) -> void:
	var src: Image = img.duplicate()
	var oc := Color(outline_hex)
	var w := img.get_width()
	var h := img.get_height()
	for y in range(h):
		for x in range(w):
			if src.get_pixel(x, y).a > 0.01:
				continue
			var hit := false
			if x > 0 and src.get_pixel(x - 1, y).a > 0.01:
				hit = true
			elif x + 1 < w and src.get_pixel(x + 1, y).a > 0.01:
				hit = true
			elif y > 0 and src.get_pixel(x, y - 1).a > 0.01:
				hit = true
			elif y + 1 < h and src.get_pixel(x, y + 1).a > 0.01:
				hit = true
			if hit:
				img.set_pixel(x, y, oc)


static func tex_from_image(img: Image) -> ImageTexture:
	return ImageTexture.create_from_image(img)


# ---------------------------------------------------------------------------
# Utility textures: light mask, particles, orbit rings, planets.
# ---------------------------------------------------------------------------

static func make_light_texture() -> ImageTexture:
	var size := 64
	var img := Image.create(size, size, false, Image.FORMAT_RGBA8)
	var half := (size - 1) * 0.5
	var wc := Color(WHITE_HEX)
	for y in range(size):
		for x in range(size):
			var dx: float = (float(x) - half) / half
			var dy: float = (float(y) - half) / half
			var d: float = sqrt(dx * dx + dy * dy)
			var a: float = clampf(1.0 - d, 0.0, 1.0)
			a = floor((a * a) * 8.0) / 8.0
			img.set_pixel(x, y, Color(wc.r, wc.g, wc.b, a))
	return ImageTexture.create_from_image(img)


static func make_particle_texture(shape: String = "dot") -> ImageTexture:
	var img: Image
	var wc := Color(WHITE_HEX)
	if shape == "bubble":
		img = Image.create(8, 8, false, Image.FORMAT_RGBA8)
		img.fill(Color(0, 0, 0, 0))
		var ring := Color(wc.r, wc.g, wc.b, 0.9)
		for p in [[2, 1], [3, 1], [4, 1], [5, 2], [6, 3], [6, 4], [5, 5], [4, 6], [3, 6], [2, 5], [1, 4], [1, 3], [1, 2], [2, 2]]:
			img.set_pixel(p[0], p[1], ring)
		img.set_pixel(2, 2, wc)
	elif shape == "streak":
		img = Image.create(3, 10, false, Image.FORMAT_RGBA8)
		img.fill(Color(0, 0, 0, 0))
		for y in range(10):
			var a := 1.0 - float(y) / 10.0
			img.set_pixel(1, y, Color(wc.r, wc.g, wc.b, a))
			if y < 5:
				img.set_pixel(0, y, Color(wc.r, wc.g, wc.b, a * 0.5))
				img.set_pixel(2, y, Color(wc.r, wc.g, wc.b, a * 0.5))
	elif shape == "soft":
		img = Image.create(9, 9, false, Image.FORMAT_RGBA8)
		img.fill(Color(0, 0, 0, 0))
		idither_ellipse(img, 4, 4, 4, 4, Color(wc.r, wc.g, wc.b, 0.7), 0.85)
		iellipse(img, 4, 4, 2, 2, Color(wc.r, wc.g, wc.b, 0.45))
	elif shape == "ember":
		img = Image.create(3, 3, false, Image.FORMAT_RGBA8)
		img.fill(Color(wc.r, wc.g, wc.b, 0.0))
		img.set_pixel(1, 1, wc)
		for q in [[1, 0], [0, 1], [2, 1], [1, 2]]:
			img.set_pixel(q[0], q[1], Color(wc.r, wc.g, wc.b, 0.7))
	elif shape == "rain":
		img = Image.create(2, 6, false, Image.FORMAT_RGBA8)
		img.fill(Color(wc.r, wc.g, wc.b, 0.0))
		for y in range(6):
			img.set_pixel(1, y, Color(wc.r, wc.g, wc.b, 0.75))
	elif shape == "spark":
		img = Image.create(3, 3, false, Image.FORMAT_RGBA8)
		img.fill(Color(wc.r, wc.g, wc.b, 0.0))
		img.set_pixel(1, 1, wc)
		for q in [[1, 0], [1, 2], [0, 1], [2, 1]]:
			img.set_pixel(q[0], q[1], Color(wc.r, wc.g, wc.b, 0.8))
	else:
		img = Image.create(4, 4, false, Image.FORMAT_RGBA8)
		img.fill(Color(0, 0, 0, 0))
		for y in range(4):
			for x in range(4):
				img.set_pixel(x, y, wc)
	return ImageTexture.create_from_image(img)


static func make_orbit_texture(rx: float, ry: float, color: Color) -> ImageTexture:
	var w: int = int(ceil(rx)) * 2 + 5
	var h: int = int(ceil(ry)) * 2 + 5
	var img := Image.create(w, h, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	var cx: float = float(w - 1) * 0.5
	var cy: float = float(h - 1) * 0.5
	var steps: int = 220
	for i in range(steps):
		var a: float = TAU * float(i) / float(steps)
		var px: int = int(round(cx + cos(a) * rx))
		var py: int = int(round(cy + sin(a) * ry))
		if px >= 0 and py >= 0 and px < w and py < h:
			var pcol := Color(color.r, color.g, color.b, 0.62 if sin(a) >= -0.15 else 0.28)
			img.set_pixel(px, py, pcol)
	return ImageTexture.create_from_image(img)


static func make_planet_texture(radius: int, base_hex: String, style: String = "planet") -> ImageTexture:
	var r: int = maxi(3, radius)
	var size: int = r * 2 + 4
	var img := Image.create(size, size, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	var cx: float = float(size - 1) * 0.5
	var cy: float = float(size - 1) * 0.5
	var cols := ramp_cols(base_hex)
	var hi: Color = cols[0]
	var mid: Color = cols[1]
	var sh: Color = cols[2]
	var oc := Color(BLACK_HEX)
	for y in range(size):
		for x in range(size):
			var dx: float = float(x) - cx
			var dy: float = float(y) - cy
			var d := sqrt(dx * dx + dy * dy)
			if d > float(r) + 0.25:
				continue
			var col := mid
			var ds := sqrt((dx - float(r) * 0.36) * (dx - float(r) * 0.36) + (dy - float(r) * 0.32) * (dy - float(r) * 0.32))
			if ds > float(r) * 0.72:
				col = sh
			if style == "earth":
				if h01(x * 17 + y * 31, r) > 0.70 and d < float(r) * 0.78:
					col = Color("#10d275") if h01(x + y, 9) > 0.35 else Color("#007899")
				if h01(x * 5 + y * 13, 4) > 0.90:
					col = Color(WHITE_HEX)
			elif style == "sun":
				if d > float(r) * 0.62 and dx + dy > 0.0:
					col = Color("#ff8426")
				if d < float(r) * 0.35:
					col = Color(WHITE_HEX)
			elif style == "moon":
				if h01(x * 7 + y * 11, 3) > 0.84 and d < float(r) * 0.65:
					col = sh
			elif style == "gas":
				if int(floor((float(y) + 2.0) / 3.0)) % 2 == 0:
					col = cols[0] if h01(y, 5) > 0.3 else mid
			var dh: float = sqrt((dx + float(r) * 0.30) * (dx + float(r) * 0.30) + (dy + float(r) * 0.34) * (dy + float(r) * 0.34))
			if dh < float(r) * 0.34 and style != "sun":
				col = hi
			if d > float(r) - 0.9:
				col = oc
			img.set_pixel(x, y, col)
	return ImageTexture.create_from_image(img)


# ---------------------------------------------------------------------------
# 4-frame character sprite sheet (40x54 per frame, hframes=4) + separate props.
# ---------------------------------------------------------------------------

const ACTOR_FRAME_W := 40
const ACTOR_FRAME_H := 54


static func make_actor_sheet(spec: Dictionary) -> ImageTexture:
	# 8 directional rows (N, NE, E, SE, S, SW, W, NW) x 4 walk frames (160x432)
	var img := Image.create(ACTOR_FRAME_W * 4, ACTOR_FRAME_H * 8, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for d in range(8):
		for f in range(4):
			var fr := Image.create(ACTOR_FRAME_W, ACTOR_FRAME_H, false, Image.FORMAT_RGBA8)
			fr.fill(Color(0, 0, 0, 0))
			_draw_actor_frame(fr, 0, f, spec)
			auto_outline(fr)
			_dir_variant(fr, d, spec)
			img.blit_rect(fr, Rect2i(0, 0, ACTOR_FRAME_W, ACTOR_FRAME_H),
				Vector2i(f * ACTOR_FRAME_W, d * ACTOR_FRAME_H))
	return ImageTexture.create_from_image(img)


static func _fill_face(fr: Image, x0: int, y0: int, x1: int, y1: int, col: Color) -> void:
	for y in range(maxi(0, y0), mini(fr.get_height(), y1)):
		for x in range(maxi(0, x0), mini(fr.get_width(), x1)):
			if fr.get_pixel(x, y).a > 0.05:
				fr.set_pixel(x, y, col)


static func _dir_variant(fr: Image, d: int, spec: Dictionary) -> void:
	# d: 0=N 1=NE 2=E 3=SE 4=S 5=SW 6=W 7=NW (base art is the S front view)
	if d == 4:
		return
	var sec := ramp_cols(spec["secondary"])
	var skn := ramp_cols(spec["skin"])
	var pri := ramp_cols(spec["primary"])
	var acc := ramp_cols(spec["accent"])
	var hair: Color = pri[1] if str(spec["archetype"]) == "shadow_figure" else sec[1]
	if d == 0:
		_fill_face(fr, 12, 10, 28, 22, hair)
		irect(fr, 13, 21, 14, 2, acc[2])
	elif d == 1 or d == 7:
		if d == 1:
			_fill_face(fr, 12, 10, 21, 22, hair)
			_fill_face(fr, 21, 14, 27, 18, hair)
		else:
			_fill_face(fr, 19, 10, 28, 22, hair)
			_fill_face(fr, 13, 14, 19, 18, hair)
	elif d == 2 or d == 6:
		if d == 2:
			_fill_face(fr, 12, 10, 18, 22, hair)
			_fill_face(fr, 15, 14, 18, 18, skn[1])
			irect(fr, 28, 16, 2, 3, skn[1])
		else:
			_fill_face(fr, 22, 10, 28, 22, hair)
			_fill_face(fr, 22, 14, 25, 18, skn[1])
			irect(fr, 10, 16, 2, 3, skn[1])
	elif d == 3 or d == 5:
		if d == 3:
			_fill_face(fr, 15, 14, 19, 18, skn[1])
		else:
			_fill_face(fr, 21, 14, 25, 18, skn[1])


static func _draw_actor_frame(img: Image, fx: int, f: int, spec: Dictionary) -> void:
	var pri := ramp_cols(spec["primary"])
	var sec := ramp_cols(spec["secondary"])
	var skn := ramp_cols(spec["skin"])
	var acc := ramp_cols(spec["accent"])
	var blk := Color(BLACK_HEX)
	var wht := Color(WHITE_HEX)
	var arch: String = spec["archetype"]
	var step: int = [1, 0, -1, 0][f]
	var bob: int = [0, -1, 0, -1][f]
	var arm: int = [1, 0, -1, 0][f]

	# legs + shoes
	irect(img, fx + 14 + step, 37 + bob, 5, 10, sec[2])
	irect(img, fx + 21 - step, 37 + bob, 5, 10, sec[1])
	irect(img, fx + 13 + step, 46 + bob, 7, 3, blk)
	irect(img, fx + 20 - step, 46 + bob, 7, 3, blk)
	irect(img, fx + 14 + step, 46 + bob, 4, 1, sec[1])
	irect(img, fx + 21 - step, 46 + bob, 4, 1, sec[0])

	# coat / torso
	irect(img, fx + 11, 22 + bob, 18, 16, pri[1])
	irect(img, fx + 11, 22 + bob, 18, 2, pri[0])
	irect(img, fx + 25, 24 + bob, 4, 14, pri[2])
	if arch == "shadow_figure":
		irect(img, fx + 9, 35 + bob, 22, 9, pri[1])
		irect(img, fx + 9, 41 + bob, 5, 4, pri[2])
		irect(img, fx + 16, 43 + bob, 5, 3, pri[2])
		irect(img, fx + 25, 41 + bob, 6, 4, pri[2])
	else:
		irect(img, fx + 9, 34 + bob, 22, 8, pri[1])
		irect(img, fx + 9, 39 + bob, 22, 3, pri[2])
		irect(img, fx + 19, 34 + bob, 2, 8, pri[2])
		if arch == "detective" or arch == "king":
			irect(img, fx + 9, 36 + bob, 22, 1, acc[2])

	# accent scarf, belt, buttons
	irect(img, fx + 17, 22 + bob, 4, 9, acc[1])
	irect(img, fx + 17, 22 + bob, 4, 2, acc[0])
	irect(img, fx + 16, 30 + bob, 6, 2, acc[2])
	irect(img, fx + 11, 32 + bob, 18, 2, sec[2])
	irect(img, fx + 19, 32 + bob, 2, 2, acc[1])
	irect(img, fx + 22, 26 + bob, 1, 1, acc[0])
	irect(img, fx + 22, 29 + bob, 1, 1, acc[0])

	# arms + hands
	irect(img, fx + 7, 23 + bob + arm, 4, 11, pri[1])
	irect(img, fx + 7, 23 + bob + arm, 4, 2, pri[0])
	irect(img, fx + 8, 34 + bob + arm, 4, 3, skn[1])
	irect(img, fx + 29, 23 + bob - arm, 4, 11, pri[2])
	irect(img, fx + 29, 33 + bob - arm, 4, 3, skn[1])

	# head / face
	if arch == "shadow_figure":
		irect(img, fx + 11, 6 + bob, 18, 14, pri[1])
		irect(img, fx + 13, 4 + bob, 14, 4, pri[1])
		irect(img, fx + 11, 8 + bob, 4, 9, pri[0])
		irect(img, fx + 15, 12 + bob, 10, 8, blk)
		irect(img, fx + 17, 15 + bob, 2, 2, acc[1])
		irect(img, fx + 23, 15 + bob, 2, 2, acc[1])
		irect(img, fx + 14, 20 + bob, 12, 3, pri[2])
	else:
		irect(img, fx + 13, 10 + bob, 14, 12, skn[1])
		irect(img, fx + 13, 10 + bob, 14, 2, skn[0])
		irect(img, fx + 25, 13 + bob, 2, 8, skn[2])
		irect(img, fx + 12, 15 + bob, 2, 3, skn[1])
		irect(img, fx + 27, 15 + bob, 2, 3, skn[2])
		irect(img, fx + 16, 15 + bob, 2, 2, blk)
		irect(img, fx + 23, 15 + bob, 2, 2, blk)
		irect(img, fx + 17, 14 + bob, 1, 1, wht)
		irect(img, fx + 24, 14 + bob, 1, 1, wht)
		irect(img, fx + 19, 19 + bob, 4, 1, skn[2])

		if arch == "detective":
			irect(img, fx + 15, 4 + bob, 10, 6, sec[1])
			irect(img, fx + 16, 3 + bob, 8, 2, sec[0])
			irect(img, fx + 15, 8 + bob, 10, 2, acc[1])
			irect(img, fx + 10, 9 + bob, 20, 2, sec[2])
			irect(img, fx + 13, 11 + bob, 3, 3, sec[2])
			irect(img, fx + 24, 11 + bob, 3, 3, sec[2])
		elif arch == "scientist":
			irect(img, fx + 12, 8 + bob, 16, 4, sec[1])
			irect(img, fx + 12, 8 + bob, 5, 3, sec[0])
			irect(img, fx + 14, 5 + bob, 4, 3, sec[1])
			irect(img, fx + 22, 6 + bob, 3, 2, sec[0])
			irect(img, fx + 15, 14 + bob, 5, 3, wht)
			irect(img, fx + 22, 14 + bob, 5, 3, wht)
			irect(img, fx + 18, 15 + bob, 2, 1, sec[2])
			irect(img, fx + 16, 15 + bob, 2, 2, blk)
			irect(img, fx + 23, 15 + bob, 2, 2, blk)
		elif arch == "soldier":
			irect(img, fx + 12, 6 + bob, 16, 6, sec[1])
			irect(img, fx + 13, 5 + bob, 14, 2, sec[0])
			irect(img, fx + 11, 10 + bob, 18, 2, sec[2])
			irect(img, fx + 19, 2 + bob, 3, 5, acc[1])
			irect(img, fx + 13, 12 + bob, 4, 4, sec[2])
			irect(img, fx + 23, 12 + bob, 4, 4, sec[2])
		elif arch == "king":
			irect(img, fx + 13, 5 + bob, 14, 4, acc[1])
			irect(img, fx + 13, 2 + bob, 2, 4, acc[1])
			irect(img, fx + 19, 1 + bob, 2, 5, acc[0])
			irect(img, fx + 25, 2 + bob, 2, 4, acc[1])
			irect(img, fx + 19, 5 + bob, 2, 2, Color("#d62411"))
			irect(img, fx + 14, 19 + bob, 4, 4, acc[0])
			irect(img, fx + 24, 19 + bob, 4, 4, acc[0])
		else:
			irect(img, fx + 12, 8 + bob, 16, 4, sec[1])
			irect(img, fx + 13, 6 + bob, 7, 3, sec[0])
			irect(img, fx + 24, 9 + bob, 4, 3, sec[2])


static func make_prop_texture(prop: String, accent_hex: String = "#ffd100", primary_hex: String = "#ffd100", secondary_hex: String = "#430067") -> ImageTexture:
	var img := Image.create(24, 26, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	var wh := Color(WHITE_HEX)
	var bk := Color(BLACK_HEX)
	var gd := Color("#ffd100")
	var red := Color("#d62411")
	var org := Color("#ff8426")
	var blu := Color("#68aed4")
	var dblu := Color("#234975")
	var grn := Color("#10d275")
	var lgrn := Color("#bfff3c")
	var pur := Color("#94216a")
	var dpur := Color("#430067")
	var acc := Color(accent_hex)
	var pri := Color(primary_hex)
	var sec := Color(secondary_hex)
	match prop:
		"lamp":
			irect(img, 10, 10, 2, 13, dpur)
			irect(img, 7, 22, 8, 2, dpur)
			irect(img, 6, 4, 10, 8, org)
			irect(img, 7, 5, 8, 6, gd)
			irect(img, 9, 6, 3, 4, wh)
			irect(img, 6, 3, 10, 2, sec)
			irect(img, 6, 11, 10, 1, sec)
			irect(img, 12, 8, 1, 1, wh)
		"letter":
			irect(img, 4, 7, 16, 11, wh)
			irect(img, 4, 7, 16, 1, blu)
			irect(img, 5, 8, 7, 1, blu)
			irect(img, 11, 12, 6, 1, blu)
			irect(img, 11, 12, 1, 6, blu)
			irect(img, 12, 14, 3, 3, red)
			irect(img, 4, 17, 16, 1, dblu)
		"apple":
			iellipse(img, 11, 14, 7, 6, red)
			iellipse(img, 9, 12, 3, 2, org)
			irect(img, 8, 11, 2, 1, wh)
			irect(img, 11, 6, 1, 4, Color("#7f0622"))
			iellipse(img, 14, 7, 3, 2, grn)
			irect(img, 13, 7, 2, 1, lgrn)
		"bomb":
			iellipse(img, 11, 15, 7, 7, bk)
			iellipse(img, 9, 13, 2, 2, dblu)
			irect(img, 8, 11, 1, 1, wh)
			irect(img, 12, 6, 2, 3, dblu)
			irect(img, 14, 4, 3, 2, org)
			irect(img, 16, 3, 2, 2, gd)
			irect(img, 17, 2, 1, 1, wh)
		"book":
			irect(img, 4, 7, 16, 12, pur)
			irect(img, 6, 9, 14, 8, wh)
			irect(img, 4, 7, 3, 12, dpur)
			irect(img, 11, 9, 2, 8, acc)
			irect(img, 14, 11, 4, 1, blu)
			irect(img, 14, 13, 4, 1, blu)
			irect(img, 15, 7, 5, 1, pri)
		"chest":
			irect(img, 3, 9, 18, 11, sec)
			irect(img, 3, 9, 18, 3, pri)
			irect(img, 3, 12, 18, 2, Color("#ffd100"))
			irect(img, 10, 9, 4, 11, Color("#ffd100"))
			irect(img, 11, 14, 2, 3, bk)
			irect(img, 4, 17, 16, 1, bk)
			irect(img, 5, 8, 3, 1, Color("#ff8426"))
		"sword":
			irect(img, 11, 2, 2, 15, blu)
			irect(img, 10, 3, 1, 12, wh)
			irect(img, 12, 4, 1, 11, Color("#fafdff"))
			irect(img, 7, 16, 10, 2, gd)
			irect(img, 11, 18, 2, 5, sec)
			irect(img, 10, 23, 4, 2, gd)
		"skull":
			iellipse(img, 12, 11, 7, 6, wh)
			irect(img, 7, 13, 10, 6, wh)
			irect(img, 8, 18, 8, 2, Color("#68aed4"))
			irect(img, 8, 11, 3, 3, bk)
			irect(img, 14, 11, 3, 3, bk)
			irect(img, 12, 14, 1, 2, bk)
			irect(img, 9, 17, 1, 2, bk)
			irect(img, 12, 17, 1, 2, bk)
			irect(img, 15, 17, 1, 2, bk)
		"coin":
			iellipse(img, 12, 13, 7, 7, gd)
			iellipse(img, 12, 13, 5, 5, org)
			iellipse(img, 12, 13, 4, 4, gd)
			irect(img, 8, 9, 2, 2, wh)
			irect(img, 12, 11, 1, 5, org)
			irect(img, 11, 13, 3, 1, org)
		"flask":
			irect(img, 11, 4, 3, 6, wh)
			irect(img, 9, 3, 7, 2, blu)
			iellipse(img, 12, 15, 6, 6, wh)
			iellipse(img, 12, 16, 5, 5, grn)
			iellipse(img, 12, 17, 4, 3, lgrn)
			irect(img, 8, 10, 8, 2, wh)
			irect(img, 9, 14, 1, 1, wh)
			irect(img, 14, 16, 1, 1, wh)
			irect(img, 10, 19, 1, 1, org)
		_:
			iellipse(img, 12, 13, 6, 6, acc)
			irect(img, 10, 10, 2, 2, wh)
	auto_outline(img)
	return ImageTexture.create_from_image(img)


# ---------------------------------------------------------------------------
# 64x64 animated-mouth PMD-style dialogue portrait (two frames: closed/open).
# ---------------------------------------------------------------------------

static func _pblock(img: Image, x: int, y: int, w: int, h: int, c: Color) -> void:
	irect(img, x + 2, y, w - 4, h, c)
	irect(img, x, y + 2, w, h - 4, c)


static func make_portrait_frames(spec: Dictionary, mood: String = "talking") -> Array:
	var frames: Array = []
	for mouth_open in [false, true]:
		frames.append(ImageTexture.create_from_image(_draw_portrait_image(spec, mood, mouth_open)))
	return frames


static func _draw_portrait_image(spec: Dictionary, mood: String, mouth_open: bool) -> Image:
	var img := Image.create(64, 64, false, Image.FORMAT_RGBA8)
	var pri := ramp_cols(spec["primary"])
	var sec := ramp_cols(spec["secondary"])
	var skn := ramp_cols(spec["skin"])
	var acc := ramp_cols(spec["accent"])
	var blk := Color(BLACK_HEX)
	var wht := Color(WHITE_HEX)
	var arch: String = spec["archetype"]
	if not mood in MOODS:
		mood = "talking"
	# backdrop: deep secondary ramp + dithered accent halo
	img.fill(sec[2] if arch != "shadow_figure" else Color("#430067"))
	idither_ellipse(img, 32, 32, 30, 30, acc[1], 0.16)
	irect(img, 0, 0, 64, 2, acc[2])
	irect(img, 2, 2, 3, 1, acc[0])
	irect(img, 59, 2, 3, 1, acc[0])
	# shoulders + collar (outlined silhouette first)
	_pblock(img, 4, 49, 56, 18, blk)
	_pblock(img, 6, 51, 52, 16, pri[1])
	irect(img, 8, 53, 48, 3, pri[0])
	irect(img, 12, 57, 40, 8, pri[2])
	irect(img, 26, 50, 12, 14, acc[1])
	irect(img, 28, 51, 8, 10, acc[0])
	irect(img, 30, 54, 4, 8, acc[2])
	irect(img, 22, 52, 4, 12, sec[1])
	irect(img, 38, 52, 4, 12, sec[1])
	# neck
	irect(img, 26, 43, 12, 9, blk)
	irect(img, 27, 43, 10, 8, skn[2])
	irect(img, 31, 45, 4, 5, skn[1])
	# head silhouette + face
	if arch == "shadow_figure":
		_pblock(img, 14, 7, 36, 38, blk)
		_pblock(img, 17, 11, 30, 32, pri[1])
		irect(img, 20, 20, 24, 22, blk)
		irect(img, 17, 13, 5, 24, pri[0])
		irect(img, 22, 42, 20, 4, pri[2])
		irect(img, 24, 26, 5, 3, acc[1])
		irect(img, 36, 26, 5, 3, acc[1])
		irect(img, 25, 26, 2, 1, wht)
		irect(img, 37, 26, 2, 1, wht)
		irect(img, 28 if mouth_open else 27, 36, 9 if mouth_open else 10, 3 if mouth_open else 1, acc[2])
		if mouth_open:
			irect(img, 30, 38, 5, 2, acc[1])
		return img
	_pblock(img, 14, 11, 36, 36, blk)
	_pblock(img, 16, 13, 32, 32, skn[1])
	irect(img, 18, 15, 14, 4, skn[0])
	irect(img, 20, 14, 8, 2, skn[0])
	irect(img, 44, 22, 4, 18, skn[2])
	irect(img, 40, 41, 8, 3, skn[2])
	irect(img, 12, 26, 4, 10, blk)
	irect(img, 13, 27, 3, 8, skn[2])
	irect(img, 48, 26, 4, 10, blk)
	irect(img, 48, 27, 3, 8, skn[2])
	irect(img, 20, 35, 4, 2, Color("#ff80a4"))
	irect(img, 40, 35, 4, 2, Color("#ff80a4"))
	# headgear / hair per archetype
	if arch == "detective":
		irect(img, 10, 14, 44, 5, blk)
		irect(img, 11, 15, 42, 3, sec[1])
		irect(img, 12, 16, 40, 1, sec[0])
		_pblock(img, 17, 4, 30, 12, blk)
		_pblock(img, 19, 6, 26, 10, sec[1])
		irect(img, 21, 6, 18, 3, sec[0])
		irect(img, 19, 11, 26, 3, acc[1])
		irect(img, 20, 11, 24, 1, acc[0])
		irect(img, 16, 20, 4, 12, sec[2])
		irect(img, 44, 20, 4, 12, sec[2])
		irect(img, 20, 17, 8, 2, sec[2])
	elif arch == "scientist":
		_pblock(img, 14, 7, 36, 12, blk)
		_pblock(img, 16, 8, 32, 10, sec[1])
		irect(img, 18, 8, 18, 4, sec[0])
		irect(img, 20, 4, 6, 5, sec[1])
		irect(img, 34, 5, 6, 4, sec[0])
		irect(img, 42, 9, 5, 8, sec[1])
		irect(img, 16, 19, 4, 14, sec[1])
		irect(img, 44, 19, 4, 12, sec[2])
		irect(img, 20, 25, 12, 8, blk)
		irect(img, 32, 27, 4, 2, blk)
		irect(img, 36, 25, 12, 8, blk)
		irect(img, 22, 27, 8, 4, wht)
		irect(img, 38, 27, 8, 4, wht)
		irect(img, 24, 27, 2, 2, sec[0])
		irect(img, 40, 27, 2, 2, sec[0])
	elif arch == "soldier":
		_pblock(img, 12, 6, 40, 16, blk)
		_pblock(img, 14, 8, 36, 13, sec[1])
		irect(img, 17, 9, 22, 4, sec[0])
		irect(img, 12, 18, 40, 4, sec[2])
		irect(img, 28, 4, 8, 6, acc[1])
		irect(img, 30, 5, 4, 4, acc[0])
		irect(img, 14, 22, 4, 9, sec[2])
		irect(img, 46, 22, 4, 9, sec[2])
	elif arch == "king":
		_pblock(img, 15, 9, 34, 10, blk)
		_pblock(img, 17, 10, 30, 8, acc[1])
		for cx in [17, 26, 35, 43]:
			irect(img, cx, 3, 5, 9, blk)
			irect(img, cx + 1, 4, 3, 8, acc[1])
		irect(img, 26, 4, 3, 2, acc[0])
		irect(img, 30, 10, 4, 4, Color("#d62411"))
		irect(img, 39, 10, 4, 4, Color("#007899"))
		irect(img, 20, 18, 24, 4, acc[1])
		irect(img, 20, 18, 24, 1, acc[0])
		irect(img, 18, 36, 8, 4, acc[0])
		irect(img, 38, 36, 8, 4, acc[0])
		irect(img, 22, 44, 20, 4, wht)
	else:
		_pblock(img, 13, 8, 38, 13, blk)
		_pblock(img, 15, 9, 34, 10, sec[1])
		irect(img, 17, 9, 14, 4, sec[0])
		irect(img, 43, 12, 6, 10, sec[2])
		irect(img, 15, 18, 4, 8, sec[1])

	# eyes + brows
	var brow_col: Color = sec[2]
	if mood == "shocked":
		irect(img, 21, 25, 10, 8, wht)
		irect(img, 33, 25, 10, 8, wht)
		irect(img, 24, 27, 4, 5, blk)
		irect(img, 36, 27, 4, 5, blk)
		irect(img, 25, 27, 1, 2, wht)
		irect(img, 37, 27, 1, 2, wht)
		irect(img, 20, 21, 10, 2, brow_col)
		irect(img, 34, 21, 10, 2, brow_col)
	elif mood == "smug":
		irect(img, 22, 28, 8, 4, wht)
		irect(img, 34, 28, 8, 4, wht)
		irect(img, 25, 28, 4, 4, blk)
		irect(img, 37, 28, 4, 4, blk)
		irect(img, 22, 26, 9, 2, brow_col)
		irect(img, 34, 26, 9, 2, brow_col)
		irect(img, 21, 26, 2, 3, brow_col)
	elif mood == "deadpan":
		irect(img, 22, 29, 8, 3, wht)
		irect(img, 34, 29, 8, 3, wht)
		irect(img, 25, 29, 4, 3, blk)
		irect(img, 37, 29, 4, 3, blk)
		irect(img, 21, 26, 10, 2, brow_col)
		irect(img, 33, 26, 10, 2, brow_col)
	else:
		irect(img, 22, 27, 8, 6, wht)
		irect(img, 34, 27, 8, 6, wht)
		irect(img, 25, 28, 4, 4, blk)
		irect(img, 37, 28, 4, 4, blk)
		irect(img, 25, 28, 1, 2, wht)
		irect(img, 37, 28, 1, 2, wht)
		irect(img, 21, 23, 10, 2, brow_col)
		irect(img, 33, 23, 10, 2, brow_col)

	# animated mouth per mood
	if mood == "deadpan":
		irect(img, 26, 38, 12, 2, blk)
		if mouth_open:
			irect(img, 28, 38, 8, 4, blk)
			irect(img, 30, 40, 4, 2, Color("#d62411"))
	elif mood == "shocked":
		if mouth_open:
			irect(img, 26, 36, 12, 10, blk)
			irect(img, 28, 40, 8, 5, Color("#d62411"))
			irect(img, 30, 42, 4, 3, Color("#ff80a4"))
			irect(img, 28, 37, 8, 2, wht)
		else:
			irect(img, 28, 38, 8, 4, blk)
			irect(img, 30, 40, 4, 2, Color("#d62411"))
	elif mood == "smug":
		irect(img, 26, 38, 8, 2, blk)
		irect(img, 34, 37, 4, 2, blk)
		if mouth_open:
			irect(img, 28, 38, 10, 4, blk)
			irect(img, 36, 38, 3, 2, wht)
			irect(img, 30, 40, 6, 2, Color("#d62411"))
	else:
		irect(img, 26, 38, 12, 2, blk)
		if mouth_open:
			irect(img, 26, 38, 12, 7, blk)
			irect(img, 28, 39, 8, 2, wht)
			irect(img, 29, 42, 6, 3, Color("#d62411"))
			irect(img, 31, 43, 2, 1, Color("#ff80a4"))
	return img


# ---------------------------------------------------------------------------
# 460x760 biome backdrops, ordered-dithered with the 4x4 Bayer matrix.
# ---------------------------------------------------------------------------

static func dither_vgrad(img: Image, stops: Array, y0: int = 0, y1: int = -1) -> void:
	if y1 < 0:
		y1 = img.get_height()
	var cols: Array = []
	for s in stops:
		cols.append(Color(s))
	if cols.is_empty():
		return
	if cols.size() == 1:
		irect(img, 0, y0, img.get_width(), y1 - y0, cols[0])
		return
	var span: int = maxi(1, y1 - y0 - 1)
	var w := img.get_width()
	for y in range(y0, y1):
		var t: float = float(y - y0) / float(span) * float(cols.size() - 1)
		var i: int = clampi(int(floor(t)), 0, cols.size() - 2)
		var f: float = clampf(t - float(i), 0.0, 1.0)
		var c0: Color = cols[i]
		var c1: Color = cols[i + 1]
		for x in range(w):
			var b: int = BAYER4[(y & 3) * 4 + (x & 3)]
			img.set_pixel(x, y, c1 if f * 16.0 > float(b) else c0)


static func _stars(img: Image, x0: int, y0: int, x1: int, y1: int, count: int, salt: int = 1) -> void:
	var palette := [Color(WHITE_HEX), Color("#68aed4"), Color("#ffd100"), Color("#ff80a4")]
	for i in range(count):
		var sx: int = x0 + int(h01(i * 7 + 1, salt) * float(maxi(1, x1 - x0)))
		var sy: int = y0 + int(h01(i * 13 + 5, salt + 11) * float(maxi(1, y1 - y0)))
		var c: Color = palette[i % 4]
		if sx < 0 or sy < 0 or sx >= img.get_width() or sy >= img.get_height():
			continue
		img.set_pixel(sx, sy, c)
		if h01(i * 3 + 2, salt + 23) > 0.88:
			irect(img, sx - 1, sy, 3, 1, c)
			irect(img, sx, sy - 1, 1, 3, c)


static func _window_grid(img: Image, x: int, y: int, w: int, h: int, step_x: int, step_y: int, salt: int) -> void:
	var lit := [Color("#ffd100"), Color("#ff8426"), Color("#fafdff")]
	for wy in range(y, y + h, step_y):
		for wx in range(x, x + w, step_x):
			if h01(wx * 7 + wy * 13, salt) > 0.62:
				irect(img, wx, wy, 3, 4, lit[int(h01(wx + wy, salt + 3) * 3.0) % 3])


static func make_backdrop(biome: String = "cosmos") -> ImageTexture:
	var b: String = normalize_biome(biome)
	var img := Image.create(IMG_W, IMG_H, false, Image.FORMAT_RGBA8)
	img.fill(Color(BLACK_HEX))
	if b == "cosmos":
		_draw_cosmos_bg(img)
	elif b == "alley":
		_draw_alley_bg(img)
	elif b == "ocean":
		_draw_ocean_bg(img)
	elif b == "study":
		_draw_study_bg(img)
	elif b == "forest":
		_draw_forest_bg(img)
	elif b == "castle":
		_draw_castle_bg(img)
	elif b == "dock":
		_draw_dock_bg(img)
	else:
		_draw_micro_bg(img)
	return ImageTexture.create_from_image(img)


static func _draw_cosmos_bg(img: Image) -> void:
	dither_vgrad(img, ["#002859", "#16171a", "#430067", "#16171a", "#16171a"], 0, IMG_H)
	idither_ellipse(img, 170, 300, 170, 110, Color("#94216a"), 0.55)
	idither_ellipse(img, 340, 260, 170, 100, Color("#007899"), 0.48)
	idither_ellipse(img, 250, 430, 200, 95, Color("#430067"), 0.62)
	idither_ellipse(img, 170, 312, 64, 38, Color("#ff2674"), 0.42)
	idither_ellipse(img, 344, 262, 60, 34, Color("#68aed4"), 0.34)
	_stars(img, 0, 0, IMG_W, IMG_H, 260, 41)
	# big banded gas giant with a tilted ring
	iellipse(img, 352, 214, 34, 34, Color("#234975"))
	iellipse(img, 352, 214, 28, 28, Color("#68aed4"))
	iellipse(img, 346, 208, 16, 14, Color("#fafdff"))
	irect(img, 330, 204, 44, 3, Color("#234975"))
	irect(img, 330, 214, 44, 2, Color("#234975"))
	irect(img, 330, 224, 44, 3, Color("#234975"))
	irect(img, 306, 213, 92, 2, Color("#bfff3c"))
	irect(img, 314, 208, 76, 1, Color("#bfff3c"))
	irect(img, 314, 219, 76, 1, Color("#ffd100"))
	iellipse(img, 104, 208, 8, 8, Color("#ff80a4"))
	irect(img, 101, 205, 3, 3, Color("#fafdff"))
	iellipse(img, 216, 556, 12, 12, Color("#10d275"))
	iellipse(img, 213, 552, 4, 4, Color("#bfff3c"))
	irect(img, 120, 520, 6, 6, Color("#ffd100"))
	irect(img, 390, 500, 4, 4, Color("#ff80a4"))


static func _draw_alley_bg(img: Image) -> void:
	dither_vgrad(img, ["#16171a", "#002859", "#430067", "#234975", "#16171a"], 0, 580)
	irect(img, 0, 580, IMG_W, 180, Color("#16171a"))
	# moon + halo + stars
	iellipse(img, 328, 196, 24, 24, Color("#ffd100"))
	iellipse(img, 324, 192, 19, 19, Color("#fafdff"))
	idither_ellipse(img, 328, 196, 62, 62, Color("#ffd100"), 0.30)
	_stars(img, 0, 0, IMG_W, 300, 90, 7)
	# far skyline
	var far_cols := [Color("#16171a"), Color("#002859"), Color("#430067")]
	var bx: int = -10
	var i: int = 0
	while bx < IMG_W:
		var bw: int = 26 + int(h01(i * 5 + 3, 12) * 34.0)
		var bh: int = 70 + int(h01(i * 11 + 1, 19) * 120.0)
		irect(img, bx, 590 - bh, bw, bh, far_cols[i % 3])
		if i % 2 == 0:
			irect(img, bx + bw / 2, 590 - bh - 16, 3, 16, far_cols[i % 3])
		_window_grid(img, bx + 5, 590 - bh + 8, bw - 8, bh - 14, 11, 15, i + 30)
		bx += bw + 4
		i += 1
	# near building silhouettes on the left & right
	irect(img, 0, 300, 118, 292, Color("#16171a"))
	irect(img, 104, 330, 46, 262, Color("#16171a"))
	irect(img, 360, 250, 110, 342, Color("#16171a"))
	irect(img, 332, 360, 50, 232, Color("#16171a"))
	_window_grid(img, 18, 330, 76, 230, 16, 20, 55)
	_window_grid(img, 378, 286, 74, 270, 16, 20, 77)
	irect(img, 360, 250, 110, 5, Color("#430067"))
	irect(img, 0, 300, 118, 5, Color("#430067"))
	# street haze + cobbles
	idither_ellipse(img, 235, 590, 230, 56, Color("#234975"), 0.50)
	idither_ellipse(img, 150, 622, 190, 42, Color("#68aed4"), 0.22)
	for cy in range(596, IMG_H, 14):
		for cx in range(0, IMG_W, 14):
			if h01(cx * 3 + cy * 7, 91) > 0.55:
				irect(img, cx + int(h01(cx + cy, 4) * 4.0), cy, 6, 2, Color("#002859"))
				irect(img, cx + 2, cy + 5, 2, 1, Color("#234975"))
	# wet cobblestone reflections of the moon
	for ry in range(606, 700, 6):
		var rw: int = 18 - (ry - 606) / 8
		irect(img, 320 - rw, ry, rw * 2, 2, Color("#ffd100") if ry % 12 == 0 else Color("#7f0622"))


static func _draw_ocean_bg(img: Image) -> void:
	dither_vgrad(img, ["#007899", "#007899", "#234975", "#002859", "#16171a"], 0, IMG_H)
	idither_ellipse(img, 130, 160, 80, 240, Color("#68aed4"), 0.24)
	idither_ellipse(img, 310, 130, 90, 260, Color("#68aed4"), 0.18)
	idither_ellipse(img, 430, 210, 70, 230, Color("#234975"), 0.35)
	# surface caustics
	for i in range(26):
		var cx: int = int(h01(i * 5 + 1, 3) * float(IMG_W))
		var cy: int = 150 + int(h01(i * 9 + 2, 8) * 230.0)
		irect(img, cx, cy, 8 + i % 7, 2, Color("#68aed4") if i % 3 else Color("#bfff3c"))
	# marine snow / suspended specks
	for i in range(130):
		var sx: int = int(h01(i * 3 + 4, 21) * float(IMG_W))
		var sy: int = int(h01(i * 11 + 7, 29) * 600.0)
		img.set_pixel(sx, sy, Color("#68aed4") if i % 4 else Color("#fafdff"))
	# seafloor dunes
	iellipse(img, 80, 720, 150, 80, Color("#002859"))
	iellipse(img, 260, 740, 190, 75, Color("#002859"))
	iellipse(img, 430, 710, 140, 90, Color("#002859"))
	iellipse(img, 160, 760, 220, 70, Color("#16171a"))
	iellipse(img, 370, 770, 220, 70, Color("#16171a"))
	# hydrothermal chimney cluster
	for cx in [88, 112, 384]:
		var hh: int = 54 if cx != 112 else 78
		irect(img, cx, 660 - hh, 16, hh + 20, Color("#16171a"))
		irect(img, cx + 2, 666 - hh, 4, hh, Color("#7f0622"))
		irect(img, cx + 10, 672 - hh, 3, hh, Color("#94216a"))
		idither_ellipse(img, cx + 8, 640 - hh, 16, 26, Color("#ff2674"), 0.30)
	# kelp forest
	for kx in [40, 60, 200, 226, 318, 342, 420]:
		var tall: int = 150 + int(h01(kx, 17) * 130.0)
		for s in range(0, tall, 8):
			var off: int = int(round(sin(float(s) * 0.16 + float(kx)) * 5.0))
			irect(img, kx + off, 720 - s, 3, 9, Color("#007899") if s % 16 == 0 else Color("#10d275"))
			if s % 24 == 0:
				irect(img, kx + off + 3, 720 - s, 5, 3, Color("#bfff3c"))
	# glowing anemones / coral fans
	for i in range(14):
		var ax: int = 16 + int(h01(i * 7 + 2, 33) * float(IMG_W - 30))
		var ay: int = 626 + int(h01(i * 5 + 9, 37) * 80.0)
		irect(img, ax, ay, 2, 10, Color("#94216a"))
		iellipse(img, ax, ay - 2, 5, 3, Color("#ff2674"))
		img.set_pixel(ax, ay - 3, Color("#ffd100"))
	# a lost anchor on the seabed
	irect(img, 268, 628, 4, 54, Color("#234975"))
	irect(img, 268, 628, 4, 3, Color("#68aed4"))
	irect(img, 256, 632, 28, 4, Color("#68aed4"))
	iellipse(img, 270, 686, 24, 14, Color("#234975"))
	iellipse(img, 270, 682, 16, 8, Color("#16171a"))
	irect(img, 246, 676, 5, 14, Color("#68aed4"))
	irect(img, 290, 676, 5, 14, Color("#68aed4"))


static func _draw_study_bg(img: Image) -> void:
	dither_vgrad(img, ["#16171a", "#430067", "#7f0622", "#430067", "#16171a"], 0, 540)
	for x in range(0, IMG_W, 46):
		irect(img, x, 0, 2, 420, Color("#430067"))
		irect(img, x + 3, 0, 1, 420, Color("#94216a"))
	irect(img, 0, 408, IMG_W, 8, Color("#94216a"))
	irect(img, 0, 416, IMG_W, 6, Color("#16171a"))
	irect(img, 0, 422, IMG_W, 98, Color("#430067"))
	for x in range(-40, IMG_W, 60):
		irect(img, x, 422, 2, 98, Color("#16171a"))
		irect(img, x + 2, 422, 1, 98, Color("#94216a"))
	# night window
	irect(img, 286, 168, 128, 164, Color("#7f0622"))
	irect(img, 292, 174, 116, 152, Color("#002859"))
	irect(img, 348, 174, 4, 152, Color("#7f0622"))
	irect(img, 292, 248, 116, 4, Color("#7f0622"))
	iellipse(img, 384, 202, 12, 12, Color("#fafdff"))
	idither_ellipse(img, 384, 202, 36, 36, Color("#68aed4"), 0.24)
	_stars(img, 294, 176, 406, 324, 26, 61)
	idither_ellipse(img, 350, 360, 130, 60, Color("#ff8426"), 0.18)
	# tall bookshelf
	irect(img, 118, 142, 164, 280, Color("#16171a"))
	irect(img, 122, 146, 156, 272, Color("#430067"))
	var book_cols := [Color("#7f0622"), Color("#94216a"), Color("#007899"), Color("#234975"), Color("#d62411"), Color("#ffd100"), Color("#68aed4"), Color("#10d275")]
	for row in range(4):
		var sy: int = 150 + row * 66
		irect(img, 124, sy + 54, 152, 4, Color("#16171a"))
		var bxp: int = 126
		var bi: int = 0
		while bxp < 272:
			var bw: int = 6 + int(h01(row * 31 + bi * 7 + bxp, 13) * 9.0)
			var bh: int = 34 + int(h01(row * 17 + bi * 5 + bxp, 23) * 18.0)
			if h01(bxp * 3 + row, 7) > 0.16 and bxp + bw <= 274:
				var bc: Color = book_cols[(bi + row * 3) % book_cols.size()]
				irect(img, bxp, sy + 54 - bh, bw, bh, bc)
				irect(img, bxp, sy + 54 - bh, bw, 2, Color("#fafdff") if bi % 5 == 0 else bc)
				irect(img, bxp + 1, sy + 54 - bh + 8, bw - 2, 2, Color("#16171a"))
				if bi % 4 == 0:
					irect(img, bxp + bw / 2 - 1, sy + 54 - 10, 2, 2, Color("#ffd100"))
			bxp += bw + 1
			bi += 1
	# desktop + lamp pool
	irect(img, 0, 500, IMG_W, 16, Color("#94216a"))
	irect(img, 0, 500, IMG_W, 3, Color("#ff2674"))
	irect(img, 0, 516, IMG_W, 10, Color("#16171a"))
	irect(img, 0, 526, IMG_W, 24, Color("#430067"))
	irect(img, 0, 526, IMG_W, 2, Color("#16171a"))
	idither_ellipse(img, 210, 486, 120, 70, Color("#ffd100"), 0.22)
	irect(img, 182, 438, 5, 62, Color("#ffd100"))
	irect(img, 170, 428, 30, 14, Color("#ff8426"))
	irect(img, 174, 432, 22, 6, Color("#fafdff"))
	irect(img, 168, 496, 34, 6, Color("#ffd100"))


static func _pine(img: Image, cx: int, base_y: int, hh: int, col: Color) -> void:
	for i in range(hh):
		var half: int = int(float(i) / float(maxi(1, hh)) * float(hh) * 0.34)
		irect(img, cx - half, base_y - hh + i, half * 2 + 1, 1, col)
	irect(img, cx - 1, base_y, 3, 8, col)


static func _draw_forest_bg(img: Image) -> void:
	dither_vgrad(img, ["#002859", "#234975", "#007899", "#10d275", "#007899", "#16171a"], 0, IMG_H)
	iellipse(img, 350, 190, 20, 20, Color("#fafdff"))
	idither_ellipse(img, 350, 190, 56, 56, Color("#68aed4"), 0.28)
	_stars(img, 0, 0, IMG_W, 280, 80, 73)
	idither_ellipse(img, 220, 430, 200, 80, Color("#bfff3c"), 0.14)
	# three receding pine layers
	for i in range(22):
		var px: int = -20 + int(h01(i * 7 + 3, 5) * float(IMG_W + 40))
		var ph: int = 110 + int(h01(i * 11 + 1, 9) * 70.0)
		_pine(img, px, 470 + i % 3 * 12, ph, Color("#002859"))
	for i in range(18):
		var px: int = -20 + int(h01(i * 5 + 7, 15) * float(IMG_W + 40))
		var ph: int = 140 + int(h01(i * 13 + 3, 25) * 90.0)
		_pine(img, px, 580 + i % 4 * 14, ph, Color("#16171a"))
	# mossy forest floor
	dither_vgrad(img, ["#007899", "#16171a"], 590, IMG_H)
	idither_ellipse(img, 230, 640, 240, 70, Color("#10d275"), 0.34)
	idither_ellipse(img, 190, 690, 160, 46, Color("#234975"), 0.50)
	for i in range(48):
		var gx: int = int(h01(i * 3 + 1, 51) * float(IMG_W))
		var gy: int = 606 + int(h01(i * 7 + 4, 57) * 140.0)
		irect(img, gx, gy, 2, 5, Color("#10d275") if i % 3 else Color("#bfff3c"))
		irect(img, gx - 2, gy + 2, 2, 2, Color("#007899"))
	# foreground trunks & canopy frame
	for tx in [14, 36, 412, 438]:
		var tw: int = 16 if tx < 100 else 18
		irect(img, tx, 140, tw, 620, Color("#16171a"))
		irect(img, tx + 2, 140, 3, 620, Color("#234975"))
		irect(img, tx + tw - 4, 200, 2, 540, Color("#430067"))
		for by in range(210, 580, 54):
			irect(img, tx - 4, by, tw + 8, 3, Color("#16171a"))
	iellipse(img, 30, 150, 90, 70, Color("#16171a"))
	iellipse(img, 430, 160, 92, 76, Color("#16171a"))
	iellipse(img, 110, 120, 70, 44, Color("#002859"))
	iellipse(img, 356, 126, 74, 48, Color("#002859"))
	idither_ellipse(img, 30, 150, 74, 36, Color("#10d275"), 0.18)
	idither_ellipse(img, 430, 160, 78, 40, Color("#10d275"), 0.18)
	# fireflies
	for i in range(26):
		var fx: int = 60 + int(h01(i * 5 + 2, 71) * 340.0)
		var fy: int = 330 + int(h01(i * 9 + 5, 79) * 240.0)
		irect(img, fx, fy, 2, 2, Color("#bfff3c") if i % 2 else Color("#ffd100"))


static func _draw_castle_bg(img: Image) -> void:
	dither_vgrad(img, ["#16171a", "#234975", "#430067", "#16171a"], 0, IMG_H)
	for y in range(0, IMG_H, 22):
		irect(img, 0, y, IMG_W, 2, Color("#16171a"))
		var off: int = 0 if (y / 22) % 2 == 0 else 26
		for x in range(off, IMG_W, 52):
			irect(img, x, y, 2, 22, Color("#16171a"))
			irect(img, x + 2, y + 2, 1, 18, Color("#234975"))
	# vaulted arch recess
	idither_ellipse(img, 232, 340, 170, 220, Color("#430067"), 0.40)
	# three arched stained-glass windows
	for wi in range(3):
		var wx: int = 168 + wi * 96
		var ww: int = 48
		irect(img, wx - 5, 180, ww + 10, 230, Color("#16171a"))
		irect(img, wx, 190, ww, 210, Color("#002859"))
		iellipse(img, wx + ww / 2, 194, ww / 2, 22, Color("#002859"))
		irect(img, wx + ww / 2 - 1, 172, 3, 228, Color("#234975"))
		irect(img, wx, 260, ww, 3, Color("#234975"))
		irect(img, wx, 322, ww, 3, Color("#234975"))
		var glass := [Color("#68aed4"), Color("#ff2674"), Color("#ffd100"), Color("#10d275")]
		for gi in range(9):
			var gx: int = wx + 3 + (gi % 3) * 15
			var gy: int = 196 + (gi / 3) * 42
			irect(img, gx, gy, 10, 16, glass[(gi + wi) % 4])
			irect(img, gx + 2, gy + 2, 4, 5, Color("#fafdff"))
		idither_ellipse(img, wx + ww / 2, 300, 60, 110, Color("#68aed4"), 0.20)
	# side pillars
	for px in [58, 356]:
		irect(img, px, 150, 48, 520, Color("#16171a"))
		irect(img, px + 4, 158, 40, 512, Color("#234975"))
		irect(img, px + 8, 166, 6, 500, Color("#68aed4"))
		irect(img, px + 28, 166, 10, 500, Color("#430067"))
		irect(img, px - 4, 142, 56, 14, Color("#16171a"))
		irect(img, px, 146, 48, 8, Color("#430067"))
		irect(img, px - 4, 652, 56, 16, Color("#16171a"))
		irect(img, px, 656, 48, 8, Color("#430067"))
		for by in range(190, 650, 34):
			irect(img, px + 4, by, 40, 2, Color("#16171a"))
	# banners with gold crest
	for bx in [130, 300]:
		irect(img, bx, 280, 28, 92, Color("#7f0622"))
		irect(img, bx, 280, 28, 5, Color("#ffd100"))
		irect(img, bx, 372, 28, 4, Color("#16171a"))
		irect(img, bx + 4, 372, 8, 8, Color("#7f0622"))
		irect(img, bx + 16, 372, 8, 8, Color("#7f0622"))
		iellipse(img, bx + 14, 322, 8, 8, Color("#ffd100"))
		iellipse(img, bx + 14, 322, 4, 4, Color("#94216a"))
		irect(img, bx + 12, 310, 4, 24, Color("#ffd100"))
	# wall torches with dithered flare
	for tx in [148, 292]:
		irect(img, tx, 420, 6, 26, Color("#16171a"))
		irect(img, tx - 4, 414, 14, 6, Color("#430067"))
		irect(img, tx - 1, 396, 8, 18, Color("#ff8426"))
		irect(img, tx + 1, 390, 4, 14, Color("#ffd100"))
		irect(img, tx + 2, 388, 2, 8, Color("#fafdff"))
		idither_ellipse(img, tx + 3, 400, 58, 58, Color("#ff8426"), 0.22)
	# dais steps & red carpet
	for si in range(4):
		var sw: int = 220 - si * 44
		var sy: int = 640 - si * 18
		irect(img, 230 - sw / 2, sy, sw, 20, Color("#430067"))
		irect(img, 230 - sw / 2, sy, sw, 3, Color("#94216a"))
		irect(img, 230 - sw / 2, sy + 18, sw, 3, Color("#16171a"))
	irect(img, 196, 574, 68, 190, Color("#7f0622"))
	irect(img, 196, 574, 5, 190, Color("#ff2674"))
	irect(img, 259, 574, 5, 190, Color("#d62411"))
	irect(img, 196, 574, 68, 4, Color("#ffd100"))
	irect(img, 0, 724, IMG_W, 36, Color("#16171a"))
	irect(img, 0, 724, IMG_W, 3, Color("#430067"))


static func _draw_dock_bg(img: Image) -> void:
	dither_vgrad(img, ["#430067", "#94216a", "#ff2674", "#ff8426", "#ffd100"], 0, 470)
	iellipse(img, 250, 432, 38, 38, Color("#ffd100"))
	iellipse(img, 250, 432, 28, 28, Color("#fafdff"))
	idither_ellipse(img, 250, 432, 100, 100, Color("#ffd100"), 0.28)
	idither_ellipse(img, 140, 300, 90, 26, Color("#ff80a4"), 0.30)
	idither_ellipse(img, 360, 330, 76, 22, Color("#ff80a4"), 0.26)
	idither_ellipse(img, 120, 390, 120, 20, Color("#ffd100"), 0.30)
	idither_ellipse(img, 40, 350, 80, 74, Color("#430067"), 0.45)
	# distant headland & gulls
	iellipse(img, 20, 470, 120, 30, Color("#430067"))
	iellipse(img, 440, 470, 110, 24, Color("#430067"))
	for g in [[160, 230], [186, 214], [210, 236], [330, 208]]:
		irect(img, g[0] - 3, g[1], 4, 1, Color("#16171a"))
		irect(img, g[0] + 2, g[1], 4, 1, Color("#16171a"))
		irect(img, g[0], g[1] - 1, 2, 2, Color("#16171a"))
	# sea
	dither_vgrad(img, ["#94216a", "#234975", "#002859", "#16171a"], 470, IMG_H)
	for i in range(40):
		var wy: int = 474 + int(h01(i * 5 + 1, 5) * 180.0)
		var wx: int = int(h01(i * 11 + 3, 9) * float(IMG_W))
		var wl: int = 6 + i % 12
		irect(img, wx, wy, wl, 2, Color("#68aed4") if i % 3 else Color("#234975"))
	for i in range(24):
		var ry: int = 474 + int(h01(i * 7 + 2, 15) * 100.0)
		var rw: int = 10 + int(h01(i * 3 + 8, 21) * 30.0)
		irect(img, 250 - rw + i % 7, ry, rw * 2, 2, Color("#ffd100") if i % 2 else Color("#ff8426"))
	# tall ship silhouette on the right
	irect(img, 348, 388, 4, 76, Color("#16171a"))
	irect(img, 336, 400, 28, 3, Color("#16171a"))
	irect(img, 350, 396, 22, 26, Color("#fafdff"))
	irect(img, 350, 424, 16, 20, Color("#ff80a4"))
	irect(img, 334, 404, 14, 20, Color("#68aed4"))
	irect(img, 332, 428, 16, 18, Color("#fafdff"))
	irect(img, 396, 398, 3, 66, Color("#16171a"))
	irect(img, 398, 404, 14, 22, Color("#fafdff"))
	irect(img, 398, 428, 10, 16, Color("#ff80a4"))
	for hx in range(322, 416, 2):
		var hy: int = 458 + int(h01(hx, 31) * 12.0)
		irect(img, hx, hy, 2, 8, Color("#16171a"))
	irect(img, 316, 444, 100, 3, Color("#16171a"))
	for ry in range(466, 520, 4):
		irect(img, 364 - (ry - 466), ry, 18, 2, Color("#fafdff") if ry % 8 == 0 else Color("#ff80a4"))
	# pier planks
	dither_vgrad(img, ["#94216a", "#430067", "#16171a"], 560, IMG_H)
	for py in range(560, IMG_H, 26):
		irect(img, 0, py, IMG_W, 3, Color("#16171a"))
		irect(img, 0, py + 3, IMG_W, 2, Color("#7f0622"))
		for px in range(-20 + (py / 26 % 2) * 30, IMG_W, 70):
			irect(img, px, py, 2, 26, Color("#16171a"))
	for i in range(30):
		var kx: int = int(h01(i * 7 + 4, 41) * float(IMG_W))
		var ky: int = 570 + int(h01(i * 3 + 9, 47) * 180.0)
		irect(img, kx, ky, 6, 2, Color("#7f0622"))
	# mooring posts with rope & lanterns
	for px in [92, 236, 386]:
		irect(img, px, 396, 16, 186, Color("#16171a"))
		irect(img, px + 2, 400, 5, 180, Color("#7f0622"))
		irect(img, px + 10, 404, 4, 176, Color("#430067"))
		irect(img, px - 3, 390, 22, 8, Color("#16171a"))
		irect(img, px + 3, 460, 10, 5, Color("#ffd100"))
		irect(img, px, 556, 16, 8, Color("#16171a"))
		irect(img, px, 430, 16, 3, Color("#fafdff"))
		irect(img, px + 14, 430, 34, 2, Color("#fafdff"))
		irect(img, px - 2, 442, 4, 8, Color("#ff8426"))
		irect(img, px - 1, 446, 2, 6, Color("#ffd100"))
		idither_ellipse(img, px, 452, 34, 34, Color("#ffd100"), 0.24)
	irect(img, 108, 432, 128, 2, Color("#fafdff"))
	irect(img, 252, 432, 134, 2, Color("#fafdff"))


static func _px_line(img: Image, x0: int, y0: int, x1: int, y1: int, col: Color) -> void:
	var dx: int = absi(x1 - x0)
	var dy: int = -absi(y1 - y0)
	var sx: int = 1 if x0 < x1 else -1
	var sy: int = 1 if y0 < y1 else -1
	var err: int = dx + dy
	var guard: int = 0
	while guard < 2000:
		guard += 1
		if x0 >= 0 and y0 >= 0 and x0 < img.get_width() and y0 < img.get_height():
			img.set_pixel(x0, y0, col)
		if x0 == x1 and y0 == y1:
			break
		var e2: int = 2 * err
		if e2 >= dy:
			err += dy
			x0 += sx
		if e2 <= dx:
			err += dx
			y0 += sy


static func _draw_micro_bg(img: Image) -> void:
	dither_vgrad(img, ["#16171a", "#430067", "#16171a", "#430067", "#16171a"], 0, IMG_H)
	idither_ellipse(img, 230, 380, 200, 160, Color("#94216a"), 0.26)
	for i in range(18):
		var x0: int = int(h01(i * 7 + 1, 3) * float(IMG_W))
		var y0: int = int(h01(i * 11 + 5, 9) * float(IMG_H))
		var x1: int = x0 + int((h01(i * 5 + 3, 13) - 0.5) * 260.0)
		var y1: int = y0 + int((h01(i * 9 + 7, 17) - 0.5) * 260.0)
		_px_line(img, x0, y0, x1, y1, Color("#94216a"))
	var cells := [[120, 240, 58, 44], [320, 210, 66, 50], [210, 380, 78, 58], [392, 420, 54, 42],
		[110, 500, 62, 48], [300, 560, 70, 54], [150, 650, 44, 34], [380, 650, 52, 40],
		[240, 170, 34, 28], [60, 380, 36, 30]]
	var rim_cols := [Color("#ff2674"), Color("#68aed4"), Color("#94216a"), Color("#10d275"), Color("#d62411")]
	for i in range(cells.size()):
		var c: Array = cells[i]
		var cx: int = c[0]
		var cy: int = c[1]
		var rx: int = c[2]
		var ry: int = c[3]
		var rim: Color = rim_cols[i % rim_cols.size()]
		iellipse(img, cx, cy, rx, ry, Color("#430067"))
		iellipse(img, cx, cy, rx - 3, ry - 3, rim)
		iellipse(img, cx, cy, rx - 6, ry - 6, Color("#16171a"))
		idither_ellipse(img, cx - rx / 4, cy - ry / 4, rx - 8, ry - 8, Color("#002859"), 0.55)
		var nx: int = cx + int(h01(i * 7 + 2, 37) * float(rx) * 0.5 - float(rx) * 0.25)
		var ny: int = cy + int(h01(i * 5 + 4, 43) * float(ry) * 0.5 - float(ry) * 0.25)
		iellipse(img, nx, ny, 11, 9, Color("#10d275"))
		iellipse(img, nx - 2, ny - 2, 6, 5, Color("#bfff3c"))
		irect(img, nx - 4, ny - 4, 3, 2, Color("#fafdff"))
		for k in range(5):
			var ox: int = cx + int((h01(i * 13 + k * 7, 51) - 0.5) * float(rx) * 1.3)
			var oy: int = cy + int((h01(i * 17 + k * 5, 59) - 0.5) * float(ry) * 1.3)
			irect(img, ox, oy, 4, 3, Color("#68aed4") if k % 2 == 0 else Color("#ff80a4"))
	for i in range(42):
		var vx: int = int(h01(i * 5 + 2, 67) * float(IMG_W))
		var vy: int = int(h01(i * 9 + 6, 71) * float(IMG_H))
		var vr: int = 3 + i % 5
		iellipse(img, vx, vy, vr, vr, Color("#94216a") if i % 3 else Color("#007899"))
		img.set_pixel(vx - 1, vy - 1, Color("#68aed4"))
	idither_ellipse(img, 230, 380, 250, 320, Color("#16171a"), 0.0, 0.55)


# ---------------------------------------------------------------------------
# Isometric tilesets, creature sheets, shadows and quasar jet sprites.
# ---------------------------------------------------------------------------

const TILE_W := 40
const TILE_H := 30
const TILE_TOP := 20
const TILE_COLS := 8
const TILE_ROWS := 4


static func make_tileset(biome: String = "alley") -> ImageTexture:
	var b: String = normalize_biome(biome)
	var pal := {
		"forest": ["#10d275", "#007899", "#bfff3c", "#002859"],
		"alley": ["#234975", "#16171a", "#002859", "#68aed4"],
		"study": ["#94216a", "#430067", "#ff2674", "#ffd100"],
		"castle": ["#430067", "#16171a", "#7f0622", "#ff2674"],
		"dock": ["#ff8426", "#7f0622", "#ffd100", "#430067"],
	}
	var cols: Array = pal.get(b, pal["alley"])
	var top := Color(cols[0])
	var left := Color(cols[1])
	var right := Color(cols[2])
	var acc := Color(cols[3])
	var img := Image.create(TILE_W * TILE_COLS, TILE_H * TILE_ROWS, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for r in range(TILE_ROWS):
		for c in range(TILE_COLS):
			var x0: int = c * TILE_W
			var y0: int = r * TILE_H
			var seed_i: int = r * TILE_COLS + c
			# 2:1 top diamond (beveled rim + occasional accent speck)
			for y in range(0, TILE_TOP):
				for x in range(0, TILE_W):
					var dx: float = absf(float(x) - 19.5) / 19.5
					var dy: float = absf(float(y) - 9.5) / 9.5
					if dx + dy <= 1.0:
						var col := top
						if dx + dy > 0.84:
							col = acc if y < 10 else left
						elif h01(seed_i * 31 + x * 7 + y * 13, 3) > 0.94:
							col = acc
						img.set_pixel(x0 + x, y0 + y, col)
			# extruded side faces (left shaded, right lit, dark seam at the base)
			for x in range(0, TILE_W):
				var dx2: float = absf(float(x) - 19.5) / 19.5
				var ybot: int = int(round(20.0 - 10.0 * dx2))
				for y in range(ybot, mini(TILE_H, ybot + 10)):
					var fc := left if x < 20 else right
					if y >= ybot + 8:
						fc = Color(BLACK_HEX)
					img.set_pixel(x0 + x, y0 + y, fc)
	return ImageTexture.create_from_image(img)


static func make_creature_sheet(kind: String) -> ImageTexture:
	# Procedural fallback; shared/assets/creature_<kind>.png always wins when present.
	var dims := {
		"anglerfish": [64, 44], "fish": [20, 12], "quasar": [64, 64], "black_hole": [64, 64],
		"planet": [48, 48], "rocket": [32, 52], "submarine": [56, 28], "whale": [72, 36],
		"shark": [44, 24], "jellyfish": [28, 36], "octopus": [40, 36], "turtle": [36, 24],
		"satellite": [40, 28], "star": [16, 16], "comet": [28, 18],
	}
	var pal := {
		"anglerfish": ["#430067", "#bfff3c", "#fafdff"], "fish": ["#68aed4", "#234975", "#fafdff"],
		"quasar": ["#ffd100", "#ff2674", "#fafdff"], "black_hole": ["#16171a", "#ff2674", "#ffd100"],
		"planet": ["#68aed4", "#10d275", "#bfff3c"], "rocket": ["#fafdff", "#ff2674", "#ffd100"],
		"submarine": ["#ffd100", "#ff8426", "#68aed4"], "whale": ["#234975", "#68aed4", "#fafdff"],
		"shark": ["#68aed4", "#234975", "#fafdff"], "jellyfish": ["#ff80a4", "#ff2674", "#fafdff"],
		"octopus": ["#94216a", "#ff2674", "#bfff3c"], "turtle": ["#10d275", "#bfff3c", "#68aed4"],
		"satellite": ["#ffd100", "#68aed4", "#234975"], "star": ["#ffd100", "#fafdff", "#ff8426"],
		"comet": ["#fafdff", "#ff2674", "#ffd100"],
	}
	var d: Array = dims.get(kind, [32, 24])
	var cp: Array = pal.get(kind, ["#68aed4", "#234975", "#fafdff"])
	var fw: int = int(d[0])
	var fh: int = int(d[1])
	var img := Image.create(fw * 4, fh, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for f in range(4):
		var cx: int = f * fw + fw / 2
		var cy: int = fh / 2
		var wob: int = [0, 1, 0, -1][f]
		if kind == "quasar" or kind == "black_hole":
			iellipse(img, cx, cy, fw / 2 - 3, fh / 4 - 2, Color(cp[1]))
			iellipse(img, cx, cy, fw / 4, fh / 8, Color(cp[0]))
			if kind == "black_hole":
				iellipse(img, cx, cy, fw / 4 - 2, fh / 4 - 4, Color(BLACK_HEX))
			else:
				iellipse(img, cx, cy, fw / 8, fh / 8, Color(WHITE_HEX))
		else:
			iellipse(img, cx, cy + wob, fw / 2 - 3, fh / 2 - 3, Color(cp[0]))
			iellipse(img, cx - fw / 6, cy - fh / 8 + wob, maxi(1, fw / 8), maxi(1, fh / 8), Color(cp[1]))
			irect(img, cx + fw / 5, cy - fh / 6 + wob, maxi(1, fw / 12), maxi(1, fh / 10), Color(cp[2]))
			if kind == "anglerfish":
				irect(img, cx + fw / 4, cy - fh / 2 + 2, 3, 3, Color(cp[1]))
				irect(img, cx + 2, cy - 1 + wob, maxi(2, fw / 3), 2, Color(BLACK_HEX))
	return ImageTexture.create_from_image(img)


static func make_shadow_texture() -> ImageTexture:
	var img := Image.create(32, 14, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for y in range(14):
		for x in range(32):
			var dx: float = (float(x) - 15.5) / 15.5
			var dy: float = (float(y) - 6.5) / 6.5
			var d: float = dx * dx + dy * dy
			if d <= 1.0:
				img.set_pixel(x, y, Color(0.086, 0.09, 0.102, (1.0 - d) * 0.55))
	return ImageTexture.create_from_image(img)


static func make_jet_texture(hex: String = "#68aed4") -> ImageTexture:
	var c := Color(snap_hex(hex))
	var img := Image.create(12, 48, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for y in range(48):
		var t: float = float(y) / 47.0
		var w: int = int(round(1.0 + 4.5 * t))
		var a: float = 0.12 + 0.88 * t * t
		for x in range(6 - w / 2, 6 + w / 2 + 1):
			if x >= 0 and x < 12:
				var col := c
				if absf(float(x) - 5.5) < 1.3:
					col = Color(WHITE_HEX)
				img.set_pixel(x, y, Color(col.r, col.g, col.b, a))
	return ImageTexture.create_from_image(img)
