// RSC7 header parsing and writing for RAGE resource files.

use flate2::Compression;
use tracing::debug;

use super::builder::{
    dat_encode_flags, dat_encode_physical_flags, dat_encode_resource_flags, DatResourceSizes,
    RSC_PHYSICAL_LEAF_SIZE, RSC_VIRTUAL_LEAF_SIZE,
};
use super::compression::{dat_compress, dat_decompress_expecting};
#[cfg(test)]
use super::versions::YPT_FILE_VERSION;
use super::versions_registry::{validate_version, ResourceType, TitleId, GTA5};
use crate::container::paging::chunk_map::DatResourceSizeInfo;
use crate::container::paging::FIXED_VIRTUAL_BASE;
use crate::decl::*;
use crate::error::{Error, Result};
#[cfg(test)]
use crate::Generation;

/// `RSC7`, little-endian. Private to `resource/`: a caller sniffs a file with
/// [`Rsc7::detect`](super::envelope::Rsc7::detect).
pub(super) const DAT_RESOURCE_MAGIC: u32 = 0x37435352;

pub(super) const DAT_RESOURCE_HEADER_SIZE: usize = 16;

/// A flag word per heap giving its page sizes and counts, virtual then physical.
///
/// ⚠ Each flag word's top four bits are the version again, split across the
/// two words, so a header whose words disagree with `version` is not the same
/// file under another name.
#[record(size = 0x08)]
pub struct DatResourceInfo {
    pub r#virtual: u32,
    pub physical: u32,
}

/// The sixteen bytes every RSC7 file starts with: magic, version and each heap's page shape.
#[record(size = 0x10)]
pub struct DatResourceFileHeader {
    pub magic: u32,
    pub version: u32,
    pub info: DatResourceInfo,
}

impl DatResourceFileHeader {
    pub fn new(version: u32, virtual_flags: u32, physical_flags: u32) -> Self {
        Self {
            magic: DAT_RESOURCE_MAGIC,
            version,
            info: DatResourceInfo {
                r#virtual: virtual_flags,
                physical: physical_flags,
                ..Default::default()
            },
            ..Default::default()
        }
    }

    pub fn write_to(&self, output: &mut Vec<u8>) {
        let mut raw = <Raw<Self> as Plain>::zeroed();
        raw.magic = self.magic;
        raw.version = self.version;
        raw.info.r#virtual = self.info.r#virtual;
        raw.info.physical = self.info.physical;
        output.extend_from_slice(Plain::as_bytes(&raw));
    }

    /// The header a file starts with, refused unless it carries the magic.
    pub fn parse(data: &[u8]) -> Result<Self> {
        let Some(raw) = Raw::<Self>::read_from(data) else {
            return Err(Error::DataTooSmall {
                expected: DAT_RESOURCE_HEADER_SIZE,
                actual: data.len(),
            });
        };
        if raw.magic != DAT_RESOURCE_MAGIC {
            return Err(Error::InvalidMagic { found: raw.magic });
        }
        Ok(Self::new(
            raw.version,
            raw.info.r#virtual,
            raw.info.physical,
        ))
    }

    // Assumes GTA V: an RSC7 header never says which game wrote it.
    pub fn validate(&self, resource_type: ResourceType) -> Result<()> {
        self.validate_for(GTA5, resource_type)
    }

    pub fn validate_for(&self, title: TitleId, resource_type: ResourceType) -> Result<()> {
        validate_version(title, resource_type, self.version).map_err(|_| Error::Version {
            ext: resource_type.extension(),
            version: self.version,
        })
    }

