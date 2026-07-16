# LS-50 support, Coolscan generalisation, and IR — session log 2026-07-16

Branch: `feat/ls5000-roll-scanning` (pushed to `origin`). Started from PR #497
(`rohanpandula:codex/ls5000-practical-parity`, Nikon LS-5000 roll scanning),
merged `main` into it, then generalised the feature to other Coolscans so a
**Nikon LS-50 ED / Coolscan V** (USB `04b0:4001`, 14-bit, 6-frame SA-21) works.

`make all` green throughout (format, lint, ty, ~2959 tests).

---

## 1. The constraint everything else follows from

`negpy/infrastructure/scanners/ls5000_single_pass/` is **not a driver**. It is a
byte-exact replay of a USBPcap recording (`oracle-ice-on-1.pcapng`) of one Nikon
Scan session against one LS-5000 on firmware **1.03**: 607 SCSI commands replayed
by sequence number, responses byte-compared, only five fields parameterised.

It refuses anything else in four independent, fail-closed places:

| Guard | Location |
|---|---|
| `usb.core.find(idProduct=0x4002)` — LS-50 is `0x4001` | `worker.py:1675` |
| INQUIRY must equal `("Nikon", "LS-5000 ED", "1.03")` | `worker.py:1606`, `:2779` |
| The recorded INQUIRY is SHA-pinned into the bundle chain | `plan.py:52`, `bundle.py:26` |
| `bit_depth` must be `0x10` (16); LS-50 reports 14 | `worker.py:1655` |

Two of its constants were found by experiment, not derived: the SEND(0x8f) page
must be exactly 37 records because "the device accepted that exact shape and
rejected otherwise well-formed 36-, 39-, and 40-record variants"
(`worker.py:1276`), and the `0xE7FD`/`0xD893` padding counter seeds
(`packed.py:112`). No LS-50 equivalent exists to look up — those facts live only
on the wire of the machine you intend to drive.

**So it cannot be parameterised onto another model.** It stays LS-5000-only and
keeps its name; it is one profile behind a generic layer, not the thing that
generalises. Other Coolscans scan through SANE `coolscan3`.

## 2. Merging main into #497

Seven conflicts, plus two files that auto-merged to the wrong thing with **no
conflict marker** — the dangerous part.

**IR heal.** #497 reverted main's IR architecture (#510 + later) back to its own
earlier pixel-mask `ir_heal.py`, and forced CPU-only rendering whenever IR dust
removal was on. Both healers would otherwise have run on the same frame.
`features/retouch/processor.py` and `retouch/logic.py` auto-merged to the reverted
version silently. Resolution: **main's heal wins**; dropped `ir_heal.py`, the
processor IR block, the `logic.py` re-export shim, `PipelineContext.ir_buffer`, the
geometry IR transform, and the duplicate sidebar IR section. The scanner half was
untouched — it writes `_IR.tif` sidecars, which main's existing path already
consumes (`TiffLoader` → `PreviewManager` → `ImageProcessor(ir_buffer=...)`).

