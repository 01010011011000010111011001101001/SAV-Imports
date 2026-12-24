# SAV Imports — Script guide

**Source · Fit pipeline · Workshop · Runtime**

[Main project](https://github.com/01010011011000010111011001101001/SAV-Imports) · [Historical source archives](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0)

> [!NOTE]
> This is a guide to the application-owned source modules, not a replacement for the upstream component documentation and license notices in the source bundle. Some modules contain guarded or disabled development code. Replacement steering wheels are disabled in v1.0; stock steering detection, alignment and motion remain available.

## Portable build scripts

| File | Purpose |
|:---|:---|
| `rebuild-public-v9.py` | Builds the isolated Windows application from the explicit release resource list. The internal filename is retained for developer continuity; the distributed app is v1.0. |
| `startup_splash_build.py` | Composes branded startup artwork and prepares the progress-enabled bootloader splash. |
| `boot-progress.tcl` | Updates the bootloader progress bar as bytes are unpacked. |
| `README-SOURCE.md` | Build prerequisites and reproduction notes. |

## Application sources

The files below are in the `source/` folder of the versioned source ZIP.

### Application shell and UI

| Script | Responsibility |
|:---|:---|
| `studio.py` | Main studio window, Import, Review, Fit and Paint workflow; coordinates shared viewport and editor state. |
| `sav_portable.py` | Isolated single-EXE entry point; no implicit game installs or provider probing. |
| `sav_imports.py` | SAV Imports: offline vehicle asset preparation. |
| `portable_runtime.py` | One-file SAV Imports session isolation and allowlisted helper dispatch. |
| `sav_dialogs.py` | App-owned modal chrome. |
| `sav_loading.py` | Branded startup splash and thread-safe, truthful loading status for SAV Imports. |
| `fit_task_hub.py` | Easy-mode Fit task hub. |

### Import, review and geometry

| Script | Responsibility |
|:---|:---|
| `fbx_import.py` | Conservative binary, static triangle FBX importer; never opens external assets. |
| `native_zdr_import.py` | Normalize supported stored standalone native ZDR meshes to editable GLB. |
| `geometry_candidates.py` | Extracts geometry islands and authored part cues for review. |
| `part_detection.py` | Conservative semantic articulation detection; evidence is not a guarantee. |
| `door_detection.py` | Recover door surfaces from original unwelded triangle connectivity. |
| `door_motion.py` | Shared source-space hinges used by Review, fitted manifests and overlay runtime. |
| `mesh_cut.py` | Non-destructive surface seam editor: welded graph and face flood fill. |
| `manual_glass.py` | Conservative front side-pane options for explicit manual rolling-glass review. |
| `light_fit.py` | Reviewable, source-face lamp surface fitting. |
| `steering_detection.py` | Conservative steering-wheel assembly discovery; no vehicle-name rules. |
| `steering_direction.py` | Physical signed steering rotation in the fitted vehicle frame. |
| `occupant_guides.py` | Offline donor occupant and wheel-face guides (never change vehicle geometry). |
| `group_export.py` | Prepare a reviewed GLB without discarding faces, UVs or source materials. |

### Fitting and styling

| Script | Responsibility |
|:---|:---|
| `donor_fit.py` | Exact stock donor catalogue and offline alignment helpers. |
| `wheel_camber.py` | Visual wheel camber around measured wheel hubs; no donor physics changes. |
| `wheel_floor_lock.py` | Shared measured tyre contact for Fit, Paint and fitted export. |
| `tyre_lettering.py` | Curved sidewall lettering projected exclusively onto verified rubber faces. |
| `paint_choice.py` | Source-safe independent body/secondary/interior painted-trim materials. |
| `paint_gradient.py` | Vehicle-space paint gradient sampling and portable glTF texture generation. |
| `paint_gradient_ui.py` | Compact gradient controls for the existing Paint layer inspector. |
| `paint_rotation_keys.py` | Paint-only A/D rotation, including focused viewport and non-editable controls. |
| `paint_catalog.py` | Ready car selector mounted inside the ordinary Paint workspace. |

### Optional parts and finished vehicles

| Script | Responsibility |
|:---|:---|
| `addon_asset_validation.py` | Validate user-selected, self-contained static glTF binary add-on parts. |
| `addon_commit.py` | Validates and records committed attachment placement while retaining original source data. |
| `addon_mount_contact.py` | Conservative vertical mounting-foot contact on reviewed source triangles. |
| `addon_parts_catalog.py` | Opt-in, versioned add-on part downloads beside the portable executable. |
| `addon_parts_ui.py` | Parts selection UI and non-destructive attachment preview / positioning. |
| `addon_placement.py` | Pure, non-destructive fitting hints. |
| `finished_cars_ui.py` | Finished-car catalog and local/imported car workflow. |
| `finished_catalog.py` | Explicit, data-only downloads for the SAV Imports Finished Cars collection. |
| `finished_glb.py` | SAV finished GLB 2.0 round-trip. |
| `starter_gallery.py` | Optional ready-made car collection; a single resident showroom and car selector. |

### Export, verified local resources and installation

| Script | Responsibility |
|:---|:---|
| `fit_export.py` | Bake the exact reviewed fit into a portable, material-preserving GLB. |
| `native_fit_export.py` | Convert a saved fitted vehicle to high-detail standalone native props, no refitting. |
| `portable_donor_cache.py` | Exact authorized prepared-cache restore; never accesses a game installation. |
| `portable_native.py` | Native preparation with user-supplied, already-exposed local resources only. |
| `portable_user_resources.py` | Portable, user-selected local resource locations. |
| `runner_install.py` | Install a generated SAV vehicle directly into a selected closed VISE runner. |
| `sav_vise_repair.py` | Repair only the 1.0.2.1 VISE runtime files from the proven official 0.9.0 bundle. |
| `vise_preflight_ui.py` | Embedded VISE preflight; no repair without an explicitly verified provider. |
| `build_installer.py` | Portable builds install through SAV Imports' verified shared registry only. |
| `compile_glb.py` | Disabled historical direct compiler; the portable workflow uses verified local resources instead. |
| `overlay_package.py` | Generate reusable VISE add-on props and bone motion script from a saved native fit. |
| `overlay_registration.py` | Shared loose am_electronics archetype registration; no original archive modifications. |
| `spawn_menu.py` | Shared spawn menu for verified SAV Imports runner installs. |
| `overlay_motion_helpers.luau` | Runtime motion helpers for articulated fitted props. |
| `overlay_runtime.luau` | Runtime visual prop bindings for supported fitted vehicles. |
| `spawn_menu.luau` | Shared in-game menu behaviour; selects installed entries. |

### Garage and renderer

| Script | Responsibility |
|:---|:---|
| `garage_annex.py` | Optional attached four-bay garage parking extension, physical metre coordinates. |
| `garage_architecture.py` | Individually modelled industrial architecture for the Paint-only workshop. |
| `garage_coilover.py` | Authentic NVIDIA SimReady coilovers placed directly on the showroom floor. |
| `garage_diagnostics.py` | Wall-mounted real monitor meshes and original automotive diagnostic graphics. |
| `garage_display_lod.py` | Display-only showroom LOD selection, never affects source/import/native fit. |
| `garage_engine_hoist.py` | Static, preview-only engine removal station, meters, Y-up, front +Z. |
| `garage_floor.py` | Detailed independent floor component for the SAV Imports workshop. |
| `garage_frustum.py` | Conservative visibility proof for optional Paint draw submissions. |
| `garage_full_cache.py` | Session-lifetime canonical full-workshop preload, entirely CPU-side. |
| `garage_gpu_preload.py` | Paced shared-context texture residency for the preloaded full workshop. |
| `garage_gpu_upload.py` | Bounded first-Paint GPU work. |
| `garage_hoist_lod.py` | Optional low-memory static display derivatives for the verified original NVIDIA crane and V8. |
| `garage_installed.py` | Read-only installed-vehicle preview inventory for the SAV Imports garage. |
| `garage_lg_diagnostics.py` | LG showroom displays with exact housing, physical mount and native aspect. |
| `garage_optional.py` | Recoverable showroom artwork, never a blocker for editing or vehicle export. |
| `garage_paint_residency.py` | One retained Paint renderer on the Fit widget's existing OpenGL context. |
| `garage_parking_lift.py` | Standalone visual four-post storage lift, original CC0 hydraulic lift detail meshes plus individually modeled storage platform, mechanical fittings and photo-based steel maps. |
| `garage_performance.py` | Low-budget Paint preview: open floor, actual podium and car lifts only. |
| `garage_photoprops.py` | Poly Haven CC0 workshop assets assembled for the SAV Imports paint preview. |
| `garage_progress.py` | CPU builder progress events. |
| `garage_real_lights.py` | Actual CC0 Poly Haven fluorescent fixtures for the Paint-only workshop. |
| `garage_render.py` | SAV paint studio lighting: world-space overhead fixtures, soft shadow map. |
| `garage_room_maps.py` | Reference-matched room PBR maps, actual CC0 photographed Poly Haven textures. |
| `garage_scan_motion.py` | Bounded background turntable for the side-only diagnostic chart regions. |
| `garage_scene.py` | Paint-only 3D workshop. |
| `garage_turntable.py` | Paint-only scene transform. |
| `garage_tyre_rack.py` | Rail-supported conversion of the actual CC0 Poly Haven worn metal rack. |
| `garage_warehouse_wall.py` | Exact NVIDIA SimReady exterior lower-wall crop, with original material UVs. |
| `garage_warmup.py` | Best-effort immutable Paint source warmup. |
| `garage_workstation.py` | Original CC0 Tevy full tool chest and workbench, all source drawer meshes. |

## Upstream components and licenses

The bundled upstream source has its own notices, authorship and license files. Read those alongside the pinned dependency information. Media and donor data are supplied separately; credentials, personal paths and raw proprietary game archives must not be added to the source tree.

**SAV IMPORTS · Built for creators. Designed to be improved.**

### Current Paint and updater modules

- `source/paint_decals.py` and `source/paint_decals_ui.py`: picture projection and interactive editing.
- `source/studio.py` and `source/garage_render.py`: picture-layer-only refresh, retaining the loaded workshop.
- `source/program_updater.py` and `source/program_updater_ui.py`: verified GitHub release metadata, update download, and safe replacement.
- `source/finished_catalog.py`: separate vehicle catalogue and vehicle releases.
