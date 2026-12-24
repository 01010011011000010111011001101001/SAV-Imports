//! What an RPF9 entry is, as its row says: a 24-byte row by its class byte, a 20-byte row by its
//! resource type code. A byte or code no table names prints as its hex.

use std::borrow::Cow;

use super::gta6_archive::Gta6Archive;

/// The label of a 24-byte row whose class byte says only that it holds a file.
pub const PLAIN_FILE: &str = "file";

/// What an entry is, as a row's class byte or type code names it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Gta6Kind {
    Archive,
    Resource,
    MoveNetwork,
    Gfx,
    Pso,
    /// Its body is an offset table of object trees, `OtherBody::ObjectTrees`.
    ObjectTrees,
    SpanGrid,
    HeightMap,
    /// Its rows hold XML, PSO and movies alike.
    File,
    Drawable,
    Fragment,
    DrawableDictionary,
    TextureDictionary,
    Bound,
    HeaderlessMetadata,
    AccelerationStructure,
    AccelerationDictionary,
    Resource0x12,
    ClipDictionary,
    Resource0x45,
    Animation,
    Particles,
    MapData,
    MapTypes,
    Resource0x4d,
    NavigationMesh,
    FrameFilterDictionary,
    Cloth,
    ScriptProgram,
    KeyedBlobDescriptor,
    Dictionary,
    NavigationOctree,
    NeighbourTable,
    MorphTarget,
    AssetIndex,
    TextTable,
    KeyedBlob,
    NavigationMetadata,
}

impl Gta6Kind {
    /// The kind a 24-byte row's class byte names; `None` where no table names it.
    pub fn from_class(byte: u8) -> Option<Self> {
        CLASSES
            .iter()
            .find(|(b, _)| *b == byte)
            .map(|(_, kind)| *kind)
    }

    /// The kind a 20-byte row's resource type code names (stripping [`TYPE_DEFLATED_BIT`]); `None` where no table names it.
    pub fn from_type_code(code: u32) -> Option<Self> {
        let bare = kind_code(code);
        TYPES
            .iter()
            .find(|(c, _)| *c == bare)
            .map(|(_, kind)| *kind)
    }

    /// The kind of a row: its class byte where it is a 24-byte row, else its type code; `None` where no table names it.
    pub fn of(class: Option<u8>, type_code: Option<u32>) -> Option<Self> {
        match (class, type_code) {
            (Some(class), _) => Self::from_class(class),
            (None, Some(code)) => Self::from_type_code(code),
            (None, None) => None,
        }
    }

    /// The words a person reads for the kind.
    pub fn label(self) -> &'static str {
        match self {
            Self::Archive => "archive",
            Self::Resource => "resource",
            Self::MoveNetwork => "MoVE network",
            Self::Gfx => "GFX",
            Self::Pso => "PSO",
            Self::ObjectTrees => "object trees",
            Self::SpanGrid => "span grid",
            Self::HeightMap => "height map",
            Self::File => PLAIN_FILE,
            Self::Drawable => "drawable",
            Self::Fragment => "fragment",
            Self::DrawableDictionary => "drawable dictionary",
            Self::TextureDictionary => "texture dictionary",
            Self::Bound => "bound",
            Self::HeaderlessMetadata => "headerless metadata",
            Self::AccelerationStructure => "acceleration structure",
            Self::AccelerationDictionary => "acceleration dictionary",
            Self::Resource0x12 => "resource 0x12",
            Self::ClipDictionary => "clip dictionary",
            Self::Resource0x45 => "resource 0x45",
            Self::Animation => "animation",
            Self::Particles => "particles",
            Self::MapData => "map data",
            Self::MapTypes => "map types",
            Self::Resource0x4d => "resource 0x4d",
            Self::NavigationMesh => "navigation mesh",
            Self::FrameFilterDictionary => "frame filter dictionary",
            Self::Cloth => "cloth",
            Self::ScriptProgram => "script program",
            Self::KeyedBlobDescriptor => "keyed-blob descriptor",
            Self::Dictionary => "dictionary",
            Self::NavigationOctree => "navigation octree",
            Self::NeighbourTable => "neighbour table",
            Self::MorphTarget => "morph target",
            Self::AssetIndex => "asset index",
            Self::TextTable => "text table",
            Self::KeyedBlob => "keyed blob",
            Self::NavigationMetadata => "navigation metadata",
        }
    }
}

/// The kinds a 24-byte row's class byte names.
pub const CLASSES: [(u8, Gta6Kind); 10] = [
    (0x00, Gta6Kind::Archive),
    (0x0B, Gta6Kind::Resource),
    (0x40, Gta6Kind::MoveNetwork),
    (0x42, Gta6Kind::Gfx),
    (0x5D, Gta6Kind::Pso),
    (0x5E, Gta6Kind::Pso),
    (0x60, Gta6Kind::ObjectTrees),
    (0x68, Gta6Kind::SpanGrid),
    (0x69, Gta6Kind::HeightMap),
    (0xFF, Gta6Kind::File),
];

