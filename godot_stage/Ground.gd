extends Node2D
## Grounded, extruded isometric tile field for land biomes (alley / study /
## forest / castle / dock). Composes the palette-pure CC0 atlas from
## shared/assets/tiles_<biome>.png (PixelArt.make_tileset fallback) into an
## exact 270x199 image clipped to x 0..270, y 155..354, so the floor fills the
## stage edge-to-edge above the HUD strip. Ocean / cosmos / micro never create
## this node.

const PA := preload("res://PixelArt.gd")
const StageAssets := preload("res://StageAssets.gd")

const TILE_W := 40
const TILE_H := 30
const TILE_TOP := 20
const ATLAS_COLS := 8
const ATLAS_ROWS := 4

const FLOOR_X := 0.0
const FLOOR_Y := 155.0
const FLOOR_W := 270.0
const FLOOR_H := 199.0  # 155..354 (HUD strip starts at 356)
# Horizontal bleed so Camera2D pans/zooms never reveal backdrop beside the floor.
const FLOOR_PAD_X := 80.0

const SKIRT := {
	"forest": ["#007899", "#10d275", "#002859"],
	"alley": ["#16171a", "#234975", "#430067"],
	"study": ["#430067", "#94216a", "#ff2674"],
	"castle": ["#16171a", "#430067", "#7f0622"],
	"dock": ["#7f0622", "#ff8426", "#ffd100"],
}

var biome := "alley"
var cols := 14
var rows := 10
var origin := Vector2(135, 155)
var seed_i := 17
var atlas: Texture2D
var floor_tex: Texture2D
var contacts: Array = []
var skirt_depth := 10.0


func _ready() -> void:
	z_index = -10
	rebuild()


func configure(cfg: Dictionary) -> void:
	biome = str(cfg.get("biome", biome))
	cols = int(cfg.get("cols", cols))
	rows = int(cfg.get("rows", rows))
	var o = cfg.get("origin", null)
	if o is Array and o.size() >= 2:
		origin = Vector2(float(o[0]), float(o[1]))
	seed_i = int(cfg.get("seed", seed_i))
	rebuild()


func rebuild() -> void:
	atlas = StageAssets.tileset(biome)
	floor_tex = _build_floor_texture()
	queue_redraw()


func set_contacts(points: Array) -> void:
	contacts = points
	queue_redraw()


func _h01(i: int, salt: int = 1) -> float:
	var x: int = (i * 374761393 + salt * 668265263) & 0x7fffffff
	x = ((x ^ (x >> 13)) * 1274126177) & 0x7fffffff
	return float((x ^ (x >> 16)) & 0xffffff) / 16777216.0


func _tile_pos(r: int, c: int) -> Vector2:
	return origin + Vector2(float(c - r) * (TILE_W * 0.5), float(c + r) * (TILE_TOP * 0.5))


func _lattice_tiles() -> Array:
	## Every lattice tile whose 40x30 atlas cell overlaps the floor rect, sorted
	## back-to-front (top rows first) so front tiles cover back tile skirts.
	var out: Array = []
	var cx := 135.0
	var cy := FLOOR_Y
	var x_lo: float = FLOOR_X - FLOOR_PAD_X
	var x_hi: float = FLOOR_X + FLOOR_W + FLOOR_PAD_X
	var r0: int = -24
	var r1: int = 28
	var c0: int = -28
	var c1: int = 24
	for r in range(r0, r1 + 1):
		for c in range(c0, c1 + 1):
			var px: float = cx + float(c - r) * (TILE_W * 0.5)
			var py: float = cy + float(c + r) * (TILE_TOP * 0.5) - 20.0
			# drawn cell covers px-20 .. px+20, py .. py+30
			if px + 20.0 < x_lo or px - 20.0 > x_hi:
				continue
			if py + float(TILE_H) < FLOOR_Y or py > FLOOR_Y + FLOOR_H:
				continue
			out.append(Vector2(px, py))
	out.sort_custom(func(a, b):
		if absf(a.y - b.y) < 0.01:
			return a.x < b.x
		return a.y < b.y)
	return out


