<div align="center">

<img src="assets/banner-vector.svg" alt="SAV Imports Vehicle Studio" width="100%" />

# SAV IMPORTS

**Your model. Your fit. Your garage.**

A guided vehicle-import studio for GTA VI Story Mode, built for creators who want to bring their own cars into the game without turning every import into a manual rigging project.

[![Development](https://img.shields.io/badge/STATUS-PRIVATE%20TEST-FF61B6?style=for-the-badge&labelColor=18121F)](../../releases)
[![GLB](https://img.shields.io/badge/IMPORT-GLB-9B62DE?style=for-the-badge&labelColor=18121F)](#workflow)
[![Windows](https://img.shields.io/badge/PLATFORM-WINDOWS-FF61B6?style=for-the-badge&labelColor=18121F)](#requirements)

[Releases](../../releases) · [Vehicle Collection](https://github.com/01010011011000010111011001101001/SAV-Imports-Vehicles) · [Issues](../../issues)

</div>

---

## A studio, not just an exporter

SAV Imports takes a reviewed 3D vehicle model through a visual fitting workflow, a paint workshop, and a compatible game-runner installation. You can see which geometry moves, correct the guesses, and keep the original source model intact.

| 01 — Import | 02 — Review | 03 — Fit |
|:--|:--|:--|
| Open a GLB model or saved SAV project. | Inspect wheel, door, bonnet, boot, steering and lamp candidates. Choose what actually moves. | Compare compatible stock donors, adjust car position, scale and wheel fit. |

| 04 — Paint | 05 — Install | 06 — Drive |
|:--|:--|:--|
| Personalize body, trim, rims, tyre sidewalls and gradients in the workshop. | Build reviewed parts and select a compatible runner. | Test the installed car in Story Mode using the F8 vehicle menu. |

## What's inside

- **Visual geometry review** — detect and refine individual meshes, connected pieces and smaller triangle regions; undo corrections without destructive edits.
- **Donor fitting** — compare seat positions, wheelbases, alignment and wheel placement using a verified compatible donor.
- **Moving parts** — reviewed doors, bonnets, boots, wheels and steering, including separately reviewed rolling side glass and passenger-side hinge motion.
- **Fit Lights** — pick actual LED or bulb surfaces instead of glazing, with independent headlight, tail-light and brake-light assignments.
- **Paint workshop** — body and trim colours, separate rim finishes, gradients and custom tyre sidewalls; performance and detailed garage modes.
- **Portable workflow** — a Windows executable is planned for the release channel; install packages are generated from reviewed inputs and local compatible resources.
- **Finished-car collection** — a separate versioned catalog lets users browse thumbnails and select individual finished cars. Catalog hosting is private during testing.

## Development status

This repository is being prepared for its first public release. The first rollout candidate has been built locally. No public binary or vehicle download has been published yet.

| Feature | Status |
|---|---|
| GLB import, visual review, manual corrections and fit | Working in local tests |
| Wheel motion, driver door, bonnet and boot | Demonstrated in-game on a reviewed vehicle |
| Body and tyre texture isolation | Demonstrated in-game on a reviewed vehicle |
| Passenger door and rolling glass | Native diagnostic package installed; live validation underway |
| Separate brake/tail lights and hazard flashing | Source checks passed; live validation pending |
| Road-projected headlights and genuine collision deformation | Experimental / not supported as finished features |
| Additional model formats | Not supported in the first release |
| Finished GLB round-trip and selective catalog downloads | Exact saved-model round-trip and offline UI tests passed; uploads not live |
| Per-model spawn queues and non-blocking notifications | Offline tests passed; live validation underway |

## Requirements

- Windows PC and a compatible, legally obtained game installation.
- A supported, compatible runner and its associated verified local resources.
- A GLB vehicle model you have permission to use.
- Sufficient memory and storage to view and compile your model. The detailed garage is optional for lower-spec systems.

## Release & vehicle updates

**SAV Imports:** [GitHub Releases](../../releases) will carry program builds and release notes.

**Finished vehicles:** [SAV Imports Vehicles](https://github.com/01010011011000010111011001101001/SAV-Imports-Vehicles) will carry a separate catalog and individual vehicle data. Cars and the program will have independent versions and release schedules. A self-contained Finished GLB includes the fitted model, original model, fit manifest and editable SAV project, so it can be installed or reopened without refitting twice.

No background downloads or automatic game installations. Only select the vehicles you want when updates become available.

## Community

The long-term goal is a readable source release that other creators can build on. Contributions, reproducible bug reports and improvements are welcome once the source and contribution guidance are published.

When reporting an issue, include your SAV Imports version, compatible runner version, donor, steps to reproduce and relevant logs. Please avoid sharing personal paths, credentials, proprietary game files or unlicensed models.

Use SAV Imports in **Story Mode**. This is an independent creator tool, not an official Rockstar Games product or online multiplayer modification. Respect the rights of vehicle model creators and the licenses of the tools and assets you use.

---

<div align="center">

**SAV IMPORTS • VEHICLE STUDIO**

Built for creators. Designed to be improved.

</div>