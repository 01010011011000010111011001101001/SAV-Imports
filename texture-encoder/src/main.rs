use image::imageops::{resize, FilterType};
use or_io::container::rpf::{read_rpf9_body, write_rpf9_resource, Rpf9Sections};
use or_io::gta6::headerless::{
    read_dictionary, read_dictionary_model, write_dictionary, DictionaryModel, Entry, ModelTexture,
};
use std::{env, error::Error, fs, path::Path};
use texpresso::{Format, Params};


fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args().skip(1).collect();
    let (files, linear, two_channels) = match args.split_last() {
        Some((flag, rest)) if flag == "--linear" => (rest, true, false),
        Some((flag, rest)) if flag == "--linear-rg" => (rest, true, true),
        _ => (args.as_slice(), false, false),
    };
    let [input, name, directory] = files else {
        return Err("usage: vehicle-texture-dictionary IMAGE NAME NEW_DIRECTORY".into());
    };
    if name.is_empty()
        || !name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
    {
        return Err("expected a lowercase ASCII texture identifier".into());
    }
    let image = image::open(input)?;
    let (width, height) = (
        u16::try_from(image.width())?,
        u16::try_from(image.height())?,
    );
    let mut pixels = image.to_rgba8();
    let alpha = pixels.pixels().any(|p| p[3] != 255);
    if two_channels && pixels.pixels().any(|p| p[2] != 0 || p[3] != 255) {
        return Err("two-channel encoding requires unused blue and alpha channels".into());
    }
    let codec = if two_channels { Format::Bc5 } else if alpha { Format::Bc3 } else { Format::Bc1 };
    let format = if two_channels { 83 } else { match (alpha, linear) { (false,false)=>72, (false,true)=>71, (true,false)=>78, (true,true)=>77 } };
    let mut levels = Vec::new();
    loop {
        let (w, h) = pixels.dimensions();
        let mut blocks = vec![0; codec.compressed_size(w as usize, h as usize)];
        codec.compress(
            pixels.as_raw(),
            w as usize,
            h as usize,
            Params::default(),
            &mut blocks,
        );
        levels.push(blocks);
        if w == 1 && h == 1 {
            break;
        }
        if linear {
            pixels = resize(&pixels,(w / 2).max(1),(h / 2).max(1),FilterType::Triangle);
            continue;
        }
        // Filter radiance in linear space before encoding the next sRGB level.
        let linear = image::DynamicImage::ImageRgba8(pixels).to_rgba32f();
        let linear = image::ImageBuffer::from_fn(w, h, |x, y| {
            linear.get_pixel(x, y).map_with_alpha(srgb_to_linear, |a| a)
        });
        let next = resize(
            &linear,
            (w / 2).max(1),
            (h / 2).max(1),
            FilterType::Triangle,
        );
        pixels = image::ImageBuffer::from_fn(next.width(), next.height(), |x, y| {
            next.get_pixel(x, y)
                .map_with_alpha(linear_to_srgb, |a| a)
                .0
                .map(|v| (v * 255.).round() as u8)
                .into()
        });
    }
    let texture = ModelTexture::tiled(name, width, height, format, &levels)?;
    let sections = write_dictionary(&DictionaryModel {
        textures: vec![texture.clone()],
        capacity: 1,
    })?;
    let parsed = read_dictionary_model(&sections.virtual_section, &sections.physical)?;
    if parsed.textures.as_slice() != [texture] {
        return Err("dictionary read-back mismatch".into());
    }
    let packed = write_rpf9_resource(&sections)?;
    let (layout, body) = read_rpf9_body(
        std::io::Cursor::new(&packed),
        0,
        (sections.virtual_section.len() + sections.physical.len()) as u64 + 32,
    )?;
    let unpacked = Rpf9Sections::of(&layout, &body).ok_or("missing dictionary sections")?;
    let roundtrip = read_dictionary_model(&unpacked.virtual_section, &unpacked.physical)?;
    if roundtrip != parsed {
        return Err("packed dictionary read-back mismatch".into());
    }
    let dictionary = read_dictionary(&unpacked.virtual_section, Some(&unpacked.physical))?;
    let entry = dictionary
        .entries
        .into_iter()
        .next()
        .ok_or("missing texture")?
        .1?;
    let Entry::Texture(loaded) = entry else {
        return Err("expected texture".into());
    };
    let decoded = loaded
        .texture
        .map_err(|_| "could not untile packed texture")?;
    if decoded.pixels.iter().ne(levels.iter().flatten()) {
        return Err("untiled mip chain differs from source blocks".into());
    }
    let out = Path::new(directory);
    fs::create_dir(out)?;
    fs::write(out.join(format!("{name}.blockmapped")), packed)?;
    fs::write(out.join("virtual.bin"), sections.virtual_section)?;
    fs::write(out.join("physical.bin"), sections.physical)?;
    Ok(())
}
use image::Pixel;
fn srgb_to_linear(v: f32) -> f32 {
    if v <= 0.04045 {
        v / 12.92
    } else {
        ((v + 0.055) / 1.055).powf(2.4)
    }
}
fn linear_to_srgb(v: f32) -> f32 {
    if v <= 0.0031308 {
        12.92 * v
    } else {
        1.055 * v.powf(1. / 2.4) - 0.055
    }
}

