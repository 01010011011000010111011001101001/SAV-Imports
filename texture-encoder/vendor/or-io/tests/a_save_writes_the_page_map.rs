//! A resource a save writes, Legacy or Enhanced, carries the page map its root's `first_node` leads to, as
//! the files the game ships do: `{ null, virtual pages, physical pages, subtype 0 }` and room for
//! a slot per page. Authored as plain Rust values with invented content: needs no game file.

use or_io::container::resource::{ResourceEnvelope, Rsc7};
use or_io::decl::{File, Gen8, Gen9, Open};
use or_io::gta5::gen8::GrcTexture;
use or_io::gta5::gen9::{
    GrcTextureG9, PixelFormat, ShaderResourceViewG9, TextureDimension, TileMode,
};
use or_io::gta5::{GtaDrawable, GtaFragType, PgDictionary, PtxFxList};

/// The pages a flag word describes: the four tails, and the counts of the five sizes of a leaf.
fn pages_of(flags: u32) -> usize {
    [(4, 1), (5, 3), (7, 15), (11, 63), (17, 127)]
        .iter()
        .map(|(shift, mask)| ((flags >> shift) & mask) as usize)
        .sum::<usize>()
        + (24..28).filter(|bit| flags >> bit & 1 == 1).count()
}

/// What the page map of `file` holds: where it starts in the virtual half, its two counts and its subtype.
struct PageMap {
    at: usize,
    virtual_pages: u8,
    physical_pages: u8,
    subtype: u8,
}

/// `file`'s page map, or `None` where its root's `first_node` is null.
fn page_map(file: &[u8]) -> Option<PageMap> {
    let opened = Rsc7::open(file).unwrap();
    let first_node = u64::from_le_bytes(opened.data[8..16].try_into().unwrap());
    if first_node == 0 {
        return None;
    }
    let virtual_size = opened.virtual_size as usize;
    let at = first_node
        .checked_sub(0x5000_0000)
        .map(|at| at as usize)
        .filter(|at| at + 16 <= virtual_size)
        .unwrap_or_else(|| panic!("first_node {first_node:#x} leads outside the virtual half"));
    let flags = |from: usize| u32::from_le_bytes(file[from..from + 4].try_into().unwrap());
    let (virtual_pages, physical_pages) = (pages_of(flags(8)), pages_of(flags(12)));
    let map = PageMap {
        at,
        virtual_pages: opened.data[at + 8],
        physical_pages: opened.data[at + 9],
        subtype: opened.data[at + 11],
    };
    assert_eq!(
        (map.virtual_pages as usize, map.physical_pages as usize),
        (virtual_pages, physical_pages),
        "the counts are the pages the header's flags describe"
    );
    assert!(
        opened.data[at..at + 8].iter().all(|b| *b == 0),
        "the node's link is null"
    );
    let room = 0x10 + 3 * 8 * (virtual_pages + physical_pages);
    assert!(
        at + room <= virtual_size,
        "room for a slot per page: {room:#x} bytes from {at:#x} in {virtual_size:#x}"
    );
    assert!(
        opened.data[at + 16..at + room].iter().all(|b| *b == 0),
        "the slots are zero for the game to fill"
    );
    Some(map)
}

fn textures() -> PgDictionary<GrcTexture> {
    let mut t = GrcTexture {
        name: "stone".into(),
        width: 8,
        height: 8,
        depth: 1,
        mip_stride: 16,
        format: u32::from_le_bytes(*b"DXT1"),
        mip_count: 1,
        backing_store: (0..0x80).map(|i| i as u8).collect(),
        ..Default::default()
    };
    t.set_template_type(1 << 28);
    PgDictionary {
        codes: vec![or_io::hash::string_hash_str("stone")],
        entries: vec![Some(Box::new(t))],
        ..Default::default()
    }
}

#[test]
fn a_saved_legacy_ytd_carries_a_page_map() {
    let file = textures().to_bytes().unwrap();
    let map = page_map(&file).expect("a saved Legacy .ytd has a page map");
    assert_eq!(map.subtype, 0, "a page map, not a metadata node");
    assert!(map.virtual_pages > 0 && map.physical_pages > 0);
}

#[test]
fn a_ytd_with_a_page_map_reopens_and_saves_to_a_fixed_point() {
    let first = textures().to_bytes().unwrap();
    let again = PgDictionary::<GrcTexture>::from_bytes(&first).unwrap();
    assert_eq!(again, textures());
    let second = again.to_bytes().unwrap();
    let (a, b) = (Rsc7::open(&first).unwrap(), Rsc7::open(&second).unwrap());
    assert_eq!(a.data, b.data, "a save of a saved file changes nothing");
}

#[test]
fn a_saved_legacy_ydd_carries_a_page_map() {
    let dict = PgDictionary::<GtaDrawable<Gen8>> {
        codes: vec![or_io::hash::string_hash_str("police")],
        entries: vec![Some(Box::new(GtaDrawable::default()))],
        ..Default::default()
    };
    let file = dict.to_bytes().unwrap();
    assert!(
        page_map(&file).is_some(),
        "a saved Legacy .ydd has a page map"
    );
}

