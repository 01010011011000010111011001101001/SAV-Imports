//! A `.yvr` built as an owned value with invented content: three sampled
//! frames, every member of each differing from the others, saved, reopened
//! equal and saved again to the same bytes. Needs no game file.

use or_io::decl::File;
use or_io::gta5::{CVehicleRecording, CVehicleStateEachFrame};

fn frame(i: i8) -> CVehicleStateEachFrame {
    let n = i16::from(i);
    CVehicleStateEachFrame {
        time_in_recording: 500 * u32::from(i as u8),
        speed_x: 100 + n,
        speed_y: -200 - n,
        speed_z: 3 * n,
        matrix_a_x: 127 - i,
        matrix_a_y: i,
        matrix_a_z: -i,
        matrix_b_x: 2 * i,
        matrix_b_y: -2 * i,
        matrix_b_z: 3 * i,
        steer_angle: -3 * i,
        gas: 10 + i,
        brake: 20 + i,
        hand_brake: i % 2,
        coors_x: 1200.5 + f32::from(i),
        coors_y: -340.25 * f32::from(i),
        coors_z: 31.0 + 0.5 * f32::from(i),
        ..Default::default()
    }
}

fn authored() -> CVehicleRecording {
    CVehicleRecording {
        states: vec![frame(1), frame(2), frame(3)],
        ..Default::default()
    }
}

#[test]
fn an_authored_yvr_reopens_equal_and_reaches_a_fixed_point() {
    let first = authored().to_bytes().unwrap();
    let again = CVehicleRecording::from_bytes(&first).unwrap();
    assert_eq!(again, authored());
    assert_eq!(again.to_bytes().unwrap(), first);
}
