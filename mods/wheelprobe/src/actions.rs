//! The scripted capture session (docs/wheel-ffb/phase0-capture-session.md).
//! Step numbers and labels must match the doc and the labels
//! `tools/state_scan_diff.py vehicle` expects.

#[derive(Debug, Clone, Copy)]
pub struct Action {
    pub step: u32,
    pub label: &'static str,
    /// Seconds between the key press and the first sample.
    pub countdown_s: u32,
    pub samples: u32,
    pub interval_ms: u32,
}

const fn hold(step: u32, label: &'static str) -> Action {
    Action { step, label, countdown_s: 3, samples: 6, interval_ms: 100 }
}

const fn event(step: u32, label: &'static str, seconds: u32) -> Action {
    Action { step, label, countdown_s: 2, samples: seconds * 20, interval_ms: 50 }
}

pub const ACTIONS: [Action; 20] = [
    hold(1, "idle_stopped"),
    hold(2, "steer_left_stopped"),
    hold(3, "steer_centre_stopped"),
    hold(4, "steer_right_stopped"),
    hold(5, "steer_centre_stopped"),
    hold(6, "handbrake_stopped"),
    hold(7, "reverse_slow"),
    hold(8, "cruise_straight"),
    hold(9, "full_throttle"),
    hold(10, "coast"),
    hold(11, "brake_moving"),
    hold(12, "handbrake_moving"),
    hold(13, "steer_left_moving"),
    hold(14, "steer_right_moving"),
    event(15, "accelerate_from_stop", 8),
    event(16, "kerb", 4),
    event(17, "jump", 5),
    event(18, "crash", 4),
    hold(19, "idle_stopped"),
    hold(20, "steer_left_stopped"),
];

#[cfg(test)]
mod tests {
    #[test]
    fn steps_are_numbered_in_order() {
        for (i, a) in super::ACTIONS.iter().enumerate() {
            assert_eq!(a.step as usize, i + 1);
        }
    }
}