#[test]
fn a_page_map_is_written_after_every_byte_the_save_allocated() {
    let file = textures().to_bytes().unwrap();
    let opened = Rsc7::open(&file).unwrap();
    let map = page_map(&file).unwrap();
    // Everything the records and their runs hold ends before the map: the bytes from the map's end to the
    // end of the virtual half are zero.
    let room = 0x10 + 3 * 8 * (map.virtual_pages as usize + map.physical_pages as usize);
    assert!(
        opened.data[map.at + room..opened.virtual_size as usize]
            .iter()
            .all(|b| *b == 0),
        "nothing follows the page map"
    );
}

#[test]
fn a_saved_legacy_ydr_yft_and_ypt_carry_a_page_map() {
    let ydr = GtaDrawable::<Gen8>::default().to_bytes().unwrap();
    assert!(
        page_map(&ydr).is_some(),
        "a saved Legacy .ydr has a page map"
    );
    let yft = GtaFragType::<Gen8>::default().to_bytes().unwrap();
    assert!(
        page_map(&yft).is_some(),
        "a saved Legacy .yft has a page map"
    );
    let ypt = PtxFxList::<Gen8>::default().to_bytes().unwrap();
    assert!(
        page_map(&ypt).is_some(),
        "a saved Legacy .ypt has a page map"
    );
}

/// A texture dictionary of `count` textures whose names are `pad` characters longer than their numbers.
fn dictionary_of(count: usize, pad: usize) -> PgDictionary<GrcTexture> {
    let mut dict = PgDictionary::<GrcTexture>::default();
    for i in 0..count {
        let name = format!("t{i:03}{}", "x".repeat(pad));
        let mut texture = textures().entries.remove(0).map(|t| *t).unwrap();
        texture.name = name;
        dict.insert(texture);
    }
    dict
}

/// However little padding the pages leave after what a save allocated, the file still carries a page map, with its room: a save
/// that finds none builds the file again with the room reserved.
#[test]
fn a_page_map_is_written_whatever_padding_the_pages_leave() {
    let mut sizes = std::collections::BTreeSet::new();
    for count in 30..=75 {
        for pad in 0..16 {
            let file = dictionary_of(count, pad).to_bytes().unwrap();
            assert!(
                page_map(&file).is_some(),
                "{count} textures with {pad} extra characters in their names: no page map"
            );
            sizes.insert(Rsc7::open(&file).unwrap().virtual_size);
        }
    }
    assert!(
        sizes.len() > 1,
        "the sweep crosses a page boundary: {sizes:?}"
    );
}

fn enhanced_textures() -> PgDictionary<GrcTextureG9> {
    let mut t = GrcTextureG9 {
        name: "stone".into(),
        width: 8,
        height: 8,
        depth: 1,
        dimension: Open::new(TextureDimension::Texture2D),
        format: Open::new(PixelFormat::Bc1Unorm),
        tile_mode: Open::new(TileMode::Auto),
        mip_levels: 1,
        pixels: (0..0x80).map(|i| i as u8).collect(),
        view: ShaderResourceViewG9 {
            view_dimension: 0x41,
            ..Default::default()
        },
        ..Default::default()
    };
    t.set_block_stride(8);
    PgDictionary {
        codes: vec![or_io::hash::string_hash_str("stone")],
        entries: vec![Some(Box::new(t))],
        ..Default::default()
    }
}

#[test]
fn a_saved_enhanced_resource_carries_a_page_map_too() {
    let ytd = enhanced_textures().to_bytes().unwrap();
    assert!(
        page_map(&ytd).is_some(),
        "a saved Enhanced .ytd has a page map"
    );
    let ydd = PgDictionary::<GtaDrawable<Gen9>> {
        codes: vec![or_io::hash::string_hash_str("police")],
        entries: vec![Some(Box::new(GtaDrawable::default()))],
        ..Default::default()
    }
    .to_bytes()
    .unwrap();
    assert!(
        page_map(&ydd).is_some(),
        "a saved Enhanced .ydd has a page map"
    );
    let ydr = GtaDrawable::<Gen9>::default().to_bytes().unwrap();
    assert!(
        page_map(&ydr).is_some(),
        "a saved Enhanced .ydr has a page map"
    );
    let yft = GtaFragType::<Gen9>::default().to_bytes().unwrap();
    assert!(
        page_map(&yft).is_some(),
        "a saved Enhanced .yft has a page map"
    );
    let ypt = PtxFxList::<Gen9>::default().to_bytes().unwrap();
    assert!(
        page_map(&ypt).is_some(),
        "a saved Enhanced .ypt has a page map"
    );
}

#[test]
fn an_enhanced_ytd_with_a_page_map_reopens_and_saves_to_a_fixed_point() {
    let first = enhanced_textures().to_bytes().unwrap();
    let again = PgDictionary::<GrcTextureG9>::from_bytes(&first).unwrap();
    assert_eq!(again, enhanced_textures());
    let second = again.to_bytes().unwrap();
    assert_eq!(
        Rsc7::open(&first).unwrap().data,
        Rsc7::open(&second).unwrap().data
    );
}
