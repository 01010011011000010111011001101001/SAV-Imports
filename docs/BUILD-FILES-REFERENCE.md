> **Historical reference:** This document describes the previous Picture Refresh build (20261224041001). The current source is checked in at the main repository root; see the [main README](../README.md) for the latest build. Historical source archives and matching Qt source are available [here](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0).

<div align="center">

# SAV Imports · Build Files
**Developer reference / Source distribution / Build pipeline**

![Windows](https://img.shields.io/badge/platform-Windows-7352A0)
![Python](https://img.shields.io/badge/runtime-Python-E38CE5)
![Qt](https://img.shields.io/badge/UI-Qt%20%2F%20OpenGL-7352A0)
![Version](https://img.shields.io/badge/release-v1.0-9C59C7)

[Application & releases](https://github.com/01010011011000010111011001101001/SAV-Imports) · [Module index](../SCRIPT_GUIDE.md) · [AI / contributor guide](../AGENTS.md)

</div>

> [!NOTE]
> This repository is the technical companion to SAV Imports. The source archive includes application code, build recipes, dependency pins, runtime-input manifests, and corresponding vendor code. It is not the end-user installer or a dump of game files.

## 01 · Source distribution

[Download the current v1.0 Picture Refresh Build source archive](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0) · [Original v1.0 source](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0) · [Original developer handoff & runtime recovery helper](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0)

Current source SHA-256: `8fc5296e014dc07ff52e0e273f46a291875b231161315cd634ded3387b203ce7`

> [!IMPORTANT]
> **Export hotfix:** the original public EXE omitted the Vehicle Forge native texture encoder. The current source adds a texture-only Rust encoder with locked, vendored dependencies, corrects resource validation and performs an encoder preflight before the native-export worker starts. The application packaging recipe builds the encoder and includes it at `vendor/vehicle-forge/tools/vehicle-texture-dictionary.exe`. No donor cache changes are required.

> **Final v1.0:** embedded registration and metadata helpers, verified VISE setup and automatic donor references remove the routine Local Resources prompt. `paint_gradient.py` and `native_fit_export.py` produce square native gradient textures without changing the fitted mesh; `overlay_runtime.luau` illuminates confirmed brake surfaces when reversing. Live tests on Supra GT500 and Bugatti Divo passed. See `GRADIENT-AND-LIGHTS.md` inside the current archive.

| Entry | Role |
| --- | --- |
| `source/sav_portable.py` | Portable application entry point and isolated startup |
| `source/studio.py` | Main Qt editor, workflow and viewport orchestration |
| `source/vendor/vehicle-forge/` | Reviewed upstream compiler and support source |
| `rebuild-public-v9.py` | PyInstaller build recipe; internal filename retained, output version is v1.0 |
| `requirements.txt` | Exact Python library versions |
| `texture-encoder/` | Texture-only Rust source, Cargo lockfile, vendored dependencies and license notices |
| `EXPORT-HOTFIX.md` | Native-export fix, build steps and dependency scope |
| `frozen-imports-release.json` | Frozen dynamic import inventory |
| `runtime-input-index-public.json` | Required non-code asset paths, sizes and SHA-256 values |
| `approved-public-assets/` | Reviewed add-on catalog and associated attribution |
| `source/starter-cars/` | Fitted starter vehicle recipes and catalogue |
| `LICENSE`, `licenses/`, `runtime-notices/` | License and third-party requirements |

### December 24 creator and reliability update

- Paint → Add Picture imports PNG/JPEG with editable placement, rotation, scale and 2–20 mm surface offset. Pictures survive project restoration and native export; confirmed in-game on Archer.
- Full wheel selection and manual geometry correction, explicit moving approvals, part transfer/deletion, durable add-on assets, compact per-prop resources and bounds-aware spawn lookup. Skyline native installation and spawn verified with fixed doors.
- `program_updater.py` and `program_updater_ui.py` implement in-app release checking, download integrity, restart/replacement and backup. Publish the exact `SAV.Imports.v1.0.exe` and `SAV.Imports.update.json` together; build serial `20261224041001`, tag `v1.0.0`. Increase build serial on subsequent releases and regenerate manifest from the exact executable.

- Picture-only refresh: `studio.py` reprojects the decal layer without rebuilding the fitted workshop. `garage_render.py` preserves the static geometry buffers and material textures, updating only the picture tail. Archer preview and real OpenGL regression passed.

## 02 · Architecture

```text
GLB / supported FBX / ZDR
         |
         v
Import & normalize -> Review part ownership & pivots
         |                      |
         v                      v
Prepared donor -> Fit / floor lock / positioning / camber
         |
         v
Paint / materials / fitted GLB project
         |
         v
Verified native export -> removable runner installation
         |
         v
Installed catalog / shared menu / workshop
```

- Import: `fbx_import.py`, `native_zdr_import.py`, `geometry_candidates.py`.
- Geometry: `part_detection.py`, `door_detection.py`, `manual_glass.py`, `light_fit.py`.
- Fit: `donor_fit.py`, `wheel_floor_lock.py`, `wheel_camber.py`, `steering_detection.py`.
- Add-ons: `addon_parts_catalog.py`, `addon_placement.py`, `addon_commit.py`.
- Persistence: `finished_glb.py`, `finished_catalog.py`, `fit_export.py`.
- Native export and installation: `native_fit_export.py`, `overlay_package.py`, `runner_install.py` and the vendor compiler.
- Rendering: `garage_scene.py`, `garage_render.py`, `garage_performance.py` and the garage-specific modules.

See the [complete script index](../SCRIPT_GUIDE.md) for module-level responsibilities.

## 03 · Build from source

On Windows, extract the archive. Use a compatible 64-bit Python interpreter, Rust 1.95+ with Cargo, and the pinned Python dependencies in an isolated environment. The hotfix rebuild script compiles the texture encoder with `cargo build --release --locked --offline` before packaging.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe rebuild-public-v9.py C:\path\to\runtime-inputs
```

> [!IMPORTANT]
> The runtime-input directory must match the paths, sizes and hashes in `runtime-input-index-public.json`. This source-only archive excludes native carrier files, game data, prepared donor data, and separately licensed model/texture binaries. Obtain compatible, authorized inputs independently. The build will fail on missing or mismatched inputs, rather than silently package unverified files. Exact dependency availability and upstream license terms also apply.

Use `recover-v1.0-runtime-inputs.py` inside the current source archive with the final EXE (SHA-256 `b6de918f1fcc1929d5eb362f2fc176e94b638b117a9f45a462d8f9c58c16bfcb`); it verifies 1,380 files and 1,854,498,652 bytes. The original developer handoff is historical. See its `BUILD-AND-QT-REPLACEMENT.md` for exact commands, dependency notices and rebuilding with modified Qt. A dry run resolved all 1,503 packaging data inputs; a full clean rebuild with modified Qt has not yet been demonstrated.

The build uses ordinary PyInstaller one-file mode, without UPX. Output is `dist/SAV Imports v1.0.exe`. This reproduces the packaging recipe, not a promise of byte-identical executable output across toolchain versions.

## 04 · Engineering contracts

| Boundary | Invariant |
| --- | --- |
| Import | Validate file type and geometry; reject unsupported layouts explicitly. |
| Fitment | Preview and committed values must agree; preserve tire-floor contact while adjusting the wheels. |
| Part ownership | Attachments inherit the owning body or moving part's transform and highlight. |
| UI | Keep guided and advanced controls synchronized; do not remove manual correction routes. |
| Export | Never silently modify original game archives. Validate destination and native resource compatibility. |
| Updates | Program releases and vehicle catalog updates are distinct channels. |
| Cache | Verify the ZIP and unpacked cache separately before atomic placement. |
| Release | Steering replacement is disabled for v1.0; stock steering remains available. |

## 05 · Testing & extension

- Exercise GLB round-trips and malformed imports before changing parser behavior.
- Check wheel fit, axle controls, floor contact, mirrored door and glass movement and undo/commit operations.
- Test repeated modal open/close and switching between Performance and Complex Garage.
- Exercise corrupt and renamed cache files, insufficient disk space, fresh portable startup, and clean shutdown.
- Validate frozen startup and native compatibility separately. Verify the packaged texture encoder exists, compare RGB, RGBA, linear and two-channel output, and complete a native export using the exact frozen download. Offline transforms do not prove in-game motion.
- Use a disposable runner for native installation tests; preserve original game files.

For AI-assisted changes, start with [AGENTS.md](../AGENTS.md), then inspect the actual source rather than relying on this overview as an API specification.

## 06 · Distribution & notices

Review `README-SOURCE.md`, `LICENSE`, and `THIRD-PARTY-ASSET-NOTICES.md` inside the archive before distributing modified builds. Separately licensed assets and binary dependencies retain their own terms.

---

<div align="center">

**Built for creators. Designed to be improved.**

[Back to SAV Imports](https://github.com/01010011011000010111011001101001/SAV-Imports)

</div>