func _build_floor_texture() -> Texture2D:
	if atlas == null:
		return null
	var src: Image = atlas.get_image()
	if src == null:
		return null
	if src.is_compressed():
		src.decompress()
	if src.get_format() != Image.FORMAT_RGBA8:
		src.convert(Image.FORMAT_RGBA8)
	var margin := 48
	var full_w: int = int(FLOOR_W + FLOOR_PAD_X * 2.0)
	var cw: int = full_w + margin * 2
	var ch: int = int(FLOOR_H) + margin * 2
	var canvas := Image.create(cw, ch, false, Image.FORMAT_RGBA8)
	canvas.fill(Color(0, 0, 0, 0))
	var total: int = ATLAS_COLS * ATLAS_ROWS
	var tiles: Array = _lattice_tiles()
	var x_lo: float = FLOOR_X - FLOOR_PAD_X
	var idx: int = 0
	for p in tiles:
		var variant: int = int(_h01(idx * 7 + int(p.x) * 13 + seed_i * 31, 5) * float(total)) % total
		var src_rect := Rect2i((variant % ATLAS_COLS) * TILE_W, (variant / ATLAS_COLS) * TILE_H, TILE_W, TILE_H)
		var dx: int = int(round(p.x - x_lo)) - TILE_W / 2 + margin
		var dy: int = int(round(p.y - FLOOR_Y)) + margin
		if dx < 0 or dy < 0 or dx + TILE_W > cw or dy + TILE_H > ch:
			idx += 1
			continue
		canvas.blend_rect(src, src_rect, Vector2i(dx, dy))
		idx += 1
	var cropped: Image = canvas.get_region(Rect2i(margin, margin, full_w, int(FLOOR_H)))
	return ImageTexture.create_from_image(cropped)


func _draw() -> void:
	var sk: Array = SKIRT.get(biome, SKIRT["alley"])
	var left_c := Color(sk[0])
	var right_c := Color(sk[1])
	var edge_c := Color(sk[2])

	# ---- edge-to-edge CC0 tile plane clipped to x 0..270 (+bleed), y 155..354 ----
	var x_lo: float = FLOOR_X - FLOOR_PAD_X
	var x_hi: float = FLOOR_X + FLOOR_W + FLOOR_PAD_X
	if floor_tex != null:
		draw_texture(floor_tex, Vector2(x_lo, FLOOR_Y))

	# ---- extruded slab skirt along the bottom border (y 344..354) ----
	var skirt_y: float = FLOOR_Y + FLOOR_H - skirt_depth
	var flip := false
	var x := x_lo
	while x < x_hi:
		var x1: float = minf(x_hi, x + 20.0)
		var quad := PackedVector2Array([
			Vector2(x, skirt_y + (0.0 if flip else 3.0)), Vector2(x1, skirt_y + (3.0 if flip else 0.0)),
			Vector2(x1, FLOOR_Y + FLOOR_H), Vector2(x, FLOOR_Y + FLOOR_H)])
		draw_colored_polygon(quad, left_c if not flip else right_c)
		draw_line(quad[0], quad[1], edge_c, 1.0)
		flip = not flip
		x = x1
	# top and bottom rim lines
	draw_line(Vector2(x_lo, FLOOR_Y), Vector2(x_hi, FLOOR_Y), Color(PA.BLACK_HEX), 1.0)
	draw_line(Vector2(x_lo, FLOOR_Y + FLOOR_H), Vector2(x_hi, FLOOR_Y + FLOOR_H), edge_c, 1.0)

	# ---- contact shadows under actors / props ----
	var sh: Texture2D = StageAssets.shadow()
	if sh != null:
		for cp in contacts:
			if cp is Vector2:
				draw_texture_rect(sh, Rect2(cp.x - 16.0, cp.y - 8.0, 32.0, 14.0), false, Color(1, 1, 1, 0.9))
