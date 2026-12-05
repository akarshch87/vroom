import unittest
from desktop import project_route, format_time
from forza_tiles import PIXEL_A, PIXEL_B, WORLD_A, WORLD_B, tile_view, world_pixel

class RouteTests(unittest.TestCase):
    def test_route_preserves_direction_and_aspect(self):
        points = [{'x': 0.0, 'z': 0.0}, {'x': 100.0, 'z': 50.0}]
        route = project_route(points, 400, 300)
        self.assertEqual(len(route), 2)
        self.assertGreater(route[1][0], route[0][0])
        self.assertLess(route[1][1], route[0][1])
        self.assertAlmostEqual((route[1][0] - route[0][0]) / (route[0][1] - route[1][1]), 2)

    def test_invalid_or_empty_routes(self):
        self.assertEqual(project_route([], 100, 100), [])
        self.assertEqual(project_route([{'x': float('nan'), 'z': 0.0}], 100, 100), [])
        self.assertEqual(format_time(125), '2:05')

    def test_world_anchors_and_tile_plan_use_same_grid(self):
        self.assertEqual(world_pixel(*WORLD_A), PIXEL_A)
        self.assertEqual(world_pixel(*WORLD_B), PIXEL_B)
        tiles, route = tile_view([dict(x=x, z=z) for x, z in (WORLD_A, WORLD_B)], 600, 400)
        self.assertTrue(tiles)
        self.assertEqual(len(route), 2)
        self.assertTrue(all(0 <= x < 600 and 0 <= y < 400 for x, y in route))
        self.assertGreater(route[0][0], route[1][0])
        self.assertLess(route[0][1], route[1][1])

if __name__ == '__main__':
    unittest.main()
