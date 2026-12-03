import json
import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import music


class MediaTests(unittest.TestCase):
    def test_normalize_rejects_invalid_and_unknown(self):
        self.assertEqual(music.normalize([])['state'], 'unavailable')
        self.assertEqual(music.normalize({'state':'notreal'})['state'], 'unavailable')
        self.assertEqual(music.normalize({'state':'Paused', 'title':' A ', 'artist':None})['title'], 'A')
        self.assertEqual(music.normalize({'state':'idle'}), {'state':'idle'})
        for state in ('closed', 'opened', 'changing'):
            self.assertEqual(music.normalize({'state':state}), {'state':'idle'})

    def test_access_denied_status_survives_normalization(self):
        status = {'state': 'unavailable', 'error': 'Windows denied access to media sessions'}
        self.assertEqual(music.normalize(status), status)

    @patch('music.shutil.which', return_value='powershell.exe')
    @patch('music.sys.platform', 'win32')
    @patch('music.subprocess.run')
    def test_platform_result_and_no_window(self, run, executable):
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps({'state':'playing', 'title':'Song', 'artist':'Artist'}))
        result = music.get_now_playing()
        self.assertEqual((result['state'], result['title'], result['artist']), ('playing','Song','Artist'))
        self.assertIn('-EncodedCommand', run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs['timeout'], 8)

    @patch('music.shutil.which', return_value='powershell.exe')
    @patch('music.sys.platform', 'win32')
    @patch('music.subprocess.run')
    def test_process_error_is_visible_not_stale(self, run, executable):
        run.return_value = SimpleNamespace(returncode=0, stdout='{')
        self.assertEqual(music.get_now_playing()['state'], 'unavailable')
        run.return_value = SimpleNamespace(returncode=1, stdout='')
        self.assertEqual(music.get_now_playing()['state'], 'unavailable')

    def test_monitor_updates_and_returns_copy(self):
        called = threading.Event()
        def fetch():
            called.set()
            return {'state':'playing', 'title':'Song'}
        monitor=music.MusicMonitor(interval=.01, fetch=fetch)
        monitor.start()
        try:
            self.assertTrue(called.wait(1))
            deadline=time.monotonic()+1
            while monitor.snapshot()['state'] == 'checking' and time.monotonic() < deadline:
                time.sleep(.01)
            result=monitor.snapshot()
            self.assertEqual(result['title'],'Song')
            self.assertIn('observed_at', result)
            result['title']='changed'
            self.assertEqual(monitor.snapshot()['title'],'Song')
        finally:
            monitor.close()

if __name__ == '__main__':
    unittest.main()