/// The bit of a 20-byte row's type code that says its two sections are stored as raw DEFLATE, over
/// the code of the row's kind.
// Measured on the PlayStation 5 build, whose rows without it hold their sections as they are: its
// 598,195 acceleration and script rows state it (`0x10F`, `0x110`, `0x111`, `0x159`), and no row
// of the Xbox Series build does, where every body is zlib chunks.
pub const TYPE_DEFLATED_BIT: u32 = 0x100;

/// The type code that names a row's kind: `code` without [`TYPE_DEFLATED_BIT`].
pub fn kind_code(code: u32) -> u32 {
    code & !TYPE_DEFLATED_BIT
}

/// The kinds a 20-byte row's type code names, one per code of the headerless version table.
pub const TYPES: [(u32, Gta6Kind); 36] = [
    (0x02, Gta6Kind::Drawable),
    (0x03, Gta6Kind::Fragment),
    (0x04, Gta6Kind::DrawableDictionary),
    (0x05, Gta6Kind::TextureDictionary),
    (0x06, Gta6Kind::Bound),
    (0x0B, Gta6Kind::HeaderlessMetadata),
    (0x0F, Gta6Kind::AccelerationStructure),
    (0x10, Gta6Kind::AccelerationDictionary),
    (0x11, Gta6Kind::AccelerationStructure),
    (0x12, Gta6Kind::Resource0x12),
    (0x43, Gta6Kind::ClipDictionary),
    (0x45, Gta6Kind::Resource0x45),
    (0x46, Gta6Kind::Animation),
    (0x48, Gta6Kind::Particles),
    (0x49, Gta6Kind::MapData),
    (0x4A, Gta6Kind::MapTypes),
    (0x4D, Gta6Kind::Resource0x4d),
    (0x4E, Gta6Kind::Animation),
    (0x4F, Gta6Kind::NavigationMesh),
    (0x56, Gta6Kind::FrameFilterDictionary),
    (0x57, Gta6Kind::HeaderlessMetadata),
    (0x58, Gta6Kind::Cloth),
    (0x59, Gta6Kind::ScriptProgram),
    (0x5F, Gta6Kind::KeyedBlobDescriptor),
    (0x63, Gta6Kind::Dictionary),
    (0x64, Gta6Kind::NavigationOctree),
    (0x65, Gta6Kind::NeighbourTable),
    (0x66, Gta6Kind::Animation),
    (0x67, Gta6Kind::MorphTarget),
    (0x6C, Gta6Kind::HeaderlessMetadata),
    (0x6D, Gta6Kind::Animation),
    (0x6E, Gta6Kind::AssetIndex),
    (0x6F, Gta6Kind::TextTable),
    (0x71, Gta6Kind::HeaderlessMetadata),
    (0x72, Gta6Kind::KeyedBlob),
    (0x73, Gta6Kind::NavigationMetadata),
];

/// The kind label of a row, [`Gta6Kind::label`] where a table names it, else its class byte or type code in hex.
pub fn kind_label(class: Option<u8>, type_code: Option<u32>) -> Cow<'static, str> {
    if let Some(kind) = Gta6Kind::of(class, type_code) {
        return kind.label().into();
    }
    match (class, type_code) {
        (Some(class), _) => format!("class {class:#04x}").into(),
        (None, Some(code)) => format!("type {code:#04x}").into(),
        (None, None) => "no row".into(),
    }
}

/// Each entry's kind label, in the archive's own order.
pub fn entry_kinds(archive: &Gta6Archive) -> Vec<Cow<'static, str>> {
    let extras = archive.entry_extras();
    (archive.entries.iter().enumerate())
        .map(|(at, entry)| {
            let code = extras
                .get(at)
                .and_then(|x| x.nested)
                .map(|n| n.resource_type);
            kind_label(entry.class, code)
        })
        .collect()
}

/// The executable's extension for each code 0 to 18, in platform-independent form: `#` stands for
/// the build's platform letter, and the table is indexed by a 24-byte row's class byte and a
/// 20-byte row's type code alike.
const GAME_EXTENSIONS_LOW: [&str; 19] = [
    "rpf", "#mf", "#dr", "#ft", "#dd", "#td", "#bn", "#bd", "#pd", "#bs", "#sd", "#mt", "#sc",
    "#cs", "#datb", "#bdr", "#bdd", "#bft", "#vert",
];

