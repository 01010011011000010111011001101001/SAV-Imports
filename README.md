<div align="center">

<img src="assets/sav-splash-banner.png" alt="SAV Imports" width="900">

# SAV Imports
### Vehicle Studio — v1.0

**Import. Fit. Personalise. Install.**

![Version](https://img.shields.io/badge/version-1.0-9C59C7)
![Platform](https://img.shields.io/badge/platform-Windows-7352A0)
![Formats](https://img.shields.io/badge/import-GLB%20%7C%20FBX%20%7C%20ZDR-E38CE5)

[Download](../../releases/latest) · [Get started](#get-started) · [Features](#features) · [Build files & source](#build-files--source)

</div>

## Your garage, your way

![Paint Studio with a purple Toyota Supra GT500 on the rotating podium](assets/paint-studio.jpg)

*Paint Studio: inspect finish, materials and wheel styling under showroom lighting.*

![Complex Garage with vehicles displayed on lifts](assets/complex-garage.jpg)

*Complex Garage: an example user-installed collection. Cars shown are not necessarily included in the release.*

| Performance Garage | Complex Garage |
| --- | --- |
| Lightweight scene for faster editing | Detailed workshop environment |
| Focus on the selected vehicle | Expandable space and installed cars displayed on lifts |
| Lower visual overhead | Richer lighting, props and showroom details |

> [!TIP]
> Choose Performance Garage if you prefer responsiveness or are working on a lower-spec PC. Switch to Complex Garage for the full workshop presentation.

## Get started

1. Download the Windows executable and **SAV.Imports.Donors.zip** from [Releases](../../releases/latest).
2. Place both downloads in the same writable folder. Leave the donor ZIP compressed; SAV Imports locates and verifies it automatically.
3. Open SAV Imports and allow the first cache restore to complete.
4. Import a compatible model, review its parts, fit it to a prepared donor, and open Paint Studio.
5. Use Export & Install with a compatible runner. The bundled native tools, VISE setup and matching donor references are detected automatically.

> [!IMPORTANT]
> The compressed donor cache is lossless. The app verifies both the archive and extracted data. Keep the EXE and ZIP together for first startup. Allow additional free space for extraction and working files.

## Features

### Import & review
- GLB, compatible static binary FBX, and supported ZDR model import.
- Automatic scale normalization and editable orientation.
- Part detection and manual selection for wheels, doors, bonnet, boot, rolling side glass, lights and stock steering.
- Colour-coded ownership, part preview, test movement and manual correction. Detected candidates become movable only after explicit approval.
- Manually add missing tyre geometry to rims, transfer and remove pieces, and delete unwanted detected parts.
- Guided workflow with precision controls available when needed.

### Fit & customise
- Prepared donor comparison and steering-position alignment.
- Automatic tyre-floor alignment, plus manual recheck.
- Wheel size, width, position and front/rear/both adjustment; camber at the final fit stage.
- Replacement wheel sets, assembled spoilers and a race-seat attachment.
- Compact axis-constrained movement and rotation for supported props.
- Fitted GLB and embedded project recipe for reopening a prepared car.

### Paint Studio
- Body paint, supported material assignment, gloss, gradients and wheel finishes.
- Tyre-sidewall text, font, size, repeats and supported colour controls.
- **NEW: Add Picture** — import PNG or JPEG and place it on an eligible body or movable-panel surface. Resize, rotate and lift it slightly (2–20 mm, default 8 mm). Add up to six pictures to create custom livery-style designs. PNG supports transparent cutouts. Pictures persist on save/reopen and export; verified in-game on the Archer.
- Preview changes on the showroom podium before exporting.
- Built-in Toyota Supra GT500 and Lancia 037 Stradale starter vehicles.

### Garage & installation
- Performance and Complex Garage options.
- Browse installed cars on workshop lifts; manage and revisit fitted cars.
- Export compatible native ZDR assets using the bundled verified compiler and resources.
- Shared SAV Imports menu binding for installed vehicles.
- VISE compatibility preflight and repair options where applicable.
- In-app program updates: check, download, verify and install with restart from SAV Imports. Separate vehicle-catalog updates.

> [!NOTE]
> Automatic detection and paint support depend on the source mesh and materials. Imported tyre-sidewall colour is not supported. Replacement steering wheels are disabled in v1.0 while their fit/rotation workflow is improved; stock steering is retained.

## Supported formats

| Import | Scope | Output |
| --- | --- | --- |
| GLB | Vehicle and supported part meshes | Editable fitted GLB; compatible native ZDR export |
| FBX | Supported static binary FBX subset | Editable fitted GLB; compatible native ZDR export |
| ZDR | Supported native drawable input | Compatible native ZDR export |

The native export toolchain is bundled; the companion donor ZIP provides the matching prepared references. Arbitrary full-vehicle ZFT import is not supported in v1.0.

## Requirements

- 64-bit Windows and a supported OpenGL-capable graphics device.
- Sufficient free disk space for the portable executable, cache extraction and working files.
- A compatible local runner for in-game installation. Keep the donor ZIP alongside the executable.
- A lawful copy of the game and permission to use the models and parts you import.

Original game files are not intended to be modified. Use verified installation locations and keep backups. Offline validation is distinct from in-game compatibility.

## Known issues / bugs

> [!WARNING]
> Changing in-game graphics or texture-quality settings while using imported cars can corrupt their materials or shaders. Respawning the vehicle might not fix it; restart the game after changing those settings.

- Material behavior and light support depend on the original mesh and confirmed lamp surfaces.
- Multi-stop paint gradients and reverse/brake-light behaviour were tested in-game and corrected in the current release.

## Release & content updates

Download this updater-enabled version once from [Program releases](../../releases/latest). For future updates, use **Settings → Check for program updates** inside SAV Imports. It downloads and validates the release, then asks to restart and safely replace the EXE with a recoverable backup. The updater reads the small `SAV.Imports.update.json` release asset automatically; users do not install it separately. Program and vehicle updates remain separate, and the donor cache need not be replaced for each program update.

## Build files & source

For developers and AI-assisted contributors, the [SAV Imports Build Files repository](https://github.com/01010011011000010111001101001/SAV-Imports-Build-Files) includes the versioned source archive, architecture notes, module guide, build instructions, dependency versions, runtime input manifests and contribution guidelines.

---

<div align="center">

**Built for creators. Designed to be improved.**

</div>
