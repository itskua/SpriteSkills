---
name: spriteskills-use-dual-grid-tilesets
description: "Implementation guide for rendering 4x4 15-piece dual-grid tilesets in Canvas, WebGL, or game engines. Use when coding or debugging the 4-bit dual-grid lookup table, two-surface counter terrain base layers, and nearest-neighbor tile rendering."
---

# SpriteSkills dual-grid 15-piece tilesets

Use this skill when implementing a top-down 4x4 15-piece dual-grid tileset in a game engine or custom HTML5 Canvas or WebGL renderer. For generating and verifying the tileset image itself, use `spriteskills-generate-tilesets`.

## Concept

A dual-grid tileset stores terrain as logical painted cells (`boolean[]`), then renders visible tiles offset by half a tile between those logical cells. Each rendered tile samples its 4 surrounding logical cells:

- Top-left (`x - 1, y - 1`) sets bit `1`
- Top-right (`x, y - 1`) sets bit `2`
- Bottom-left (`x - 1, y`) sets bit `4`
- Bottom-right (`x, y`) sets bit `8`

That 4-bit mask (`0` to `15`) selects one tile from the 4x4 atlas.

## Bitmask and frame lookup table

```ts
let mask = 0
if (filled(x - 1, y - 1)) mask |= 1 // top-left
if (filled(x,     y - 1)) mask |= 2 // top-right
if (filled(x - 1, y    )) mask |= 4 // bottom-left
if (filled(x,     y    )) mask |= 8 // bottom-right

// Index = 4-bit mask (0..15), value = atlas frame index (0..15) or -1 for empty
const frameByMask = [
  -1, 15,  8,  9,
   0, 11, 14,  7,
  13,  4,  1, 10,
   3,  2,  5,  6,
]
```

Convert `frame` to 4x4 atlas coordinates:

```ts
const frame = frameByMask[mask]
if (frame < 0) return null
const atlasColumn = frame % 4
const atlasRow = Math.floor(frame / 4)
```

## TypeScript and HTML5 Canvas renderer

```ts
type CellMap = boolean[] // columns * rows logical terrain cells

function isFilled(cells: CellMap, x: number, y: number, columns: number, rows: number): boolean {
  return x >= 0 && y >= 0 && x < columns && y < rows && cells[y * columns + x] === true
}

function dualGridMask(cells: CellMap, x: number, y: number, columns: number, rows: number): number {
  let mask = 0
  if (isFilled(cells, x - 1, y - 1, columns, rows)) mask |= 1
  if (isFilled(cells, x,     y - 1, columns, rows)) mask |= 2
  if (isFilled(cells, x - 1, y,     columns, rows)) mask |= 4
  if (isFilled(cells, x,     y,     columns, rows)) mask |= 8
  return mask
}

function atlasCellForMask(mask: number) {
  const frameByMask = [-1, 15, 8, 9, 0, 11, 14, 7, 13, 4, 1, 10, 3, 2, 5, 6]
  const frame = frameByMask[Math.max(0, Math.min(15, Math.floor(mask)))]
  if (frame < 0) return null
  return { column: frame % 4, row: Math.floor(frame / 4) }
}

function renderDualGrid(
  ctx: CanvasRenderingContext2D,
  atlasImage: CanvasImageSource,
  cells: CellMap,
  columns: number,
  rows: number,
  tileSize: number,
) {
  ctx.imageSmoothingEnabled = false // crisp pixel art
  for (let y = 0; y <= rows; y += 1) {
    for (let x = 0; x <= columns; x += 1) {
      const mask = dualGridMask(cells, x, y, columns, rows)
      const cell = atlasCellForMask(mask)
      if (!cell) continue

      ctx.drawImage(
        atlasImage,
        cell.column * tileSize,
        cell.row * tileSize,
        tileSize,
        tileSize,
        x * tileSize,
        y * tileSize,
        tileSize,
        tileSize,
      )
    }
  }
}
```

## Two-surface tilesets

Atlas frame `12` (`column 0, row 3`, bottom-left cell) is unused by `frameByMask`. In a two-surface tileset such as grass over water or stone over lava, cell `(0, 3)` holds the full counter-surface tile.

Draw the counter-surface base pass first, then composite the masked foreground tiles on top:

```ts
const counterSurfaceCell = { column: 0, row: 3 }

function renderTwoSurfaceDualGrid(
  ctx: CanvasRenderingContext2D,
  atlasImage: CanvasImageSource,
  cells: CellMap,
  columns: number,
  rows: number,
  tileSize: number,
) {
  ctx.imageSmoothingEnabled = false
  for (let y = 0; y <= rows; y += 1) {
    for (let x = 0; x <= columns; x += 1) {
      ctx.drawImage(
        atlasImage,
        counterSurfaceCell.column * tileSize,
        counterSurfaceCell.row * tileSize,
        tileSize,
        tileSize,
        x * tileSize,
        y * tileSize,
        tileSize,
        tileSize,
      )
    }
  }
  renderDualGrid(ctx, atlasImage, cells, columns, rows, tileSize)
}
```

## Practical notes

- Render `columns + 1` by `rows + 1` tiles because the dual grid straddles logical cell corners. Offset by `-tileSize / 2` in world space when aligning collisions to logical cells.
- Disable smoothing (`ctx.imageSmoothingEnabled = false` in Canvas, or `Nearest` filter in Godot and WebGL) for pixel-art atlases.
- Verify that the full interior tile (mask `15`, cell `col 2, row 1`) wraps seamlessly using `$SKILLS_ROOT/spriteskills-generate-tilesets/scripts/verify_tileset.py` before integrating.
- Do not confuse this 4-bit 15-piece dual-grid layout with a 47-piece 8-neighbor blob tileset.
