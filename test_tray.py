import queue
import threading
import unittest
from tray import Tray


class TrayTests(unittest.TestCase):
    def test_callbacks_dispatch_on_polling_thread(self):
        calls = []
        current = threading.get_ident()
        tray = Tray(lambda: calls.append(('show', threading.get_ident())),
                    lambda: calls.append(('quit', threading.get_ident())))
        tray._events.put('show')
        tray._events.put('quit')
        tray.poll()
        self.assertEqual(calls, [('show', current), ('quit', current)])

    def test_poll_empty_and_stop_before_start(self):
        tray = Tray(lambda: None, lambda: None)
        tray.poll()
        tray.stop()
        self.assertIsNone(tray.error)

    def test_failed_initialization_does_not_hide_app(self):
        tray = Tray(lambda: None, lambda: None)
        def failed():
            raise RuntimeError('test failure')
        tray._run_windows = failed
        self.assertFalse(tray.start(timeout=1))
        self.assertIn('test failure', tray.error)
        tray.stop()


if __name__ == '__main__':
    unittest.main()
