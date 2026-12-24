//! A `.ywr` built as an owned value with invented content: a route of two
//! waypoints with its flags set, saved, reopened equal and saved again to the
//! same bytes. Needs no game file.

use or_io::decl::File;
use or_io::gta5::{FwWaypointRecordingRoute, RouteData};

fn authored() -> FwWaypointRecordingRoute {
    let waypoint = |xyz, packed: u32| RouteData {
        xyz,
        packed_struct1_as_integer: packed,
        packed_struct2_as_integer: packed.rotate_left(8),
        ..Default::default()
    };
    FwWaypointRecordingRoute {
        flags1: 3,
        flags2: 5,
        waypoints: vec![
            waypoint([1200.5, -340.25, 31.0], 0x2A80_0001),
            waypoint([1210.0, -338.0, 31.5], 0x2C40_0002),
        ],
        ..Default::default()
    }
}

#[test]
fn an_authored_ywr_reopens_equal_and_reaches_a_fixed_point() {
    let first = authored().to_bytes().unwrap();
    let again = FwWaypointRecordingRoute::from_bytes(&first).unwrap();
    assert_eq!(again, authored());
    assert_eq!(again.waypoints.len(), 2);
    assert_eq!(again.to_bytes().unwrap(), first);
}
