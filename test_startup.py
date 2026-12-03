import unittest
from startup import command_for

class StartupTests(unittest.TestCase):
    def test_startup_command_quotes_path_and_has_background_flag(self):
        command = command_for(r'C:\Some Folder\vroom')
        self.assertTrue(command.startswith('"'))
        self.assertTrue(command.endswith(' --background'))

if __name__ == '__main__':
    unittest.main()
