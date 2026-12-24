//! A `.ybd` built as an owned value with invented content: a dictionary of
//! one sphere, saved, reopened equal and saved again to the same bytes. Needs
//! no game file.

use or_io::decl::{File, Open};
use or_io::gta5::bounds::{BoundType, PhBound, PhBoundAny, PhBoundSphere};
use or_io::gta5::shared::{PgDictionary, Vec4V};

fn sphere() -> PhBoundAny {
    let v4 = |x, y, z, w| Vec4V {
        x,
        y,
        z,
        w,
        ..Default::default()
    };
    let mut base = PhBound {
        r#type: Open::new(BoundType::Sphere),
        flags: 3,
        part_index: 7,
        radius_around_centroid: 0.5,
        bounding_box_max_xyz_margin_w: v4(1201.0, -339.75, 31.5, 0.5),
        centroid_offset_xyz_material_id0_w: v4(1200.5, -340.25, 31.0, f32::from_bits(0x37)),
        cg_offset_xyz_material_id1_w: v4(1200.5, -340.125, 31.0, f32::from_bits(0x1_0002)),
        volume_distribution: v4(0.5, 0.25, 0.125, 2.0),
        ..Default::default()
    };
    base.set_bounding_box_min([1200.0, -340.75, 30.5]);
    PhBoundAny::PhBoundSphere(PhBoundSphere {
        base,
        ..Default::default()
    })
}

fn authored() -> PgDictionary<PhBoundAny> {
    PgDictionary {
        codes: vec![0x1234_5678],
        entries: vec![Some(Box::new(sphere()))],
        ..Default::default()
    }
}

#[test]
fn an_authored_ybd_reopens_equal_and_reaches_a_fixed_point() {
    let first = authored().to_bytes().unwrap();
    let again = PgDictionary::<PhBoundAny>::from_bytes(&first).unwrap();
    assert_eq!(again, authored());
    assert_eq!(again.to_bytes().unwrap(), first);
}
