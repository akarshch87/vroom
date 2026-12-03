"""Decode the documented Forza Horizon 6 Data Out packet.

The game emits a fixed 324 byte little endian UDP packet. Coordinates are
world metres, speed is metres per second, and the game timestamp may wrap.
Field offsets and units follow the official FH6 Data Out documentation.
"""

import math
import struct

PACKET_SIZE = 324
_CORNERS = ("front_left", "front_right", "rear_left", "rear_right")


def _corner_values(prefix, values):
    return {f"{prefix}_{corner}": value for corner, value in zip(_CORNERS, values)}


def parse_packet(packet):
    """Return a flat JSON-serializable sample or raise ``ValueError``.

    Supports the fixed FH6 packet layout only. The final byte is padding.
    Existing app keys are retained; documented additional fields are exposed
    with unit-bearing names where applicable.
    """
    if not isinstance(packet, (bytes, bytearray, memoryview)) or len(packet) != PACKET_SIZE:
        raise ValueError("Expected exactly 324 bytes of Forza Horizon 6 telemetry")
    race_on, timestamp_ms = struct.unpack_from("<iI", packet, 0)
    if race_on not in (0, 1):
        raise ValueError("Invalid driving state")

    rpm_max, rpm_idle, rpm = struct.unpack_from("<3f", packet, 8)
    motion = struct.unpack_from("<24f", packet, 20)
    suspension_norm = motion[12:16]
    tire_slip_ratio = motion[16:20]
    wheel_rotation = motion[20:24]
    rumble_strip = struct.unpack_from("<4i", packet, 116)
    puddles = struct.unpack_from("<4i", packet, 132)
    surface_rumble = struct.unpack_from("<4f", packet, 148)
    slip_angle = struct.unpack_from("<4f", packet, 164)
    combined_slip = struct.unpack_from("<4f", packet, 180)
    suspension_travel = struct.unpack_from("<4f", packet, 196)

    car_ordinal, car_class, performance_index, drivetrain, cylinders = struct.unpack_from("<5i", packet, 212)
    car_group = struct.unpack_from("<I", packet, 232)[0]
    collision_delta, collision_mass = struct.unpack_from("<2f", packet, 236)
    position = struct.unpack_from("<4f", packet, 244)
    power_w, torque_nm = struct.unpack_from("<2f", packet, 260)
    tire_temp = struct.unpack_from("<4f", packet, 268)
    boost_psi, fuel, distance_m = struct.unpack_from("<3f", packet, 284)
    best_lap, last_lap, current_lap, race_time = struct.unpack_from("<4f", packet, 296)
    lap, race_position, throttle, brake, clutch, handbrake, gear, steering = struct.unpack_from("<HBBBBBBb", packet, 312)
    driving_line, ai_brake_difference = struct.unpack_from("<2b", packet, 321)

    float_values = (rpm_max, rpm_idle, rpm, *motion, *surface_rumble, *slip_angle,
                    *combined_slip, *suspension_travel, collision_delta, collision_mass,
                    *position, power_w, torque_nm, *tire_temp, boost_psi, fuel,
                    distance_m, best_lap, last_lap, current_lap, race_time)
    if not all(math.isfinite(value) for value in float_values) or position[3] < 0:
        raise ValueError("Telemetry contains an invalid numeric value")

    result = {
        "active": bool(race_on), "timestamp_ms": timestamp_ms,
        "position_x_m": position[0], "position_y_m": position[1], "position_z_m": position[2],
        "speed_mps": position[3], "distance_m": distance_m, "yaw_rad": motion[9],
        "rpm": rpm, "rpm_max": rpm_max, "rpm_idle": rpm_idle,
        "car_ordinal": car_ordinal, "car_class": car_class,
        "car_performance_index": performance_index, "car_group": car_group,
        "drivetrain": drivetrain, "cylinders": cylinders,
        "collision_speed_delta_mps": collision_delta, "collision_mass": collision_mass,
        "lap": lap, "race_position": race_position,
        "throttle": throttle, "brake": brake, "clutch": clutch, "handbrake": handbrake,
        "gear": gear, "steering": steering,
        "acceleration_x_mps2": motion[0], "acceleration_y_mps2": motion[1], "acceleration_z_mps2": motion[2],
        "velocity_x_mps": motion[3], "velocity_y_mps": motion[4], "velocity_z_mps": motion[5],
        "angular_velocity_x_rad_s": motion[6], "angular_velocity_y_rad_s": motion[7], "angular_velocity_z_rad_s": motion[8],
        "pitch_rad": motion[10], "roll_rad": motion[11],
        "power_w": power_w, "torque_nm": torque_nm, "boost_psi": boost_psi, "fuel": fuel,
        "best_lap_s": best_lap, "last_lap_s": last_lap, "current_lap_s": current_lap,
        "current_race_time_s": race_time,
        "normalized_driving_line": driving_line,
        "normalized_ai_brake_difference": ai_brake_difference,
    }
    for prefix, values in (("suspension_normalized", suspension_norm),
                           ("tire_slip_ratio", tire_slip_ratio),
                           ("wheel_rotation_speed_rad_s", wheel_rotation),
                           ("wheel_on_rumble_strip", rumble_strip), ("wheel_in_puddle", puddles),
                           ("surface_rumble", surface_rumble), ("tire_slip_angle", slip_angle),
                           ("tire_combined_slip", combined_slip),
                           ("suspension_travel_m", suspension_travel),
                           ("tire_temperature", tire_temp)):
        result.update(_corner_values(prefix, values))
    return result
