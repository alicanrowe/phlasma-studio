"""Desk checks for drives that a clash sweep cannot see: is the motor strong enough, does the screw reach."""


def motor_margin(holding_nm, rated_a, run_a, need_nm, derate=1.0):
    """available / needed torque at the configured current. derate covers speed (below 1 away from standstill)."""
    return holding_nm * min(run_a / rated_a, 1.0) * derate / need_nm


def motor_ok(holding_nm, rated_a, run_a, need_nm, derate=1.0, minimum=2.0):
    return motor_margin(holding_nm, rated_a, run_a, need_nm, derate) >= minimum


def screw_engagement(length, through, washer=0.0):
    """mm of thread left after the screw passes what it clamps (head seat to the tapped face)."""
    return length - through - washer


def screw_ok(length, through, thread_d, washer=0.0, min_diameters=0.8):
    return screw_engagement(length, through, washer) >= min_diameters * thread_d
