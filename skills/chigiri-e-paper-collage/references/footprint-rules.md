# Physical source occupancy

Current rule: `pillow-support-cells-v1`. Candidate search, stock packing,
selection and final source checks use this rule. Image sampling is unchanged.
Historical OpenCV output is diagnostic evidence, not an acceptance oracle.

## Coordinates and reservation

An occupied output pixel `(x,y)` owns the half-open cell `[x,x+1) × [y,y+1)`.
The existing Pillow affine maps output edge coordinates to source edge
coordinates. Its sample center in source pixel-index coordinates is
`A(x+0.5,y+0.5)+t-0.5`. Compute each axis in float64, in the written multiply,
add, add, subtract order; do not convert to float32 or use an inverse warp or
BLAS dot product. At an exact integer use mathematical floor; no epsilon or
backend-dependent nearest rounding is involved.

For BICUBIC, reserve all integer taps from `floor(center)-1` through
`floor(center)+2`, inclusive, on both axes. Keep zero-coefficient endpoint taps
as a conservative allowance. Also reserve the source cells intersecting the
axis-aligned bounding box of the transformed physical output cell. This owns
the unsampled material between taps when a large source patch is minified.
The union remains shape-aware: disconnected papers and large holes need not
occupy their entire outer bounding rectangle.

For `area-lanczos-v1` with source scale `s > 1+1e-6-1e-12`, reserve a square with
integer pad `ceil(3*sqrt(2)*s)+2` around `floor(center)`. The actual sampler
first takes bicubic samples with factor `ceil(s)`, then downsamples using
Lanczos with three output pixels of support per axis. Rotation projects that
square lobe onto each source axis by at most `3*sqrt(2)*s`; the extra two source
pixels contain the initial bicubic taps. This also contains the physical cell.
Here `s` is the largest singular value of the linear affine, evaluated from the
closed-form largest eigenvalue of `A^T A` with scalar arithmetic. Both axes and
small shear within the renderer's similarity tolerance must be included. The
`1e-12` branch guard conservatively includes the renderer's `1+1e-6` switch
boundary despite floating-point norm rounding; pixel coordinate floors themselves
have no epsilon. The image sampler and its minification behavior are unchanged.
At smaller scales this algorithm uses the BICUBIC rule.

Bounds are half-open. Reject a proposed material cut if any reserved source
support is outside its crop, outside its valid-material mask, or inside an
unavailable region. Do not silently clip away support to qualify a candidate.

## Mapping to original inventory

Retain the source crop ledger's integer placement convention: crop origin is
`round(source_bbox_origin * inventory_size)` and crop extent is
`max(1, round(source_bbox_extent * inventory_size))`, with ties to even.

Within that extent, effective source pixel cell `[x,x+1)` maps to
`[x*parent_width/source_width, (x+1)*parent_width/source_width)`; likewise for y.
An inventory cell is occupied if it has a **positive-area intersection** with
any occupied effective cell. Exact edge contact alone does not add a cell.
Use integer ratios for these boundaries. Upscaling can reserve multiple cells;
downscaling must never erase a small occupied island. Crops and aliases of the
same physical sheet share the same inventory identity and collision checks.

The optimized implementation unions per-pixel support rectangles in a compact
difference grid, then queries inventory cell intersections using a compact
integral image. It allocates neither a full photograph warp nor a full parent
resize per candidate. The independent test reference paints rectangles in full
rasters and projects source row runs forward using integer geometry.

## Validation and migration

Candidate cache keys and material bindings include the current occupancy rule.
Search and review materials again when the rule changes; a prior search or
frozen choice cannot qualify stock under the new rule. Historical rendered
artifacts are not rewritten. Replay them using their original environment/code.
