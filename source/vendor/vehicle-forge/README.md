# Vehicle Forge

![Vehicle Forge — Import. Build. Drive.](assets/branding/banner.svg)

**Developer Preview · v0.1.0-dev.1 · Windows x64 · GPL-3.0-only for original code**

Copyright © 2026 zexrox. See the [GNU GPL version 3](LICENSE) and
[third-party notices](THIRD_PARTY_NOTICES.md) for separately licensed components.
Vise Forge is a separate MIT-licensed project.

[First project](docs/GETTING_STARTED.md) · [Build](docs/BUILD.md) · [Architecture](docs/ARCHITECTURE.md) · [Contribute](CONTRIBUTING.md)

[Roadmap](ROADMAP.md) · [Issues](https://github.com/zexrox/vehicle-forge/issues) · [P0 issues](https://github.com/zexrox/vehicle-forge/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22priority%3A%20P0%22) · [Good first issues](https://github.com/zexrox/vehicle-forge/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22)

The immediate roadmap focuses on stock-like native add-on behavior, compatibility and stability, and setup and mod management for non-technical users. GLB/glTF is the reference path. GTA V conversion is available as an experimental developer preview.

Use Vehicle Forge Studio to import GLB/glTF models or convert GTA V mods with the optional experimental reader. Inspect the vehicle in 3D, edit its properties and compile an independent add-on for an isolated native session. The included Kestrel is an original four-wheel training model. Open it in the editor without installing a game.

![Kestrel in the Vehicle Forge OpenGL editor](docs/screens/editor.png)

A native add-on has its own identity, streamed resources and vehicle definition. It can coexist with the original template instead of taking its slot. Vehicle Forge separates the editable source package from the local native output. This keeps imported projects portable without embedding the title resources that supply compatible component and handling references.

[Workspace tour](docs/WORKSPACE.md) · [First contributor change](docs/DEVELOPER.md) · [Resource preparation](docs/RESOURCES.md) · [Vise Forge](https://github.com/zexrox/vise-forge)


## Launch the source preview on Windows

Install [standard CPython 3.12–3.15 x64 for Windows](https://www.python.org/downloads/windows/) and, if needed, the
[official Microsoft Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
Open PowerShell in your Vehicle Forge source checkout.

~~~powershell
./tools/Start-Studio.ps1
~~~

The launcher reuses a healthy project environment or selects the newest compatible stable interpreter and installs hash-pinned runtime wheels into a private checkout environment. Keep other Python versions installed. To choose a specific executable use `./tools/Start-Studio.ps1 -Python "C:\Python314\python.exe"`. See [startup troubleshooting](docs/BUILD.md#studio-interpreter-selection-and-recovery). The source repository includes the launcher and synthetic Kestrel project. Qt, Python, the Microsoft runtime and wheels come from their own distributors. Native package compilation and game launch also require the local prerequisites in the [build guide](docs/BUILD.md).

**Project library and game launch.** Choose a local project directory in Settings, including a different drive, and optionally copy existing projects with verification. Use **Launch Game** beside Compile + Install or on the welcome screen to prepare pending startup changes and start the selected compatible runner. See the [workspace guide](docs/WORKSPACE.md#project-library-location).

**Package status.** Open [Vehicle library or Package Manager](docs/WORKSPACE.md#package-status-and-install-review) to see pending changes for the selected runner. Compile + install and copying an installed package both show a read-only review before changing the library.

## Try Kestrel

With an empty library, select **Explore the Kestrel example**. You can also choose **Open Kestrel when finished** in **Local setup** or open [kestrel.vehicle](examples/kestrel/kestrel.vehicle) directly. Orbit the model and run **Validate project**. Save a copy before making changes. No game data is needed for offline editing and source validation.

## Working in Studio

Drop one model, project, source package or supported mod archive onto Studio, or choose **File > Auto Import Vehicle**. The [vehicle library](docs/WORKSPACE.md#vehicle-library) lets you search recent projects, distinguish installed packages from editable sources and reopen a project for compilation.

**Material Preview** shows available textures, material colors, reflections and emission under studio lighting. Switch to **Solid** to inspect shapes or **Wireframe** to inspect topology. This is an approximation of native rendering. Check paint, lighting and transparency in-game. Review inferred orientation, wheel labels, materials and components before accepting repairs.

Use **Build & Install > Check build prerequisites** before compiling. Source validation, compiler readiness and native gameplay are separate checks.

![Material inspection](docs/screens/materials.png)

## Import a GTA V vehicle (experimental developer preview)

**File > Import GLB / glTF** remains the supported standalone workflow. It requires no GTA V reader.

For authorized mod inputs, [build the optional CodeWalker helper](docs/GTA-V.md#local-reader-setup) using the .NET 8 SDK. In Studio, choose **File > Import GTA V Vehicle**, open a ZIP, supported RAR, OPEN DLC RPF or extracted folder, then select the model and Legacy or Enhanced edition. Studio converts readable YFT geometry and YTD textures into an editable GLB project. Check **Texture log** or **Build output** for missing images. Mods may depend on external shared dictionaries. Supply authorized same-edition dictionaries and reimport to recover those maps. Choose a unique add-on ID before compiling.

[Import steps, shared textures and native test results](docs/GTA-V.md) cover nested packages, missing dictionaries and conversion limits. An isolated native access violation after vehicle contact remains unresolved and could not be reproduced. Full collision stability is unverified.

## Lighting and occupant editing

Open **Vehicle → Lighting → Light emitters** to position the 14 native lamp joints even when Studio cannot identify an emissive mesh. Drag a marker, aim a headlamp with the rotation rings or enter exact values. Use **Emissive surfaces** to edit the visible LEDs separately. Reopen existing GLB/glTF or GTA V projects, review automatic placements, save and recompile. No reimport is required.

The Audi RS6 low-beam position change was confirmed in gameplay. Low and high beams still share an effective native position despite separate controls. Dynamic brake emission, independent output disabling and separate DRL, fog and center stop emitters remain open under [#14](https://github.com/zexrox/vehicle-forge/issues/14). See [lighting setup and limitations](docs/LIGHTING.md) for the existing Vise Forge pairing requirements.

In **Seats & Occupants**, enable **Show Occupants** to inspect scaled driver and passenger guides through the body as you edit the anchors. See the [workspace guide](docs/WORKSPACE.md).

## From a project to a package

Use a distinct internal identifier and confirm redistribution rights before sharing source assets. After [preparing GameData](#game-data--resources), select the compatible runner. **Compile** builds local resources. **Compile and install** also updates the selected library. Rebuild startup with the host stopped. Check registration in the companion menu before spawning.

The Phoenix-based compiler supports independent profiles with five editable handling values. Earlier Studio 27 trials compared all five on Vodka. The independent public-source test verified Kestrel's separate handling record, native spawn, entry and driving. It did not repeat the five comparative driving measurements. Other handling fields inherit the donor, the supported compiler does not select arbitrary donors, and entity deletion still depends on native script ownership and confirmation. See the [handling controls](docs/WORKSPACE.md#identity-and-handling) and [public acceptance evidence](docs/RELEASE.md#independent-public-source-acceptance).

![Component assignments](docs/screens/components.png)

## Current scope

| Workflow | Status |
| --- | --- |
| Source import, project editing and offline inspection | Available |
| Native compiler and local installation | Requires matching local reference inputs |
| Native startup, registration, spawning and driving | Passed on the [validated reference configuration](#runner-compatibility) |
| Distribution | Source only. Build native components locally. |

The [Vise Forge companion](https://github.com/zexrox/vise-forge) supplies the in-game menu. Local output may contain data derived from licensed inputs. Share only source assets you have permission to redistribute.

See [security policy](SECURITY.md), [known limitations](ROADMAP.md) and [third-party notices](THIRD_PARTY_NOTICES.md). An independent community project with no affiliation with Rockstar Games, Take-Two Interactive or upstream VISE maintainers.

[Developer interfaces](docs/API.md) · [Experimental research tools](research/README.md)

## Project workflow

![Workflow](assets/branding/flow.svg)

[Developer guide](DEVELOPMENT.md) · [Decisions](docs/DECISIONS.md) · [Support](SUPPORT.md) · [Community](CODE_OF_CONDUCT.md)

## Game Data & Resources

Build the [local native helper](docs/BUILD.md), then open **Settings → Game Data & Resources** or the first-launch assistant and choose your authorized GameData folder. Select **Scan and prepare** and confirm authorized processing. For the verified Windows x64 title build 1.0.2.1, the integrated SixNG reader reads the original startup XML from the matching `common.rpf` and title executable. Studio verifies the XML, caches it locally, and prepares the matching compiler references from the supported archives.

The direct path uses the helper you build with Vehicle Forge. A separate SixNG installation and manual XML export are unnecessary for the supported inputs. **Advanced** accepts authorized exports when needed. See [required files, hardware and fallback setup](docs/RESOURCES.md).

## Runner compatibility

| Host | Developer Preview status |
| --- | --- |
| Vodka 0.7.2 with Startup ABI 1 and title build 1.0.2.1 | Validated with integrated SixNG preparation, native registration, spawning and driving |
| VODKA 0.8.1 | Gameplay validated with existing packages, including GLB and GTA V imports, and restart |
| VODKA 0.7.7 and 0.8.0 | Native startup and registration verified, driving untested |
| VODKA 0.7.3–0.7.6 | Experimental, Cargo checks only |
| PascalVODKA and LARP City | Experimental. PascalVODKA 0.9.10 built and paired, GTX hardware untested |

Open **Settings → Runner profiles and compatibility**. Choose a version and an installed profile, then click **Set active runner**. Studio remembers that profile for **Compile + Install** and **Launch Game**. Unknown executables stay unverified even when a target version is suggested. See the [Studio instructions](docs/WORKSPACE.md#runner-selection) and [full compatibility matrix](docs/RUNNER_PROFILES.md).

Native startup requires a verified ABI-1 adapter. The stock Vodka executable does not provide the early startup notification. See the [release notes](docs/RELEASE.md) for the acceptance scope.

## From source asset to native session

![Import, configure, validate, compile, install, spawn and drive](assets/branding/workflow.svg)

![Component boundaries](assets/branding/architecture.svg)

![Startup lifecycle](assets/branding/lifecycle.svg)

[Developer quick start](docs/DEVELOPER.md) · [Interfaces](docs/API.md) · [Windows build](docs/BUILD.md) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md) · [Release notes](docs/RELEASE.md)

![Contributors welcome](assets/branding/contributors.svg)