/// The same for codes 64 to 115; codes 19 to 63 have no entry. Code 92 has no platform letter in
/// any build, and the game keeps `#nmd` under two codes (106 and 112).
const GAME_EXTENSIONS_HIGH: [&str; 52] = [
    "mrf", "cut", "gfx", "#cd", "#ld", "#pmd", "#pm", "#ed", "#pt", "#map", "#typ", "#ch", "#ldb",
    "#jd", "#ad", "#nv", "#nvs", "#pl", "#nd", "#vr", "#wr", "#nh", "#fd", "#as", "#sm", "#script",
    "#ascript", "#sma", "iasf", "#fc", "#lfc", "#cg", "#asd", "rdb", "#fbs", "#cps", "#sp", "#tsl",
    "#mmd", "#fid", "#msk", "#hdat", "#nmd", "#smm", "#ascd", "#rd", "#smam", "#ldbmt", "#nmd",
    "#kit", "#cgc", "#cov",
];

/// What the game calls a row's file, from the executable's table, in platform-independent form;
/// `None` where the table has no code for it (a plain file's class byte, for one).
pub fn game_extension(class: Option<u8>, type_code: Option<u32>) -> Option<&'static str> {
    let code = match (class, type_code) {
        (Some(class), _) => u32::from(class),
        (None, Some(code)) => kind_code(code),
        (None, None) => return None,
    } as usize;
    match code {
        0..=18 => Some(GAME_EXTENSIONS_LOW[code]),
        64..=115 => Some(GAME_EXTENSIONS_HIGH[code - 64]),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_row_takes_the_extension_the_executable_gives_its_code() {
        assert_eq!(game_extension(Some(0x60), None), Some("#asd"));
        assert_eq!(game_extension(None, Some(0x59)), Some("#script"));
        assert_eq!(
            game_extension(None, Some(0x59 | TYPE_DEFLATED_BIT)),
            Some("#script")
        );
        assert_eq!(game_extension(Some(0x5D), None), Some("#fc"));
        assert_eq!(game_extension(None, Some(0x6F)), Some("#ldbmt"));
        assert_eq!(game_extension(Some(0x5C), None), Some("iasf"));
        assert_eq!(game_extension(Some(0x00), None), Some("rpf"));
        assert_eq!(game_extension(None, Some(0x12)), Some("#vert"));
        assert_eq!(game_extension(None, Some(0x73)), Some("#cov"));
    }

    #[test]
    fn a_code_the_table_leaves_out_has_no_extension() {
        for code in [0x13, 0x3F, 0x74, 0xFF] {
            assert_eq!(game_extension(Some(code), None), None, "{code:#x}");
        }
        assert_eq!(game_extension(None, None), None);
    }

    #[test]
    fn a_row_is_named_as_the_game_names_its_file() {
        use super::super::gta6_archive::Gta6Entry;
        let entry = |name: Option<&str>, class| Gta6Entry {
            index: 0,
            name64: 0xC634_289B_7589_EFBA,
            name32: None,
            name: name.map(str::to_owned),
            start: None,
            stored: None,
            real: None,
            class,
            cipher: None,
        };
        let named = |name, class, code, letter| entry(Some(name), class).file_name(code, letter);
        assert_eq!(
            entry(None, Some(0x60)).file_name(None, 'z'),
            "hash_c634289b7589efba.zasd"
        );
        assert_eq!(
            named("models/car", None, Some(0x102), 'p'),
            "models/car.pdr"
        );
        assert_eq!(
            named("gamemodes.story000", None, Some(0x59), 'z'),
            "gamemodes.story000.zscript"
        );
        assert_eq!(
            named("data/dlclist.xml", Some(0xFF), None, 'z'),
            "data/dlclist.xml"
        );
    }

    #[test]
    fn a_tree_name_that_ends_in_its_extension_is_not_given_it_twice() {
        use super::super::gta6_rpf::Rpf9Kind;
        let archive = Rpf9Kind {
            kind: Gta6Kind::Archive,
            extension: game_extension(Some(0x00), None),
            letter: 'z',
        };
        assert_eq!(archive.file_name("levels/x.rpf"), "levels/x.rpf");
        let trees = Rpf9Kind {
            kind: Gta6Kind::ObjectTrees,
            extension: game_extension(Some(0x60), None),
            letter: 'z',
        };
        assert_eq!(
            trees.file_name("hash_c634289b7589efba"),
            "hash_c634289b7589efba.zasd"
        );
    }

    #[test]
    fn every_named_kind_has_one() {
        let named = (CLASSES.iter().filter(|(_, kind)| *kind != Gta6Kind::File))
            .map(|(class, _)| (Some(*class), None))
            .chain(TYPES.iter().map(|(code, _)| (None, Some(*code))));
        for (class, code) in named {
            assert!(game_extension(class, code).is_some(), "{class:?} {code:?}");
        }
    }
}
