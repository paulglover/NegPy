# Generic Coolscan support — phase 1: profile registry + LS-50 single frame

## Context

NegPy's roll scanning arrived (PR #497, now merged into `feat/ls5000-roll-scanning`)
as an LS-5000-only feature. The maintainer owns a **Nikon LS-50 ED / Coolscan V
(USB `04b0:4001`, 14-bit, SA-21 6-frame strip)** and wants the feature generalised
to "coolscan" so this scanner works and others can add their own devices.

### The constraint that shapes everything

`infrastructure/scanners/ls5000_single_pass/` **cannot be extended to other
devices by parameterisation.** It is not a driver. It is a byte-exact replay of a
USBPcap recording (`oracle-ice-on-1.pcapng`) of one Nikon Scan session against one
LS-5000 on firmware **1.03** with a captured SA-30 roll: 607 SCSI commands replayed
by sequence number, responses byte-compared, only five fields parameterised. It
refuses anything else in four independent, fail-closed places:

| Guard | Location |
|---|---|
| `usb.core.find(idProduct=0x4002)` — LS-50 (`0x4001`) never found | `worker.py:1675` |
| INQUIRY must equal `("Nikon", "LS-5000 ED", "1.03")` | `worker.py:1606`, `:2779` |
| Plan file's recorded INQUIRY is SHA-pinned into the bundle chain | `plan.py:52`, `bundle.py:26` |
| `bit_depth` must be `0x10` (16); LS-50 reports 14 | `worker.py:1655` |

Two of its constants were found by experiment, not derived: the SEND(0x8f) page
must be exactly 37 records because "the device accepted that exact shape and
rejected otherwise well-formed 36-, 39-, and 40-record variants" (`worker.py:1276`),
and the `0xE7FD`/`0xD893` padding counter seeds (`packed.py:112`). No LS-50
equivalent of those numbers can be looked up — they exist only on an LS-50's wire.

**So the replay engine stays LS-5000-only and keeps its name.** It becomes *one
profile* behind a generic layer, not the thing that generalises.

### What actually generalises

The LS-50 already has a working driver: SANE `coolscan3`. A live probe confirms it
enumerates and exposes `infrared`, `frame`, `frame_count`, `samples_per_scan`,
`ae`, `eject`, `depth [8,14]`, 44 resolutions to 4000 dpi. `SaneBackend.scan()` is
already reached by the Scan tab **with no model gate**. Most of the work is
un-blocking existing generic code, not writing new code.

## Approach

Extension point = a **device profile registry**. Adding a device means adding a
profile, not touching the engines.

```
negpy/infrastructure/scanners/coolscan/       ← new generic layer
  profiles.py     CoolscanProfile + registry (the extension point)
negpy/infrastructure/scanners/ls5000_single_pass/   ← unchanged, one profile's strategy
negpy/infrastructure/scanners/sane_backend.py       ← the other strategy, already generic
```

`ls5000_single_pass/` is **not moved**: its SHA-pinned bundle would need re-pinning
again (`PACKAGED_WORKER_MODULE` is a module-path string inside the hashed
`capture_process.py`) plus `build.py --add-data` churn, for zero functional gain.
The rename is at the feature/UI/docs level, where it means something.

### Step 1 — Measure the hardware — DONE, results below

Measured on the real LS-50 with film loaded, plus `coolscan3.c` (sane-backends 1.4.0)
and the sane-coolscan3(5) man page. Findings, which reshaped steps 3–4:

- **14-bit is a non-issue.** `dev.depth = 14` reads back 14, but `get_parameters()`
  reports depth **16** (`bytes_per_line = px*3*2`), and real data spans **0..65535**
  with low bits populated — coolscan3 rescales 14→16 itself. **No writer scaling, no
  `significant_bits` field, no `_to_uint16` branch.** Step 4 shrinks to two bugs.