    pub fn virtual_page_size(&self) -> u32 {
        let sizes = DatResourceSizes::from_flags(self.info.r#virtual);
        sizes.size(RSC_VIRTUAL_LEAF_SIZE)
    }

    pub fn physical_page_size(&self) -> u32 {
        let sizes = DatResourceSizes::from_flags(self.info.physical);
        sizes.size(RSC_PHYSICAL_LEAF_SIZE)
    }

    pub fn total_size(&self) -> u32 {
        self.virtual_page_size()
            .saturating_add(self.physical_page_size())
    }
}

/// The combined version byte, from the nibble each flag word carries in bits
/// 28-31: virtual in the high four bits, physical in the low four.
#[inline]
pub(super) fn extract_version(system_flags: u32, graphics_flags: u32) -> u8 {
    let virtual_version = ((system_flags >> 28) & 0xF) as u8;
    let physical_version = ((graphics_flags >> 28) & 0xF) as u8;
    (virtual_version << 4) | physical_version
}

#[inline]
pub(super) const fn extract_version_nibble(flags: u32) -> u8 {
    ((flags >> 28) & 0xF) as u8
}

/// Split an RSC7 version number into the high (virtual) and low (physical) flag nibbles.
#[inline]
pub const fn version_nibbles(version: u32) -> (u8, u8) {
    (((version >> 4) & 0xF) as u8, (version & 0xF) as u8)
}

/// Options describing how to author an RSC7 header and payload with explicit size info.
pub(super) struct ResourceWriteOptions<'a> {
    pub file_version: u32,
    pub virtual_size_info: &'a DatResourceSizeInfo,
    pub physical_size_info: Option<&'a DatResourceSizeInfo>,
    pub compression: Compression,
    /// The bytes of the virtual half a save allocated, where it gets a page map after them (see [`place_page_map`]).
    pub page_map: Option<usize>,
}

/// What a resource's `first_node` leads to: `{ null, virtual pages, physical pages, subtype 0 }`, then a slot per page.
const PAGE_MAP_HEAD: usize = 0x10;
/// ⚠ The game keeps three pointers a page (FiveM's `rage::PageMap::pageInfo`), so that is the room a map is given.
const PAGE_MAP_PER_PAGE: usize = 3 * 8;

/// The bytes a page map of a resource of `pages` pages takes.
pub(super) fn page_map_room(pages: usize) -> usize {
    (PAGE_MAP_HEAD + PAGE_MAP_PER_PAGE * pages).next_multiple_of(16)
}

/// Writes the page map the root's `first_node` leads to, just after the `allocated` bytes a save used of `virtual_data`
/// (the whole virtual half, padded to its pages), and returns whether it did.
///
/// ⚠ The game loads a resource with the page map the file carries at its head, counts the pages again and fills the slots at
/// load; shipped files carry one, and the log of a game that streams one without says
/// `tried to get a blockmap from a streaming entry without blockmap` each time the defragmenter reaches it. The map goes in the padding
/// the pages leave after what the save allocated, never over a byte of it: a file whose padding is too short for it, or one that
/// states a `first_node` already, is left as it is.
fn place_page_map(
    virtual_data: &mut [u8],
    allocated: usize,
    virtual_flags: u32,
    physical_flags: u32,
) -> bool {
    if virtual_data.len() < 16 || virtual_data[8..16].iter().any(|b| *b != 0) {
        return false;
    }
    let virtual_pages = DatResourceSizes::from_flags(virtual_flags).page_count();
    let physical_pages = DatResourceSizes::from_flags(physical_flags).page_count();
    let (Ok(v), Ok(p)) = (u8::try_from(virtual_pages), u8::try_from(physical_pages)) else {
        return false;
    };
    let room = page_map_room(virtual_pages + physical_pages);
    let at = allocated.next_multiple_of(16);
    if at + room > virtual_data.len() {
        return false;
    }
    virtual_data[at + 8] = v;
    virtual_data[at + 9] = p;
    let address = FIXED_VIRTUAL_BASE + at as u64;
    virtual_data[8..16].copy_from_slice(&address.to_le_bytes());
    true
}

fn checked_u32_len(len: usize) -> Result<u32> {
    u32::try_from(len).map_err(|_| Error::DataTooLarge {
        size: len,
        max: u32::MAX as usize,
    })
}

pub(super) struct DatResourceWriter;

