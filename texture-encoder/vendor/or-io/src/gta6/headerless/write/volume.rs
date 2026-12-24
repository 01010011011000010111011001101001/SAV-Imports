//! A dictionary's volume texture written from its slices into the z-slabs of tiles it reads from,
//! each level's planes into every slab, every slab holding part of each level; nothing moves.

use super::super::super::tiling::{place_planes, volume_chain, Tile};
use super::super::bytes::sections;
use super::super::dictionary::entry_of;
use super::super::texture::{is_texture, texture_at};
use super::super::{HeaderlessError, Result};
use crate::codec::texture::{DxgiFormat, GrcTextureFormat};
use crate::gta6::hash::name_hash32;

fn refuse(why: &'static str) -> HeaderlessError {
    HeaderlessError::NotInPlace(why)
}

/// The dictionary volume `name` written from `pixels`, its slices one after another as the reader
/// gives them, slice s holding plane `s >> m` of level m; nothing is written where `pixels` are
/// the ones the texture holds.
// Level m's plane p is taken from slice `p << m`, the first slice that shows it.
pub fn write_volume_texture(
    virtual_section: &[u8],
    physical: &mut [u8],
    name: &str,
    pixels: &[u8],
) -> Result<()> {
    let plan = sections(virtual_section, Some(physical), |v, p| {
        let at = entry_of(v, name_hash32(name.as_bytes()))?
            .ok_or(refuse("no entry of the dictionary has the texture's name"))?;
        if !is_texture(v, at) {
            return Err(refuse("the entry of the texture's name is no texture"));
        }
        let t = texture_at(v, p, at)?;
        let read = t.texture?;
        if read.pixels == pixels {
            return Ok(None);
        }
        if t.dimension != 3 {
            return Err(refuse("the texture is no volume"));
        }
        if read.format.dxgi() == DxgiFormat::Bc6hSf16 {
            return Err(refuse(
                "a signed BC6H texture reads as floats, not as the blocks it holds",
            ));
        }
        if pixels.len() != read.pixels.len() {
            return Err(refuse(
                "the pixels are not the size of the texture's planes",
            ));
        }
        let sides = [read.width, read.height, u32::from(t.depth.max(1))];
        Ok(Some((
            t.pixels_at as usize,
            t.pixels_len,
            read.format,
            sides,
            t.mip_levels,
        )))
    })?;
    let Some((at, len, format, sides, mips)) = plan else {
        return Ok(());
    };
    let not_slabs = || refuse("the texture's memory is no z-slabs of its levels");
    let not_planes = || refuse("the pixels are not the size of the texture's planes");
    let tile = Tile::volume(format).ok_or_else(not_slabs)?;
    let chain = volume_chain(sides, format, &tile, mips.into(), len);
    let (levels, slab) = chain.ok_or_else(not_slabs)?;
    let memory = (usize::try_from(len).ok())
        .and_then(|len| at.checked_add(len))
        .and_then(|end| physical.get_mut(at..end))
        .ok_or(refuse("the texture's memory passes the physical section"))?;
    let (element, depth) = (format.element_bytes(), sides[2] as usize);
    // One slice's bytes: a plane of each level.
    let each: usize = levels.iter().map(|l| l.width * l.height * element).sum();
    if pixels.len() != each * depth {
        return Err(not_planes());
    }
    let mut offset = 0;
    for (m, level) in levels.iter().enumerate() {
        let plane = level.width * level.height * element;
        let planes = (depth >> m).max(1);
        let mut elements = Vec::with_capacity(plane * planes);
        for p in 0..planes {
            let from = (p << m).min(depth - 1) * each + offset;
            elements.extend_from_slice(pixels.get(from..from + plane).ok_or_else(not_planes)?);
        }
        let size = [level.width, level.height];
        if !place_planes(memory, level.at, size, 0..planes, &elements, &tile, slab) {
            return Err(not_planes());
        }
        offset += plane;
    }
    Ok(())
}

/// Each level of slice `slice` of a volume's `pixels`, `slices` slices of `each` bytes, copied
/// into every other slice that shows the same plane of it, since [`write_volume_texture`] writes
/// one plane for them all.
// Slice s shows plane `(s >> m).min(planes - 1)` of level m, which holds `slices >> m` planes.
pub fn share_volume_planes(
    pixels: &mut [u8],
    format: GrcTextureFormat,
    (width, height): (u32, u32),
    levels: u32,
    slice: usize,
    slices: usize,
    each: usize,
) {
    let mut offset = 0;
    for m in 0..levels {
        let side = |pixels: u32| pixels.checked_shr(m).unwrap_or(0).max(1);
        let len = format.mip_size(side(width), side(height)) as usize;
        if offset + len > each {
            break;
        }
        let planes = slices.checked_shr(m).unwrap_or(0).max(1);
        let plane = |s: usize| s.checked_shr(m).unwrap_or(0).min(planes - 1);
        let from = slice * each + offset;
        for s in (0..slices).filter(|&s| s != slice && plane(s) == plane(slice)) {
            pixels.copy_within(from..from + len, s * each + offset);
        }
        offset += len;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_slice_shares_each_level_with_the_slices_that_show_its_plane() {
        let format = GrcTextureFormat::A8R8G8B8;
        let (top, low) = (
            format.mip_size(2, 2) as usize,
            format.mip_size(1, 1) as usize,
        );
        let each = top + low;
        let slice = |s: usize| [vec![s as u8; top], vec![0x10 + s as u8; low]].concat();
        let mut pixels: Vec<u8> = (0..4).flat_map(slice).collect();
        share_volume_planes(&mut pixels, format, (2, 2), 2, 2, 4, each);
        let mut want: Vec<u8> = (0..4).flat_map(slice).collect();
        // Level 1 holds two planes: slices 2 and 3 show its second.
        want[3 * each + top..4 * each].fill(0x12);
        assert_eq!(pixels, want);

        // Slices 0 and 1 show its first.
        let mut pixels: Vec<u8> = (0..4).flat_map(slice).collect();
        share_volume_planes(&mut pixels, format, (2, 2), 2, 1, 4, each);
        let mut want: Vec<u8> = (0..4).flat_map(slice).collect();
        want[top..each].fill(0x11);
        assert_eq!(pixels, want);

        // Of three slices level 1 holds one plane, which the third shows too.
        let mut pixels: Vec<u8> = (0..3).flat_map(slice).collect();
        share_volume_planes(&mut pixels, format, (2, 2), 2, 2, 3, each);
        let mut want: Vec<u8> = (0..3).flat_map(slice).collect();
        want[top..each].fill(0x12);
        want[each + top..2 * each].fill(0x12);
        assert_eq!(pixels, want);
    }
}
