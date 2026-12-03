"""Tests against documented Forza Horizon 6 byte offsets."""
import math
import struct
import unittest

from telemetry import PACKET_SIZE, parse_packet


def fixture():
    packet = bytearray(PACKET_SIZE)
    struct.pack_into("<iI", packet, 0, 1, 4294967295)
    struct.pack_into("<fff", packet, 8, 9000.0, 800.0, 4500.0)
    struct.pack_into("<24f", packet, 20, *[float(i + 1) for i in range(24)])
    struct.pack_into("<f", packet, 56, 1.25)
    struct.pack_into("<4i", packet, 116, 1, 0, 1, 0)
    struct.pack_into("<4i", packet, 132, 0, 1, 0, 1)
    struct.pack_into("<4f", packet, 148, .1, .2, .3, .4)
    struct.pack_into("<4f", packet, 164, .5, .6, .7, .8)
    struct.pack_into("<4f", packet, 180, .9, 1.0, 1.1, 1.2)
    struct.pack_into("<4f", packet, 196, .01, .02, .03, .04)
    struct.pack_into("<iiiii", packet, 212, 123, 5, 900, 2, 8)
    struct.pack_into("<Iff", packet, 232, 13, 2.5, 6.0)
    struct.pack_into("<ffff", packet, 244, 100.5, 20.0, -200.0, 40.0)
    struct.pack_into("<2f", packet, 260, 120000.0, 350.0)
    struct.pack_into("<4f", packet, 268, 80.0, 81.0, 82.0, 83.0)
    struct.pack_into("<3f", packet, 284, 12.5, .75, 3200.0)
    struct.pack_into("<4f", packet, 296, 90.0, 91.0, 45.0, 120.0)
    struct.pack_into("<f", packet, 292, 3200.0)
    struct.pack_into("<HBBBBBBb", packet, 312, 7, 4, 220, 15, 3, 2, 5, -80)
    struct.pack_into("<2b", packet, 321, -12, 23)
    return packet


class PacketTests(unittest.TestCase):
    def test_documented_offsets_and_units(self):
        parsed = parse_packet(fixture())
        self.assertTrue(parsed['active'])
        self.assertEqual(parsed['timestamp_ms'], 4294967295)
        self.assertEqual(parsed['rpm'], 4500.0)
        self.assertAlmostEqual(parsed['yaw_rad'], 1.25)
        self.assertEqual(parsed['car_ordinal'], 123)
        self.assertEqual(parsed['car_group'], 13)
        self.assertEqual(parsed['collision_speed_delta_mps'], 2.5)
        self.assertEqual(parsed['position_x_m'], 100.5)
        self.assertEqual(parsed['position_z_m'], -200)
        self.assertEqual(parsed['speed_mps'], 40)
        self.assertEqual(parsed['distance_m'], 3200)
        self.assertEqual(parsed['lap'], 7)
        self.assertEqual(parsed['throttle'], 220)
        self.assertEqual(parsed['brake'], 15)
        self.assertEqual(parsed['gear'], 5)
        self.assertEqual(parsed['steering'], -80)
        self.assertEqual(parsed['acceleration_x_mps2'], 1.0)
        self.assertEqual(parsed['velocity_z_mps'], 6.0)
        self.assertAlmostEqual(parsed['yaw_rad'], 1.25)
        self.assertEqual(parsed['pitch_rad'], 11.0)
        self.assertEqual(parsed['suspension_normalized_front_left'], 13.0)
        self.assertEqual(parsed['tire_slip_ratio_rear_right'], 20.0)
        self.assertEqual(parsed['wheel_rotation_speed_rad_s_front_left'], 21.0)
        self.assertEqual(parsed['wheel_on_rumble_strip_rear_left'], 1)
        self.assertEqual(parsed['wheel_in_puddle_front_right'], 1)
        self.assertAlmostEqual(parsed['surface_rumble_rear_right'], .4)
        self.assertAlmostEqual(parsed['tire_slip_angle_front_left'], .5)
        self.assertAlmostEqual(parsed['tire_combined_slip_rear_right'], 1.2)
        self.assertAlmostEqual(parsed['suspension_travel_m_rear_left'], .03)
        self.assertEqual(parsed['power_w'], 120000.0)
        self.assertEqual(parsed['tire_temperature_rear_right'], 83.0)
        self.assertEqual(parsed['boost_psi'], 12.5)
        self.assertEqual(parsed['fuel'], .75)
        self.assertEqual(parsed['best_lap_s'], 90.0)
        self.assertEqual(parsed['current_race_time_s'], 120.0)
        self.assertEqual(parsed['normalized_driving_line'], -12)
        self.assertEqual(parsed['normalized_ai_brake_difference'], 23)

    def test_idle_packet(self):
        self.assertFalse(parse_packet(bytes(PACKET_SIZE))['active'])

    def test_length_and_type_rejected(self):
        for packet in (None, b'', bytes(323), bytes(325), 'x' * PACKET_SIZE):
            with self.subTest(packet_type=type(packet), size=len(packet) if packet is not None else None):
                with self.assertRaises(ValueError):
                    parse_packet(packet)

    def test_invalid_nonfinite_and_state_rejected(self):
        for offset, fmt, value in ((0, '<i', 2), (244, '<f', math.nan),
                                   (256, '<f', math.inf), (256, '<f', -1.0)):
            with self.subTest(offset=offset, value=value):
                packet = fixture()
                struct.pack_into(fmt, packet, offset, value)
                with self.assertRaises(ValueError):
                    parse_packet(packet)


if __name__ == '__main__':
    unittest.main()
