import tempfile
import unittest
from pathlib import Path
from instance import InstanceLock

class InstanceTests(unittest.TestCase):
    def test_one_instance_per_database(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'vroom.lock'
            first, second = InstanceLock(path), InstanceLock(path)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            first.close()
            self.assertTrue(second.acquire())
            second.close()

if __name__ == '__main__':
    unittest.main()