impl DatResourceWriter {
    pub fn write(
        file_version: u32,
        virtual_data: Vec<u8>,
        physical_data: Vec<u8>,
        compression: Compression,
        page_map: Option<usize>,
    ) -> Result<Vec<u8>> {
        let mut virtual_data = virtual_data;
        let mut physical_data = physical_data;

        let virtual_flags = dat_encode_resource_flags(checked_u32_len(virtual_data.len())?)?;
        let physical_flags = dat_encode_physical_flags(checked_u32_len(physical_data.len())?)?;

        let virtual_sizes = DatResourceSizes::from_flags(virtual_flags);
        let physical_sizes = DatResourceSizes::from_flags(physical_flags);
        let virtual_page_size = virtual_sizes.size(RSC_VIRTUAL_LEAF_SIZE) as usize;
        let physical_page_size = physical_sizes.size(RSC_PHYSICAL_LEAF_SIZE) as usize;

        if virtual_data.len() < virtual_page_size {
            virtual_data.resize(virtual_page_size, 0);
        }

        if physical_data.len() < physical_page_size {
            physical_data.resize(physical_page_size, 0);
        }

        if let Some(allocated) = page_map {
            place_page_map(&mut virtual_data, allocated, virtual_flags, physical_flags);
        }

        let mut raw_data = virtual_data;
        raw_data.extend(physical_data);

        debug!(
            virtual_size = virtual_page_size,
            physical_size = physical_page_size,
            total_uncompressed = raw_data.len(),
            "Compressing resource data"
        );

        let compressed = dat_compress(&raw_data, compression)?;

        debug!(
            compressed_size = compressed.len(),
            ratio = format!(
                "{:.1}%",
                (compressed.len() as f64 / raw_data.len() as f64) * 100.0
            ),
            "Compression complete"
        );

        let header = DatResourceFileHeader::new(file_version, virtual_flags, physical_flags);

        let mut output = Vec::with_capacity(DAT_RESOURCE_HEADER_SIZE + compressed.len());
        header.write_to(&mut output);
        output.extend(compressed);

        Ok(output)
    }

    pub fn write_with_size_info_for(
        options: ResourceWriteOptions<'_>,
        virtual_data: Vec<u8>,
        physical_data: Vec<u8>,
    ) -> Result<Vec<u8>> {
        let ResourceWriteOptions {
            file_version,
            virtual_size_info,
            physical_size_info,
            compression,
            page_map,
        } = options;
        let mut virtual_data = virtual_data;
        let mut physical_data = physical_data;

        let (virtual_version, physical_version) = version_nibbles(file_version);

        let virtual_sizes_from_info =
            DatResourceSizes::from_size_info(virtual_size_info, virtual_version);
        let virtual_page_from_info = virtual_sizes_from_info.size(RSC_VIRTUAL_LEAF_SIZE) as usize;

        let (virtual_sizes, virtual_flags) = if virtual_page_from_info >= virtual_data.len() {
            let flags = virtual_sizes_from_info.to_flags()?;
            (virtual_sizes_from_info, flags)
        } else {
            tracing::warn!(
                bucket_page_size = virtual_page_from_info,
                actual_data_len = virtual_data.len(),
                "Bucket-based virtual page size too small, falling back to heuristic encoding"
            );
            let flags = dat_encode_flags(
                checked_u32_len(virtual_data.len())?,
                RSC_VIRTUAL_LEAF_SIZE,
                virtual_version,
            )?;
            (DatResourceSizes::from_flags(flags), flags)
        };

        let (physical_sizes, physical_flags) = if let Some(phys_info) = physical_size_info {
            let sizes = DatResourceSizes::from_size_info(phys_info, physical_version);
            let page_size = sizes.size(RSC_PHYSICAL_LEAF_SIZE) as usize;
            if page_size >= physical_data.len() {
                let flags = sizes.to_flags()?;
                (sizes, flags)
            } else {
                tracing::warn!(
                    bucket_page_size = page_size,
                    actual_data_len = physical_data.len(),
                    "Bucket-based physical page size too small, falling back to heuristic encoding"
                );
                let flags = dat_encode_flags(
                    checked_u32_len(physical_data.len())?,
                    RSC_PHYSICAL_LEAF_SIZE,
                    physical_version,
                )?;
                (DatResourceSizes::from_flags(flags), flags)
            }
        } else if physical_data.is_empty() {
            (DatResourceSizes::default(), 0u32)
        } else {
            let flags = dat_encode_flags(
                checked_u32_len(physical_data.len())?,
                RSC_PHYSICAL_LEAF_SIZE,
                physical_version,
            )?;
            (DatResourceSizes::from_flags(flags), flags)
        };

        let virtual_page_size = virtual_sizes.size(RSC_VIRTUAL_LEAF_SIZE) as usize;
        let physical_page_size = physical_sizes.size(RSC_PHYSICAL_LEAF_SIZE) as usize;

        if virtual_data.len() < virtual_page_size {
            virtual_data.resize(virtual_page_size, 0);
        }
        if physical_data.len() < physical_page_size {
            physical_data.resize(physical_page_size, 0);
        }

        if let Some(allocated) = page_map {
            place_page_map(&mut virtual_data, allocated, virtual_flags, physical_flags);
        }

        let mut raw_data = virtual_data;
        raw_data.extend(physical_data);

        debug!(
            virtual_size = virtual_page_size,
            physical_size = physical_page_size,
            virtual_flags = format!("{:#010X}", virtual_flags),
            physical_flags = format!("{:#010X}", physical_flags),
            total_uncompressed = raw_data.len(),
            "Compressing resource data (bucket-based)"
        );

        let compressed = dat_compress(&raw_data, compression)?;

        debug!(
            compressed_size = compressed.len(),
            ratio = format!(
                "{:.1}%",
                (compressed.len() as f64 / raw_data.len() as f64) * 100.0
            ),
            "Compression complete"
        );

        let header = DatResourceFileHeader::new(file_version, virtual_flags, physical_flags);

        let mut output = Vec::with_capacity(DAT_RESOURCE_HEADER_SIZE + compressed.len());
        header.write_to(&mut output);
        output.extend(compressed);

        Ok(output)
    }
}