- **IR is unreachable on any stock SANE, for every model incl. LS-5000.**
  `coolscan3.c`: `case CS3_OPTION_INFRARED: ... #ifndef SANE_FRAME_RGBI  o.cap |=
  SANE_CAP_INACTIVE; #endif`, and `sane.h` defines `SANE_FRAME_RGBI` **inside `#if 0`**.
  So `infrared` is always inactive (cap `0x25`). NegPy's existing fail-closed
  `_option_is_usable` already reports `ir_channel=False` correctly — the UI tells the
  truth, and a patched sane-backends would light the existing strategy up with no NegPy
  change. **No IR work in phase 1.** (The man page's "second scan / --batch-count=2"
  text is stale; the code does inline RGBI, so NegPy's assumption is right, just dead.)
- **`samples_per_scan` is model-gated** to LS2000/LS4000/LS5000/LS8000 — the LS-50
  genuinely has no multi-sampling. So `archival_supported` (needs `ir_channel and
  multi_sample`) is correctly false here; **do not touch that gate.**
- **`frame` needs film present at `sane.init()`**, per the man page BUGS section.
  Observed: parked `(1, 0, 1)` inactive → SA-21 loaded `(1, 6, 1)` active — the 6-frame
  strip, confirming the capacity model. Re-opening the device is not enough.
- python-sane returns 16-bit scans as `uint8` with doubled rows; must `.view(np.uint16)`.

### Step 2 — `coolscan/profiles.py`

`CoolscanProfile` (frozen dataclass), matched on SANE vendor/model (and USB id where
relevant), declaring: `capture_strategy` (`packed_replay` | `sane`), `frame_capacity`
(40 / 6 / None), `native_dpi`, `significant_bits`, `supports_packed_roll`.

Registry with `LS5000` (packed_replay, 40, 16-bit) and `LS50` (sane, SA-21 6, 14-bit),
plus a permissive fallback for any other `coolscan3:` device → `sane` strategy from
live caps. Unknown devices degrade to working single-frame SANE, never to a crash.

### Step 3 — Replace model-string gating with profile lookup

`view/sidebar/scan.py:_is_ls5000` (`"LS-5000" in model.upper()`) and its dependents
(`_can_configure_sa30_profile:624`, `_effective_roll_capacity:633`,
`_supports_ls5000_roll_workflow:647`, all the `== 40` capacity checks at `:641,644,651`)
become profile queries. The roll button must still resolve to LS-5000-only — the
packed workflow genuinely is — but by `profile.supports_packed_roll`, not a substring.

Also in `_populate_form`:
- **Depth combo silently lands on 8-bit** (`:786`): `findData(16)` → `-1` on `(8,14)`,
  index unchanged → index 0 = 8-bit. Default to `max(caps.supported_depths)`.
- **Frame spin disabled while parked** (`:811`): gated on `adapter_frame_capacity is not
  None`, which is `None` for a parked `(1,0,1)` constraint. Fixed by step 5's re-init.

Leave `archival_supported` (`:837`) alone — it needs `ir_channel and multi_sample`, both
legitimately false on an LS-50. Leave `_is_ls5000_silver_bw_recipe:556` alone too: it is a
genuinely LS-5000-shaped recipe, opt-in by parameter match, not a gate.

### Step 4 — depth handling in the SANE path

Two bugs, both from "requested 14, container 16":

- `sane_backend:2012` — `expected_dtype = np.uint16 if params.depth == 16 else np.uint8`
  → at `depth=14` expects uint8, gets uint16. Drive the dtype off the *container* depth
  from `get_parameters()`, not the requested option value.
- `sane_backend._validate_inline_rgbi_parameters:506` — `returned_depth != requested_depth`
  fails for 14 (container reports 16). Compare against the container depth. Note this is
  on the IR path, which is unreachable on stock SANE, so it is correctness-for-later, not
  a live blocker.
- `services/scanning/roll_service.py:_validate_recipe_values:142` — rejects
  `depth not in (8,16)` at recipe construction. Needed for phase 2's strip work.

No `_to_uint16` change and no `significant_bits` field: step 1 proved the data already
arrives full-range.

### Step 5 — Re-init SANE on device refresh

Per the man page BUGS section, the `frame` option's existence and range are fixed at
backend init, so loading film after NegPy starts leaves frame select permanently greyed
out. `refresh_devices()` (`sane_backend.py:1508`) currently only clears the cache
(`:1499`) and re-opens. Make it tear down and re-run `sane.init()`. Benefits LS-5000
users too.

## Explicitly out of scope (phase 2)

`RollScanService` already does N-frame SANE strip scanning — per-frame sessions,
resume, QC, explicit frame lists (`roll_service.py:1470`) — and is model-agnostic,
but has **no GUI entry point** (CLI `roll_scan_runner.py` only). Wiring it to a GUI
for the SA-21 6-frame strip is phase 2, deliberately after phase 1's first real scan
tells us how the hardware behaves. The packed replay engine is not touched in either
phase.

## Verification

1. **Probe** (step 1) — the measurement itself, on real film.
2. `make all` green (format, lint, ty, ~2891 tests). Note `make format` reflowing
   `ls5000_single_pass/` invalidates the capture-bundle hashes; it is currently
   idempotent and must stay that way.
3. New unit tests: profile registry resolution (LS-5000 → packed, LS-50 → sane,
   unknown coolscan3 → sane fallback); depth-combo default on `(8,14)`; 14-bit
   scaling in `_to_uint16`; a fake-SANE LS-50 caps fixture asserting the archival and
   frame gates enable.
4. Existing LS-5000 tests must stay green — proof the profile indirection changed no
   LS-5000 behaviour.
5. **Real scan** on the LS-50: `make run` → Scan tab → 14-bit + IR + frame select →
   verify the master's histogram is full-range (not 2 stops dark) and the IR plane is
   present and aligned.
