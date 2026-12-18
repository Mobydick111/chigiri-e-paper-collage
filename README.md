<div align="center">

[中文](./README.zh.md) · **English**

# Chigiri-e Paper Collage

</div>

**Take your favorite photos apart and piece them back together as a torn-paper collage inspired by [Setsu Kimura](https://x.com/setsu0107).**

Give Chigiri-e a handful of photos. It picks out colors, textures, and patterns to build a new picture, one scrap at a time. You get a high-resolution PNG and an interactive page. Click any piece to see exactly where it came from in the original photo, then adjust its crop, color, or torn edges.

[![MIT](https://img.shields.io/badge/License-MIT-597459)](LICENSE)
![Codex](https://img.shields.io/badge/Codex-222222)
![Claude Code](https://img.shields.io/badge/Claude_Code-B95B3C)
<!-- Add a version badge after the first release. -->

[Gallery](#gallery) · [Live demo](#live-demo) · [Edit individual pieces](#edit-individual-pieces) · [Installation](#installation) · [Try it](#try-it)

<img src="demo.webp" width="100%" alt="Paper scraps flying back to their source photos and coming together again as a collage">

## Gallery

<table width="100%">
  <tr>
    <td width="50%" align="center"><img src="gallery/把东极岛装进瓶里.webp" alt="Lighthouse in a Bottle" width="100%"><br><strong>Lighthouse in a Bottle</strong></td>
    <td width="50%" align="center"><img src="gallery/泉州游鱼.webp" alt="Sea Bream" width="100%"><br><strong>Sea Bream</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="gallery/舌尖一卷.webp" alt="Orange Cat Licking Its Lips" width="100%"><br><strong>Orange Cat Licking Its Lips</strong></td>
    <td width="50%" align="center"><img src="gallery/风中的猎隼.webp" alt="Falcon on a Branch" width="100%"><br><strong>Falcon on a Branch</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="gallery/镜里的格拉纳达.webp" alt="Palace in a Hand Mirror" width="100%"><br><strong>Palace in a Hand Mirror</strong></td>
    <td width="50%" align="center"><img src="gallery/盆沿上的一抹蓝.webp" alt="Indigo Cloth in a Wooden Basin" width="100%"><br><strong>Indigo Cloth in a Wooden Basin</strong></td>
  </tr>
</table>

## Live demo

**[Rising Tide in Quanzhou](https://github.com/Mobydick111/chigiri-e-paper-collage/blob/gh-pages/index.html)** · Private preview. Choose **Download raw file** on GitHub, then open the downloaded HTML file in your browser.

Open the artwork in a desktop or mobile browser. No installation is needed. Choose **归位** (Return) to watch the pieces fly back to their photos, then **拼回** (Reassemble) to bring the picture back together. Select a piece and try a different crop.

## Inspiration

I love the torn-paper collages [Setsu Kimura](https://x.com/setsu0107) makes from old newspapers. I’m drawn to the way a scrap of ordinary newsprint takes on a new life in her hands. Her work made me want to try the same thing with my favorite photos, to take apart scenes from my travels and small moments from everyday life and see those memories take a new shape.

## What Chigiri-e can do

| Stage | What happens |
| --- | --- |
| Subject | The agent looks through your photos, imagines two scenes, and chooses one to draw. You can also pick the subject yourself. |
| Composition | Start with a description, a reference image, or a finished collage design. |
| Materials | The agent looks for lettering, patterns, colors, light, and shadow in your photos and tries different crops for each piece. |
| Paper | Torn fibers, ragged edges, exposed white paper, and soft shadows give overlapping pieces depth. |
| Interaction | Send pieces back to their photos, reassemble the collage, or trace and edit a single piece. |
| Finishing touches | Apply a CMYK halftone to the whole image or ask the agent to add a personal seal and a handwritten date. |
| Export | Save a high-resolution PNG and a standalone interactive HTML file. |

## How the collage takes shape

### Finding the right paper in a photo

You can make a flying fish without a single fish in your album. The drawing gives the scales and fins their shapes. Your photos fill in the details.

![A flying fish with pale blue fins, overlapping turquoise scales, and a forked orange tail](泉州潮生.webp)

*Rising Tide in Quanzhou.* Follow the scales along the fish’s side. Rounded swirls of celadon glaze alternate with fine strands of seaweed.

| Material in a photo | What it can become | What to look for |
| --- | --- | --- |
| Celadon glaze and seaweed | Fish scales | Alternate rounded patterns with fine lines so neighboring scales stand out. |
| A lightly clouded sky | A spread fin | Look for broad patches of pale blue with subtle shifts in light along each long strip. |
| Reflected light on water | A silvery back | Follow the curve of the back with a bright streak and keep a sliver of shadow beside it. |
| Gold ornamentation | The rim of a hand mirror | Find a bright line next to a dark band and follow the curve of the frame. |

### Choosing the size and spacing of each piece

Small, staggered scraps make good scales. A few long strips let a fin fan out. When a single patch of a photo already shifts from light to dark, keep it intact and let that light give the subject volume.

### Keeping the edges and original colors visible

Let a little backing paper show between pieces of similar color. Where pieces overlap, frayed edges, a white core, and a faint shadow suggest thickness. Start with a photo close to the color you want, then make small adjustments to preserve the texture and shading.

## Edit individual pieces

Suppose the pattern on one scale runs across the fish. You can turn it to follow the body without disturbing the rest of the collage.

1. **Select the scale.** Open **取样** (Sample) to see the source photo and crop box.
2. **Reframe the photo.** Drag the box to move it, drag a corner to resize it, or drag just outside a corner to rotate it. The scale keeps its shape and position.
3. **Compare it with nearby scales.** Lower the saturation under **调色** (Color) or narrow the white edge under **纸边** (Paper edges).
4. **Export a PNG.** Undo or redo at any time. Use **上一片** (Previous) and **下一片** (Next) to keep editing.

| Scope | Controls |
| --- | --- |
| Crop per piece | Position, zoom, rotation |
| Color per piece | Strength of the original color adjustments, brightness, contrast, saturation, hue |
| Edges per piece | Roughness of the tear and width of the white edge |
| CMYK halftone for the whole image | Screen frequency, angle offset, output DPI, effect strength |

To swap a source photo or change a piece’s shape, ask the agent to keep working from the current version.

> Use the evening sky photo from my album for the left fin. Keep its outline and leave every other piece alone.

## How it works

```text
01  Browse photos      →  Identify colors, textures, and patterns
02  Pick a subject     →  Choose a scene or use your idea
03  Prepare a design   →  Work from text, a reference, or a finished design
04  Trace the pieces   →  Define outlines and stacking order
05  Try photo crops    →  Check each piece in the full composition
06  Assemble the image →  Add torn edges, fibers, thickness, and shadows
07  Review and revise  →  Check composition, key features, and seams
08  Deliver the work   →  High-resolution PNG and interactive HTML
```

## Installation

Use Codex or Claude Code with Python 3.12 or later and Node.js 22.20 or later. The commands below work on macOS and Linux. On Windows, run the agent and the commands in WSL. Automated checks of the interactive page also require Chrome or Chromium.

### 1. Install the skill for your agent

**Codex**

```sh
npx skills add Mobydick111/chigiri-e-paper-collage --skill chigiri-e-paper-collage -g -a codex
```

**Claude Code**

```sh
npx skills add Mobydick111/chigiri-e-paper-collage --skill chigiri-e-paper-collage -g -a claude-code
```

### 2. Install and verify Python dependencies

Set `skill` to the folder containing `SKILL.md`. The example uses Codex. For Claude Code, replace the first line with `skill="$HOME/.claude/skills/chigiri-e-paper-collage"`.

```sh
skill="$HOME/.agents/skills/chigiri-e-paper-collage"
python3.12 -m venv "$HOME/.venvs/chigiri-e-paper-collage"
. "$HOME/.venvs/chigiri-e-paper-collage/bin/activate"
python -m pip install -r "$skill/requirements.txt"
python "$skill/scripts/check_environment.py"
```

Start a new session and check that Codex recognizes `$chigiri-e-paper-collage` or Claude Code recognizes `/chigiri-e-paper-collage`.

### 3. Check image support

The local check covers Python dependencies and the knowledge base. To complete a collage, the agent also needs to view, generate, and edit images and call an independent subagent that can inspect trial compositions.

- **Codex** uses its built-in image tool first.
- **Claude Code** requires you to configure an image generation API.

If a built-in tool is unavailable, connect an API that supports both image generation and editing.

## Try it

Put your photos in one folder, choose a prompt, and replace the sample paths with your own. For Claude Code, change the initial `$` in each Codex example to `/`.

### `album` · Let the photos suggest a subject

```text
$chigiri-e-paper-collage album "./travel-photos" Pick a small scene that catches your eye in these travel photos and turn it into a postcard.
```

### `text` · Describe a subject

```text
$chigiri-e-paper-collage text Make a flying fish leaping out of the water. Use the celadon glaze in "./travel-photos" for its scales and the sky for its fins.
```

### `ref` · Work from a reference image

```text
$chigiri-e-paper-collage ref "./cat.jpg" Keep the tilt of this cat’s head and its expression. Use textures from "./travel-photos" for its markings.
```

### `direct` · Keep an existing design

If you’ve already planned each piece or made a collage design with another model, use `direct` to skip redrawing. Supply a finished design with clear seams, an opaque background, and no annotations. The skill traces the seams and fills each piece from your album, preserving the composition.

```text
$chigiri-e-paper-collage direct "./design.png" Follow the existing seams, keep the composition, and rebuild the collage with textures from "./travel-photos".
```

## Export and share

| File | How to use it |
| --- | --- |
| **High-resolution PNG** | Save, print, or share the finished artwork. Landscape images are 1536 × 1024 and portraits are 1024 × 1536. |
| **Interactive HTML** | Open it on a phone or computer. Send the complete file or host it as a webpage so friends can explore the photos and edit the pieces. |

**The HTML file includes viewable source photos.** Before sharing, check every full photo, including areas outside the crops. Share the PNG alone if you only want people to see the finished piece.

Edits made in the browser stay on your device. Export a fresh PNG to share your changes.

## Frequently asked questions

<details>
<summary>Which coding agents can I use?</summary>

- **Codex** uses its built-in image tool first. Invoke the skill with `$chigiri-e-paper-collage`.
- **Claude Code** requires an image generation API. Invoke the skill with `/chigiri-e-paper-collage`.

If needed, connect an API that can generate and edit images. See [Installation](#installation).

</details>

<details>
<summary>How many photos should I use?</summary>

Start with **five or more photos**. Mix wide shots with close-ups of fabric, walls, signs, or food. A wider range of colors and textures gives you more choices for each piece.

</details>

<details>
<summary>How long does a collage take?</summary>

Usually **15–30 minutes**. The number of photos, complexity of the scene, image service speed, and rounds of revision all affect the time.

</details>

<details>
<summary>Can I change just one detail?</summary>

Yes. Select the piece in the interactive page to adjust its crop, color, or edges. To change the source photo or redraw the seams, tell the agent which area to change and what to keep.

</details>

<details>
<summary>Do friends need the skill to open the interactive artwork?</summary>

No. Send the complete HTML file. If a messaging app only shows a preview, download the file and open it in a browser.

</details>

## Project structure

```text
chigiri-e-paper-collage/
├── skills/
│   └── chigiri-e-paper-collage/
│       ├── SKILL.md                    # Skill entry point and instructions
│       ├── requirements.txt            # Python dependencies
│       ├── agents/                     # Agent configuration
│       ├── assets/                     # Visual and interactive assets
│       │   ├── paper-backgrounds/      # Backing papers
│       │   ├── paper-palette.json      # Paper colors
│       │   ├── presets/                # Presets
│       │   └── source-return/          # Return animation and piece editor
│       ├── references/                 # Artistic and technical guides
│       │   ├── kimura-observation.md   # Notes on Setsu Kimura’s work
│       │   ├── subject-catalogue.md    # Subject ideas
│       │   ├── geometry.md             # Piece boundaries and geometry
│       │   ├── materials.md            # Photo selection and cropping
│       │   ├── assembly.md             # Tearing and assembly
│       │   ├── joint-review.md         # Review and revision
│       │   └── knowledge/              # Knowledge base
│       └── scripts/                    # Image processing and collage scripts
├── examples/                           # Usage examples
├── docs/                               # Development and validation guides
├── benchmarks/                         # Performance benchmarks
├── tests/                              # Automated tests
├── tools/                              # Development and export tools
├── .github/workflows/                  # Continuous integration
├── CONTRIBUTING.md                     # Contribution guide
├── README.md                           # English README
├── README.zh.md                        # Chinese README
└── LICENSE                             # MIT License
```

## Contributing

Share feedback, artwork, and material ideas in [Issues](https://github.com/Mobydick111/chigiri-e-paper-collage/issues). Which texture did you spot in a photo, and what did it become?

Read the [contribution guide](CONTRIBUTING.md) before opening a pull request. Share only work you have permission to show. Remove private photos, local paths, credentials, and interactive files containing source photos from public submissions.

## Credits and license

Thank you to [Setsu Kimura](https://x.com/setsu0107) for the inspiration.

The [MIT License](LICENSE) covers the project’s original code, documentation, and project-owned assets. Using the skill does not automatically place your photos or artwork under the MIT License. Third-party materials remain subject to their respective owners’ terms.

<details>
<summary>Third-party components, fonts, and icons</summary>

- Noor Mtir created the `sticker` and `lift` effects in [Paperlab 0.9.1](https://www.npmjs.com/package/paperlab/v/0.9.1), © 2026 Noor Mtir, licensed under [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0). The interactive page bundles these two components in minified form with Three.js 0.185.1 and Zod 4.6.7, both MIT-licensed. It ships with the [full licenses and credits](skills/chigiri-e-paper-collage/assets/source-return/vendor/NOTICES.txt).
- [Child Fun Sans, Tape Flow, and ZCOOL KuaiLe](skills/chigiri-e-paper-collage/assets/source-return/fonts) use the SIL Open Font License 1.1.
- The return icon adapts arrow-rotate-left from [Font Awesome Free 6.7.2](https://fontawesome.com/license/free), © Fonticons, Inc., under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It was redrawn with Canvas paths and a halftone effect.

</details>
