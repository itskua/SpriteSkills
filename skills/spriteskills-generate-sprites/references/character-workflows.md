# SpriteSkills character workflows

Read this reference when designing a canonical pixel-art or HD game character, preparing multi-facing turnarounds (`platformer`, `topdown`, `isometric`), staging animation starting poses, or creating faction and material reskins with Nano Banana 3 (`gemini-nano-banana-3`).

## 1. Establish one canonical character first

Never generate disconnected poses from scratch. Finish one canonical character sprite, polish it, and register it in `spriteskills-manifest.json` before creating turnarounds, alternate poses, or animations.

Recommended perspectives and base views:

| Perspective | Canonical base view | Follow-up views and poses |
| :--- | :--- | :--- |
| `platformer` | Side-profile facing right, neutral combat or idle stance | Mid-stride `walk`, `run`, airborne `jump`, `fall`, `attack`, `hurt`, `death` |
| `topdown` | Front-facing (`down`) three-quarter RPG stance | `idle_up` (back), `idle_right` (side, flip for left), `walk_down`, `walk_up`, `walk_right`, `attack`, `hurt`, `death` |
| `isometric` | Front-right (`south-east`) isometric stance | `idle_back` (north-east), `walk_down`, `walk_right`, `jump_front`, `jump_back`, `attack`, `hurt`, `death` |

Prompt checklist for the canonical character:

- State perspective and exact facing (`"strict side-view platformer sprite facing right"`).
- Name silhouette anchors: head-to-body proportions (`"2.5-head chibi proportions"` or `"heroic 4-head proportions"`), headgear, cape or coat, weapon or tool, and boots.
- Lock an explicit `#RRGGBB` hex palette of 4 to 12 core colors and a lighting direction (`"upper-left light source"`).
- Request `"centered on a transparent background, complete character from head to boots with empty transparent margin, no ground shadow, no pedestal, no text"`.

## 2. Multi-facing turnaround sheet

Use Nano Banana 3 subject consistency to generate a matched turnaround sheet in one call before slicing:

1. Pass the canonical PNG as the reference image.
2. Request a horizontal strip (`aspectRatio="3:1"` or `"4:1"`) or `2x2` grid containing the required views (Front, Back, and Right-Side for top-down; Neutral, Mid-Stride, Jump Apex, and Attack Windup for platformer).
3. Prompt explicitly:
   > Using the attached character as the exact canonical design, draw a 1x3 horizontal turnaround sheet on a transparent background: Left cell = front view facing down, Center cell = right-side profile facing right, Right cell = back view facing away. Match the exact proportions, pixel density, outline weight, shading angle, and hex color palette of the reference. Keep all three characters standing on the exact same horizontal ground baseline with empty transparent spacing between cells. No labels, no grid lines.
4. Slice, pixelize on one locked grid and flat palette, and baseline-align locally with `slice_sheet.py --mode grid --cols 3 --rows 1 --pixelize --colors 20 --despeckle --trim tightest --normalize --align bottom`.

## 3. Preparing starting poses for animation

Animation loops look stiff when they start from a static standing pose. Use Nano Banana 3 multi-turn editing with the canonical sprite as reference to stage dedicated starting stills:

- **Continuous walk or run loop.** Create a mid-stride still (`"left leg forward, right leg back, opposite arm swing"`) before generating walk-cycle frames.
- **Sleeping or resting loop.** Create a curled-up or lying-down still with eyes closed. Start from standing only when animating the falling-asleep transition itself.
- **Attack or cast windup.** Create an anticipation pose (`"sword raised back over shoulder, knees bent"`) for 4 to 8 frame combat strips.
- **Inspection rule.** Compare the prepared pose side-by-side with the canonical sprite at native size. If head size, weapon proportions, or palette drifted, refine in the same Nano Banana 3 session before animating.

## 4. Surgical faction, element, and material reskins

Nano Banana 3 object isolation and `#RRGGBB` hex control convert one finished character or horizontal animation spritesheet into enemy tiers, seasonal skins, or team colors without changing silhouette or motion timing:

- **Good reskin targets.** Palette swaps, faction colors, metal, stone, gold, ice, or shadow materials, and outfit trim recolors that preserve the silhouette.
- **When to draw a new character instead.** Adding protruding geometry such as wings, tails, oversized weapons, or a new body silhouette.
- **Prompt pattern.** Describe the target look with exact hex codes and lock geometry:
  > Repaint the character in the attached sprite sheet as a Frost Knight variant while keeping the exact silhouette, pose, pixel grid, frame spacing, and transparent background unchanged. Change steel armor to icy glacier blue (`#8ECAE6` midtone, `#219EBC` shadow, `#E0FBFC` specular edge), cape to deep slate (`#1D3557`), and gold trim to frosted silver (`#CBD5E1`). Do not add or remove any body parts or weapons.
- Overlay frame 0 of the reskin onto frame 0 of the original locally. Silhouette alpha should align pixel-for-pixel or within 1 px.