pub(super) struct DatResourceContents {
    pub header: DatResourceFileHeader,
    pub data: Vec<u8>,
}

pub(super) struct DatResourceReader;

impl DatResourceReader {
    pub fn read(data: &[u8]) -> Result<DatResourceContents> {
        let header = DatResourceFileHeader::parse(data)?;

        debug!(
            version = header.version,
            virtual_flags = format!("{:#X}", header.info.r#virtual),
            physical_flags = format!("{:#X}", header.info.physical),
            "Parsed RSC7 header"
        );

        let compressed = &data[DAT_RESOURCE_HEADER_SIZE..];
        let decompressed = dat_decompress_expecting(compressed, header.total_size() as usize)?;

        debug!(
            compressed = compressed.len(),
            decompressed = decompressed.len(),
            "Decompression complete"
        );

        Ok(DatResourceContents {
            header,
            data: decompressed,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A virtual half of `len` bytes whose first sixteen hold a vtable and a null `first_node`, and a word of data at `data_at`.
    fn virtual_half(len: usize, data_at: usize) -> Vec<u8> {
        let mut bytes = vec![0u8; len];
        bytes[0..8].copy_from_slice(&0x1_4000_0000u64.to_le_bytes());
        bytes[data_at..data_at + 8].copy_from_slice(&0x1234_5678u64.to_le_bytes());
        bytes
    }

    /// One 8 KiB page and one physical page: flags a leaf shift of 0 and a single base page.
    const ONE_PAGE: u32 = 1 << 17;

    #[test]
    fn a_page_map_goes_after_the_allocated_bytes_with_the_counts_of_the_flags_and_changes_nothing_else(
    ) {
        let before = virtual_half(8192, 0x40);
        let mut bytes = before.clone();
        assert!(place_page_map(&mut bytes, 0x48, ONE_PAGE, ONE_PAGE));

        let at = 0x50;
        assert_eq!(
            u64::from_le_bytes(bytes[8..16].try_into().unwrap()),
            FIXED_VIRTUAL_BASE + at as u64,
            "the root's first_node leads to the map"
        );
        assert_eq!((bytes[at + 8], bytes[at + 9], bytes[at + 11]), (1, 1, 0));
        let mut expected = before;
        expected[8..16].copy_from_slice(&bytes[8..16]);
        expected[at + 8] = 1;
        expected[at + 9] = 1;
        assert_eq!(bytes, expected, "nothing else changed");
    }

    #[test]
    fn a_page_map_never_lands_on_a_zero_the_save_allocated() {
        // The last allocated word is zero, as a runtime field is: the map still starts after it.
        let mut bytes = virtual_half(8192, 0x40);
        assert!(place_page_map(&mut bytes, 0x80, ONE_PAGE, ONE_PAGE));
        assert_eq!(
            u64::from_le_bytes(bytes[8..16].try_into().unwrap()),
            FIXED_VIRTUAL_BASE + 0x80
        );
    }

    #[test]
    fn a_file_that_states_a_first_node_is_left_as_it_is() {
        let mut bytes = virtual_half(8192, 0x40);
        bytes[8..12].copy_from_slice(&0x5000_0010u32.to_le_bytes());
        let before = bytes.clone();
        assert!(!place_page_map(&mut bytes, 0x48, ONE_PAGE, ONE_PAGE));
        assert_eq!(bytes, before);
    }

    #[test]
    fn a_file_whose_padding_has_no_room_is_left_as_it_is() {
        let mut bytes = virtual_half(8192, 0x40);
        let before = bytes.clone();
        assert!(!place_page_map(&mut bytes, 8192 - 0x20, ONE_PAGE, ONE_PAGE));
        assert_eq!(bytes, before);
    }

    fn make_rsc7_header(version: u32) -> [u8; 16] {
        let mut data = [0u8; 16];
        data[0..4].copy_from_slice(&DAT_RESOURCE_MAGIC.to_le_bytes());
        data[4..8].copy_from_slice(&version.to_le_bytes());
        data[8..12].copy_from_slice(&1u32.to_le_bytes());
        data[12..16].copy_from_slice(&0u32.to_le_bytes());
        data
    }

    #[test]
    fn test_parse_invalid_magic() {
        let mut data = make_rsc7_header(YPT_FILE_VERSION);
        data[0..4].copy_from_slice(&0u32.to_le_bytes());

        let result = DatResourceFileHeader::parse(&data);
        assert!(matches!(result, Err(Error::InvalidMagic { .. })));
    }

    #[test]
    fn write_version_follows_the_requested_generation() {
        for (ft, gen8, gen9) in [
            (ResourceType::Ytd, 13u32, 5u32),
            (ResourceType::Ydr, 165, 159),
            (ResourceType::Ydd, 165, 159),
            (ResourceType::Yft, 162, 171),
            (ResourceType::Ypt, 68, 71),
        ] {
            assert_eq!(ft.version_for(Generation::Gen8), Some(gen8));
            assert_eq!(ft.version_for(Generation::Gen9), Some(gen9));
            assert_eq!(ft.effective_version_for(Generation::Gen9), gen9);
            assert!(ft.has_gen9_variant());
        }
    }

    const SURVEYED_NIBBLES: &[(ResourceType, u8, u8)] = &[
        (ResourceType::Ytd, 0x0, 0xD),
        (ResourceType::Ybn, 0x2, 0xB),
        (ResourceType::Ypt, 0x4, 0x4),
        (ResourceType::Yft, 0xA, 0x2),
        (ResourceType::Ydr, 0xA, 0x5),
        (ResourceType::Ydd, 0xA, 0x5),
        (ResourceType::Yld, 0x0, 0x8),
    ];

    #[test]
    fn version_nibbles_match_retail_files() {
        for &(file_type, virt, phys) in SURVEYED_NIBBLES {
            assert_eq!(
                file_type.version_nibbles(),
                (virt, phys),
                "{file_type:?} nibbles"
            );
        }
    }

    #[test]
    fn written_headers_carry_the_surveyed_nibbles() {
        let size_info = DatResourceSizeInfo::default();
        for &(file_type, virt, phys) in SURVEYED_NIBBLES {
            let bytes = DatResourceWriter::write_with_size_info_for(
                super::ResourceWriteOptions {
                    file_version: file_type.effective_version_for(Generation::Gen8),
                    virtual_size_info: &size_info,
                    physical_size_info: None,
                    compression: Compression::fast(),
                    page_map: None,
                },
                vec![0u8; 16],
                vec![0u8; 16],
            )
            .expect("write header");
            let header = DatResourceFileHeader::parse(&bytes).expect("parse header");
            assert_eq!(
                super::extract_version_nibble(header.info.r#virtual),
                virt,
                "{file_type:?} virtual nibble"
            );
            assert_eq!(
                super::extract_version_nibble(header.info.physical),
                phys,
                "{file_type:?} physical nibble"
            );
            assert_eq!(
                u32::from(super::extract_version(
                    header.info.r#virtual,
                    header.info.physical
                )),
                file_type.effective_version_for(Generation::Gen8),
                "{file_type:?} version round-trip"
            );
        }
    }
}
