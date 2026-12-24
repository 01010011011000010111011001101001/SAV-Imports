//! GTA VI's formats, read as ordinary code.
//!
//! GTA VI has no source here to name a field by, so a name says the role the field was measured to
//! play. Reading comes first, and these are written too: headerless bodies, `.ttpf` texture packs,
//! text tables, saves, animations and map bodies; `container::rpf::rpf9` writes patched and rebuilt
//! archives.

pub mod accel;
// Its blocks decode through GTA V's channel codec, which `gta5` builds.
#[cfg(feature = "gta5")]
pub mod anim;
#[cfg(feature = "meta")]
pub mod anim_scene;
pub mod audio;
pub mod bcpack;
#[cfg(feature = "meta")]
pub mod characters;
#[cfg(feature = "meta")]
pub mod constellations;
#[cfg(feature = "meta")]
pub mod cutscene;
pub mod dialogue;
pub mod hash;
pub mod headerless;
#[cfg(feature = "meta")]
pub mod map;
pub mod map_grid;
pub mod map_names;
#[cfg(feature = "meta")]
pub mod mission_other;
pub mod mission_tables;
pub mod move_network;
#[cfg(test)]
pub(crate) mod mutated_tests;
pub mod names;
pub mod other_bodies;
#[cfg(feature = "meta")]
pub mod ped_assets;
#[cfg(feature = "meta")]
pub mod ped_catalogue;
pub mod platform;
pub mod save;
pub mod script_bodies;
#[cfg(feature = "meta")]
pub mod skin_tones;
pub mod slice_sources;
#[cfg(feature = "meta")]
pub mod terrain_tile;
pub mod text;
pub mod text_language;
pub mod texture_names;
mod tiling;
#[cfg(feature = "gta5")]
pub mod timecycle;
pub mod ttpf;
pub mod ui_tree;
#[cfg(all(feature = "gta5", feature = "meta"))]
pub mod water;
#[cfg(feature = "gta5")]
pub mod weather;
#[cfg(feature = "meta")]
pub mod world_state;

pub use ttpf::{Entry, Format, Header, Row, RowRole, Texture, TexturePack, TtpfError};
