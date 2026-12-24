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
- Preview changes on the showroom podium before exporting; picture adjustments update the picture layer without reloading the entire workshop.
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

The reviewed application source now lives directly in this repository. Developers can browse files, clone the project, and propose changes without downloading a source ZIP. The compiled Windows application, donor cache, and update manifest remain under [Releases](../../releases/latest).

### Repository layout

| Path | Purpose |
| --- | --- |
| [source/](source/) | SAV Imports application, Qt UI, import, fitting, paint, export, and reviewed vendor source |
| [texture-encoder/](texture-encoder/) | Native texture encoder, Cargo lockfile, and vendored Rust dependencies |
| [requirements.txt](requirements.txt) | Version-locked Python dependencies |
| [rebuild-public-v9.py](rebuild-public-v9.py) | Windows packaging recipe |
| [runtime-input-index-public.json](runtime-input-index-public.json) | Required authorized non-code runtime inputs and checksums |
| [README-SOURCE.md](README-SOURCE.md) | Corresponding source, build and distribution guidance |

### Build from source

Clone the repository on Windows and create a compatible 64-bit Python environment. Install the pinned requirements and compatible Rust/Cargo toolchain. Obtain the authorized runtime inputs described in the manifest, or use [recover-v1.0-runtime-inputs.py](recover-v1.0-runtime-inputs.py) with the matching published executable to verify and recover supported inputs.

```powershell
git clone https://github.com/01010011011000010111011001101001/SAV-Imports.git
cd SAV-Imports
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe rebuild-public-v9.py C:\path\to\runtime-inputs
```

This source tree corresponds to the verified repository-link correction build **20261224045101**. The corrected release and catalogue addresses use the official account; the previous updater-bearing builds with the misspelled address require one manual download of the corrected EXE. See [ARCHER-EXPORT-AND-PICTURES.md](ARCHER-EXPORT-AND-PICTURES.md) and [README-SOURCE.md](README-SOURCE.md) for testing scope and rebuild limitations. Runtime assets and game data are intentionally not checked into Git. The repository retains third-party notices and separate asset licenses; consult [LICENSE](LICENSE) and [THIRD-PARTY-ASSET-NOTICES.md](THIRD-PARTY-ASSET-NOTICES.md).

### Release workflow

1. Make and test changes to the source in Git.
2. Increase the program build serial before building and auditing the Windows EXE with the verified packaging recipe and required runtime inputs. Run `python tests/test_repository_links.py` before publishing.
3. Generate the update manifest with `python scripts/make-update-manifest.py "dist/SAV Imports v1.0.exe"`. Publish the EXE under `SAV.Imports.v1.0.exe` and its manifest together under Releases. The donor cache remains a separate asset.

Historical source ZIPs and the matching Qt source are preserved under [Source and Dependency Archives](https://github.com/01010011011000010111011001101001/SAV-Imports/releases/tag/source-archives-v1.0.0). See [SCRIPT_GUIDE.md](SCRIPT_GUIDE.md), [AGENTS.md](AGENTS.md), and the [historical build reference](docs/BUILD-FILES-REFERENCE.md).

---

<div align="center">

**Built for creators. Designed to be improved.**

</div>