**TIFF linear marker.** #497 added a private tag-65000 marker; main already infers
scanner-linear from dtype (untagged uint16, #516). The marker was a closed loop —
writer stamped it, the workflow's integrity check *required* it, the loader read it
— so all three had to go together or every capture would fail integrity. The
workflow test now asserts the contract through the loader instead.

**Kept:** the IR validity mask (`_IR_VALID.tif`), which main has no equivalent for.

**Batch lane.** Roll operations claimed no batch lane, so Batch Analysis or Auto
Crop All could start mid-scan and drive the render pipeline while the scanner moved
film. They now claim it via `_begin_batch`/`_end_batch`, and abort routes to the
worker's hardware-safe stop. The power assertion is still acquired first and stays
loud: a second roll operation remains a `RuntimeError`, not a busy lane.

**Capture bundle re-pin.** `make all` runs `make format` first, and ruff reflowed
the LS-5000 package (written at ~88 columns; this repo is `line-length = 140`). The
bundle pins SHA-256 of its own **source text**, so formatting broke its integrity
check and `make all` failed on a clean checkout. Re-pinned from the formatted
sources rather than exempting the package: ruff format is idempotent, so it is a
one-time reflow. **This changed `CAPTURE_BUNDLE_SHA256` to `b0de5657…`, which no
longer matches the `03df9baac7…` quoted in #497's validation evidence.** Nothing
hardcodes the digest; every consumer derives it from
`CAPTURE_BUNDLE_COMPONENT_SHA256`.

## 3. Coolscan profile registry

`negpy/infrastructure/scanners/coolscan/profiles.py` is the extension point: adding
a scanner means adding a `CoolscanProfile`, not touching an engine. It carries only
what the wire does not say (today: whether the packed engine can drive the device);
everything a device can report — dpi, depths, IR, multi-sampling, frame capacity —
is read live from SANE.

The UI no longer gates on a model string (`"LS-5000" in model.upper()`). Note the
LS-5000/LS-50 substring collision: resolution is longest-token-first, or an
"LS-5000 ED" would match the "LS-50" profile.

`ls5000_single_pass/` was deliberately **not moved** under `coolscan/`:
`PACKAGED_WORKER_MODULE` is a module-path string inside the hashed
`capture_process.py`, so moving it forces another bundle re-pin plus `build.py
--add-data` churn, for no functional gain.

## 4. LS-50 phase 1 — bugs found by probing real hardware

- **The depth combo silently sat on 8-bit.** A saved `16` does not exist on a
  14-bit scanner, `findData` returned `-1`, and the index was left on entry zero —
  while the UI still offered "14-bit (Best quality)". Every LS-50 scan would have
  thrown away half its bits, quietly.
- **coolscan3 takes the native depth but reports a 16-bit container.** `dev.depth =
  14` reads back 14; `get_parameters()` says **16**, and the data arrives
  **full-range** (max 65535, low bits populated — a rescale, not a `<<2` shift). So
  `params.depth == 16` was the wrong question for the dtype and the readback check;
  both now use `_sane_container_depth`. **No writer scaling and no
  `significant_bits` field are needed** — this was the session's biggest open
  question and the hardware answered it favourably.
- **`multi_sample` reported True on a scanner with no multi-sampling.** Presence is
  not capability: a backend advertises options it compiled in, then marks them
  `SANE_CAP_INACTIVE` per device. `_detect_ir`/`_detect_eject` already checked
  usability; `multi_sample`, `auto_exposure` and `registered_geometry` had the same
  flaw latent, now fixed through one `_has_usable_option` helper.

**A re-init fix was added and then reverted.** `refresh_devices()` briefly ran
`sane.exit()/init()` so film loaded after startup would be sensed, citing
coolscan3(5) BUGS ("if there is no film strip in the feeder when the backend is
initialized, the --frame option will not appear at all"). That reading is wrong:
coolscan3 senses the adapter in `cs3_full_inquiry()`, which **`sane_open()`** calls,
so a re-open already rebuilds the frame option. The option is fixed per *open*, not
per *init*. The cure was also unsafe — `sane_exit()` frees the device list that open
handles still point into, and `sane_get_devices()` refuses to run while any handle
is open. A test now asserts refresh never calls `sane.exit()`.

**Verified on hardware:** the LS-50 scans at 14-bit with frame selection over its
6-frame SA-21, through the real app.

## 5. Roll workflow on the LS-50

`RollScanService` is **not** a frame batcher — it is a two-pass *registration*
workflow (wide preview → detect film base/tails/edges → compute `subframe`/`br_y` →
human approval → fine scan). Registration is genuinely needed here: the frames are
misaligned, and the inter-frame gap **drifts** across the strip (row 81 on frame 2 →
row 62 on frame 6, camera spacing vs the scanner's fixed pitch), so a single
`subframe` constant could never fix it.

**The geometry already fits.** `RollRegistrationConfig` is not LS-5000-specific — it
is the Coolscan 135 frame window, shared across the family:

| | LS-50 (live) | RollRegistrationConfig |
|---|---|---|
| `br_y` max | `5958` | `maximum_br_y_device_px = 5958` |
| `br_x` max | `3945` (→3946 px) | LS-5000 `FINE_NATIVE_WIDTH = 3946` |
| frame pitch | `37.83965 mm` | `5959 × 25.4/4000 = 37.83965 mm` |
| preview rows @400dpi | `595.9` | `expected_full_preview_rows = 595` |

Unblocking it needed only: the depth rule widened (`SANE_SAMPLE_DEPTHS`, since
coolscan3(5) offers "8 or the maximum number of bits supported by the scanner (10,
12, or 14)"), and the CLI's LS-5000 recipe literals turned into flags (defaults
unchanged; an LS-50 roll is `--depth 14 --samples 1 --no-ir`).

**Verified:** `prepare --frames 1-6 --depth 14 --live` scanned all six wide previews
from the LS-50, at exactly the 595 rows the config expects.

### Open defect: `learn_film_base` picks the wrong material

Registration then refuses the roll. `learn_film_base` identifies dark shadow content
as film base:

| | R | G | B | transmission |
|---|---|---|---|---|
| real gap | 48876 | 16314 | 12856 | **0.98** |
| what it learned | 8766 | 2572 | 1354 | 0.05 |

Mechanism, traced end to end: frame 1's window contains the clear film **leader**,
which saturates to `[65532, 65532, 65532]` — `dist=8.8` from the gap cluster, so
frame 1 drops out of the gap's support. Frames 2–6's gaps cluster tightly
(0.01–0.065, radius 0.15), giving the gap 4/6 previews; dark scene content recurs in
5/6. Scoring is `(support_count, capped_rows, transmission)`, so **5 > 4 decides it
on the first element** and the transmission term — right by a factor of 20 — is only
the third tiebreak and never runs.

Candidate fixes, unresolved: exclude saturated rows from anchors (smallest blast
radius; would restore frame 1 to the gap's support); promote transmission physics
above raw support count (principled — film base *is* the roll's least-dense material
— but reorders scoring for LS-5000 users too); drop the preview exposure so the
leader stops clipping (treats the symptom).

Six real LS-50 previews are saved in the scratchpad for testing any fix against.

## 6. IR on the LS-50 — solved

**The finding:** IR is not gated by hardware or by model. `sane.h` keeps
`SANE_FRAME_RGBI` inside an `#if 0`, and `coolscan3.c` does:

```c
case CS3_OPTION_INFRARED:
        o.cap = SANE_CAP_SOFT_SELECT | SANE_CAP_SOFT_DETECT;
#ifndef SANE_FRAME_RGBI
        o.cap |= SANE_CAP_INACTIVE;      /* <-- always compiled in */
#endif
```

So `infrared` is `SANE_CAP_INACTIVE` (cap `0x25`) in **every stock sane-backends
build, for every Coolscan, including the LS-5000** — meaning NegPy's coolscan3
inline-IR strategy has never been reachable on a stock system. Setting the option
raises `AttributeError: Inactive option`.

**The data path was never gated. One capability flag was.** `s->n_colors = 4` sits
outside every `#ifdef`, so without the macro the backend already emits
`SANE_FRAME_RGB` with a 4-sample line — exactly the convention
`_reinterpret_channels` documents ("pieusb/coolscan3 convention: SANE_FRAME_RGB with
bytes_per_line = 4 x pixels_per_line x sample size"). That docstring is a fossil of
the contributor running a patched sane-backends themselves.

**The patch is to delete three lines** (`#ifndef` / `o.cap |= SANE_CAP_INACTIVE` /
`#endif`) from `CS3_OPTION_INFRARED`.

**Do NOT instead `#define SANE_FRAME_RGBI 0x10`.** That was tried first and is
wrong: it makes the backend *honest*, reporting frame format `0x10`, which
python-sane refuses outright — `_sane.error: Invalid frame format`, in both `snap()`
and `arr_snap()`, since its C reader only knows grey/color/red/green/blue. The
failure gives no clue why.

### Evidence

```
stock   : infrared cap=0x25 active=False        IR off -> ('color', …, 1818)  = 3ch
patched : infrared cap=0x05 active=True         IR on  -> ('color', …, 2424)  = 4ch
```

Full NegPy path, **no code changes** beyond the depth-container fix:

```
caps.ir_channel now: True      (was False on stock SANE)
scan OK
  rgb : (457, 303, 3) uint16
  ir  : (457, 303) uint16   min=240 max=51736 mean=44579
  ir_valid_mask: (457, 303)
  corr(IR,R)=+0.470  corr(IR,G)=+0.430  corr(IR,B)=+0.413   <- independent plane
```

`_detect_ir` → `_ir_strategy` → `"option"` → `_reinterpret_channels` (`(610,303,3)`
misread → `(457,303,4)` recovered) → `_split_rgbi` → `ir_valid_mask` all worked
first try on hardware they were never written for.

`samples_per_scan` correctly stays inactive: coolscan3 gates multi-sampling to
LS2000/4000/5000/8000, and the Coolscan V genuinely has none. That is why a packed
engine for the LS-50 would buy little — its headline "RGB 4x" is impossible on this
CCD, and IR is available far more cheaply here.

### Running it

`make run-ir` — as `make run`, but points `LD_LIBRARY_PATH`/`SANE_CONFIG_DIR` at a
locally built sane-backends. `make sane-rgbi-help` prints the rebuild recipe.
Default prefix `~/.local/share/negpy-sane-rgbi` (override with `SANE_RGBI=`). The
prefix is compiled into the backend search path, so the build cannot be *copied* to
a new location — it must be reconfigured.

**Nothing system-wide was touched**: `/usr/lib/sane` and `pacman -Q sane` (1.4.0-4)
are stock; the patched build is only used when you type `make run-ir`.

**This belongs upstream.** One capability flag disables working IR hardware on every
Coolscan, guarding a frame format the backend does not emit in that configuration.
That reads like a bug, and fixing it in sane-backends would give Digital ICE to
every Coolscan owner on Linux, not just this one.

## 7. Open items

- `learn_film_base` picks dark scene content over the film base (§5) — blocks the
  roll workflow on this film. Nothing else moves until a roll can register.
- **Unproven:** that the IR plane actually *improves* dust removal. It exists and is
  independent; that is not the same claim. Needs a 4000-dpi scan of a genuinely
  dusty frame through main's IR heal.
- No GUI roll entry for SANE Coolscans. `RollScanService` is CLI-only
  (`roll_scan_runner`). The LS-5000's "Load Roll Thumbnails" is the packed workflow
  and is correctly hidden for an LS-50.
- `docs/LS5000_ROLL_SCANNING.md` describes an LS-5000 + SA-30 workflow as though it
  were general; it sends non-LS-5000 owners hunting for a button that is correctly
  hidden. Left untouched by request, along with `CHANGELOG.md` and `CLAUDE.md`.
- PR #497 is still open on the contributor's fork and untouched. This branch has
  diverged materially (§2); the reasoning lives in the commit messages.
- `make run-ir` is marked TEMPORARY/local-only in the Makefile.
