<div align="center">

<img src="assets/banner-vector.svg" alt="SAV Imports Vehicle Studio" width="100%" />

# SAV IMPORTS

### Your models. Your cars. Your garage.

**A complete visual workflow for importing, fitting, styling and installing your own vehicles in GTA VI Story Mode.**

[![Release](https://img.shields.io/badge/VERSION-1.0-FF61B6?style=for-the-badge&labelColor=18121F)](../../releases) [![Formats](https://img.shields.io/badge/IMPORT-GLB%20%7C%20ZDR%20%7C%20FBX-9B62DE?style=for-the-badge&labelColor=18121F)](#supported-formats) [![Windows](https://img.shields.io/badge/PLATFORM-WINDOWS-FF61B6?style=for-the-badge&labelColor=18121F)](#requirements)

**[Download v1.0](../../releases)** · [Vehicle Collection](https://github.com/01010011011000010111001101001/SAV-Imports-Vehicles) · [Report an issue](../../issues)

</div>

---

## Build a car that feels like yours

SAV Imports puts the whole vehicle preparation workflow into one studio. Bring in your model, review the moving parts, align it to a compatible donor, change its stance and finish, then export an installable car. Your source model stays intact.

| 01 · IMPORT | 02 · REVIEW | 03 · FIT |
|:---|:---|:---|
| Open a model or an editable SAV project. | Detect and manually refine wheels, doors, panels, windows and steering. | Compare donors, align the steering reference and fine-tune body position and wheel size. |
| **04 · CUSTOMISE** | **05 · PAINT** | **06 · INSTALL** |
| Change complete wheel sets, add spoilers or custom attachments and set camber. | Personalise finishes, colours, gradients and tyre text in the garage. | Export a fitted GLB and native props; install to a verified compatible runner. |

## Get started · two downloads

1. Open **[Releases](../../releases)** and download the v1.0 application and **SAV Imports Donors.zip**.
2. Keep the two files in the same folder. Leave the ZIP compressed; the application validates and restores its matching cache on request.
3. Start SAV Imports. Choose **Performance Garage** for a lightweight workspace or **Complex Garage** for the detailed showroom.
4. Import your model or browse the ready-car catalog. Review and fit it, then follow **Export & Install** to select a compatible runner. Supply the authorized local native resources when prompted.
5. In Story Mode, open the shared SAV Imports menu using the key you chose in the installer.

> The donor ZIP is lossless. Its extracted byte count and SHA-256 are checked before use. Refer to the release integrity information to verify your downloads. No background installations or changes to original game archives are intended.

## Everything in one studio

- **Visual review:** automatic candidate detection, manual triangle and connected-surface selection, previews and undo.
- **Moving geometry:** reviewed wheels, doors, bonnets, boots, steering and rolling side glass. Motion depends on the actual model and compatible donor.
- **Precision fit:** transparent donor comparison, steering alignment, automatic tyre-floor lock with a manual recheck, axle and wheel size controls.
- **Parts library:** matched rim-and-tyre assemblies, complete spoilers, steering options and a racing seat; custom compatible GLB/ZDR parts can be attached to explicitly chosen body or moving-part targets.
- **Stance:** independent front/rear camber, width and positioning. The tilted wheel rotation axis follows the wheel assembly.
- **Paint room:** body and trim colours, gradients, applicable rim finishes, tyre lettering and two garage detail modes.
- **Optional Fit Lights:** only fit lights when you choose to; surface assignment and preview are explicit.
- **Finished GLBs:** export automatically saves an editable fitted model that can be reopened without starting the fit again.
- **Runner setup:** detect compatible runners, choose a different path, configure one shared menu key, and request VISE installation or repair when needed.

## Supported formats

| Format | Scope |
|:---|:---|
| **GLB** | Primary editable model format. |
| **ZDR** | Supported standalone drawable geometry; native material appearance may require manual confirmation. |
| **FBX** | Compatible static binary FBX with supported geometry and textures; not every FBX layout is supported. |

The app reports unsupported layouts rather than silently producing incomplete geometry. ZFT input, arbitrary rigs/animations and true collision deformation are not claimed as finished features.

## Requirements

- Windows 64-bit PC, compatible legally obtained game build and verified compatible runner.
- Authorized matching donor data and local native export resources as required by the selected runner. The donor cache is separate from the application.
- A model you own or have permission to use; adequate storage and memory. Performance Garage is recommended on lower-spec systems.

## Release & content updates

**Program:** use the settings menu's app release link or [GitHub Releases](../../releases) for new versions. The application and donor cache are separate so they can be versioned independently.

**Parts & vehicles:** the catalog has its own explicit update controls, allowing verified parts and additional finished cars to be released without rebuilding the application. The [SAV Imports Vehicles](https://github.com/01010011011000010111001101001/SAV-Imports-Vehicles) collection is reserved for future content updates.

## What has been tested

Local development tests exercised GLB and supported ZDR import, native payload construction, a binary FBX Range Rover import through installation and in-game spawn, editable fitted GLB round trips, parts and tilted wheel fitting, a spoiler in-game, manual window selection and isolated donor-cache restoration. Some model-specific material, lighting and animation behaviours still require in-game confirmation. Not every vehicle geometry supports every feature.

SAV Imports is an independent creator tool for **Story Mode**, not an official Rockstar Games product or online multiplayer modification.

## Build files & source

Want to inspect exactly how it works, build it yourself or contribute improvements?

**[SAV Imports — Build Files](https://github.com/01010011011000010111001101001/SAV-Imports-Build-Files)**

Versioned source, build scripts, dependency information and required third-party license notices are maintained separately. Please report reproducible issues without personal paths, credentials or proprietary game files.

---

<div align="center">

**SAV IMPORTS · VEHICLE STUDIO**

Built for creators. Designed to be improved.

</div>
