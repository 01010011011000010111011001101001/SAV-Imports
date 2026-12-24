//! The binary world `.dat` files, which the game knows by their names rather than by a magic.

/// A binary world `.dat`, as its file name says.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorldDat {
    HeightMap,
    DistantLights,
    WaterMap,
    WorldBlanket,
    NavPrecalc,
    CacheFile,
    SocialClubMetadata,
    AudioWorldSectors,
}

impl WorldDat {
    /// The world `.dat` the file name `leaf` names, in any case; `None` for any other name.
    pub fn of_name(leaf: &str) -> Option<Self> {
        let name = leaf.to_ascii_lowercase();
        if !name.ends_with(".dat") {
            return None;
        }
        let prefixed = [
            ("heightmap", Self::HeightMap),
            ("distantlights", Self::DistantLights),
            ("waterheight", Self::WaterMap),
            ("worldblanket", Self::WorldBlanket),
            ("navprecalc", Self::NavPrecalc),
        ];
        if let Some(&(_, dat)) = prefixed.iter().find(|(p, _)| name.starts_with(p)) {
            return Some(dat);
        }
        match name.as_str() {
            "metadata.dat" => Some(Self::SocialClubMetadata),
            "audioworldsectorsinfo.dat" => Some(Self::AudioWorldSectors),
            _ if name.ends_with("_cache_y.dat") => Some(Self::CacheFile),
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::WorldDat::{self, *};

    #[test]
    fn every_world_dat_is_known_by_its_name() {
        for (leaf, dat) in [
            ("heightmap.dat", HeightMap),
            ("HeightMapHeistIsland.dat", HeightMap),
            ("distantlights_hd.dat", DistantLights),
            ("waterheight.dat", WaterMap),
            ("worldblanket.dat", WorldBlanket),
            ("navprecalc.dat", NavPrecalc),
            ("gta5_cache_y.dat", CacheFile),
            ("metadata.dat", SocialClubMetadata),
            ("audioworldsectorsinfo.dat", AudioWorldSectors),
        ] {
            assert_eq!(WorldDat::of_name(leaf), Some(dat), "{leaf}");
        }
        for leaf in [
            "heightmap.xml",
            "dlclist.dat",
            "mymetadata.dat",
            "cache_y.dat2",
        ] {
            assert_eq!(WorldDat::of_name(leaf), None, "{leaf}");
        }
    }
}
