"""Windows notification area integration for the vroom desktop app.

All user callbacks are delivered by poll(), which must be called from the UI
thread. The Win32 message loop runs on a separate thread and never touches Tk.
"""
import os
import queue
import threading
import uuid


class Tray:
    def __init__(self, on_show, on_quit, icon_path=None):
        self.on_show = on_show
        self.on_quit = on_quit
        self.icon_path = str(icon_path) if icon_path else None
        self._events = queue.Queue()
        self._ready = threading.Event()
        self._thread = None
        self._hwnd = None
        self._started = False
        self.error = None

    def start(self, timeout=5):
        """Create the icon; return False if the window should remain visible."""
        if self._thread and self._thread.is_alive():
            return self._started
        if os.name != 'nt':
            self.error = 'System tray is supported on Windows only.'
            return False
        self._ready.clear()
        self.error = None
        self._thread = threading.Thread(target=self._run, name='vroom-tray', daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            self.error = 'The system tray did not start in time.'
            # If it starts later, close it. Do not allow an orphaned hidden icon.
            threading.Thread(target=self._close_when_ready, daemon=True).start()
            return False
        return self._started

    def _close_when_ready(self):
        self._ready.wait()
        self.stop()

    def poll(self):
        """Dispatch pending menu actions on the calling thread."""
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            if event == 'show':
                self.on_show()
            elif event == 'quit':
                self.on_quit()
                break

    def stop(self, timeout=2):
        """Remove the tray icon and end the Win32 message loop."""
        if self._hwnd and os.name == 'nt':
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, 0x0010, 0, 0)  # WM_CLOSE
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout)

    def _run(self):
        try:
            self._run_windows()
        except Exception as exc:
            self.error = str(exc)
            self._started = False
            self._ready.set()

    def _run_windows(self):
        import ctypes
        from ctypes import wintypes

        user32, shell32, kernel32 = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASS(ctypes.Structure):
            _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', WNDPROC),
                        ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
                        ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HICON),
                        ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                        ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR)]

        class GUID(ctypes.Structure):
            _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD),
                        ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]

        class NOTIFYICONDATA(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT),
                        ('uFlags', wintypes.UINT), ('uCallbackMessage', wintypes.UINT),
                        ('hIcon', wintypes.HICON), ('szTip', wintypes.WCHAR * 128),
                        ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD),
                        ('szInfo', wintypes.WCHAR * 256), ('uTimeoutOrVersion', wintypes.UINT),
                        ('szInfoTitle', wintypes.WCHAR * 64), ('dwInfoFlags', wintypes.DWORD),
                        ('guidItem', GUID), ('hBalloonIcon', wintypes.HICON)]

        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
        user32.LoadIconW.restype = wintypes.HICON
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                          ctypes.c_int, wintypes.HWND, wintypes.LPVOID]
        user32.TrackPopupMenu.restype = wintypes.UINT
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

        WM_DESTROY, WM_CLOSE, WM_APP, WM_RBUTTONUP = 0x0002, 0x0010, 0x8000, 0x0205
        WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0202, 0x0203
        notify_message = WM_APP + 1
        taskbar_created = user32.RegisterWindowMessageW('TaskbarCreated')
        name = 'vroom_tray_' + uuid.uuid4().hex
        instance = kernel32.GetModuleHandleW(None)
        data = NOTIFYICONDATA()
        data.cbSize = ctypes.sizeof(data)
        icon = None
        icon_owned = False
        hwnd = None
        registered = False
        icon_added = False
        try:
            @WNDPROC
            def window_proc(window, msg, wparam, lparam):
                if msg == taskbar_created:
                    shell32.Shell_NotifyIconW(0, ctypes.byref(data))
                    return 0
                if msg == notify_message:
                    if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                        self._events.put('show')
                    elif lparam == WM_RBUTTONUP:
                        menu = user32.CreatePopupMenu()
                        if menu:
                            try:
                                user32.AppendMenuW(menu, 0, 1, 'Open vroom')
                                user32.AppendMenuW(menu, 0, 2, 'Quit vroom')
                                cursor = wintypes.POINT()
                                user32.GetCursorPos(ctypes.byref(cursor))
                                user32.SetForegroundWindow(window)
                                choice = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, cursor.x, cursor.y, 0, window, None)
                                if choice == 1:
                                    self._events.put('show')
                                elif choice == 2:
                                    self._events.put('quit')
                            finally:
                                user32.DestroyMenu(menu)
                    return 0
                if msg == WM_CLOSE:
                    user32.DestroyWindow(window)
                    return 0
                if msg == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(window, msg, wparam, lparam)

            wc = WNDCLASS()
            wc.lpfnWndProc = window_proc
            wc.hInstance = instance
            wc.lpszClassName = name
            if not user32.RegisterClassW(ctypes.byref(wc)):
                raise OSError('Could not register the tray window')
            registered = True
            hwnd = user32.CreateWindowExW(0, name, 'vroom', 0, 0, 0, 0, 0, None, None, instance, None)
            if not hwnd:
                raise OSError('Could not create the tray window')
            if self.icon_path:
                icon = user32.LoadImageW(None, self.icon_path, 1, 0, 0, 0x10 | 0x40)  # icon, file, default size
                icon_owned = bool(icon)
            if not icon:
                icon = user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(32512), wintypes.LPCWSTR))
            if not icon:
                raise OSError('Could not load the tray icon')
            data.hWnd, data.uID = hwnd, 1
            data.uFlags, data.uCallbackMessage, data.hIcon = 0x1 | 0x2 | 0x4, notify_message, icon
            data.szTip = 'vroom'
            if not shell32.Shell_NotifyIconW(0, ctypes.byref(data)):
                raise OSError('Could not add the system tray icon')
            icon_added = True
            self._hwnd = hwnd
            self._started = True
            self._ready.set()
            message = wintypes.MSG()
            while True:
                result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        except Exception as exc:
            self.error = str(exc)
        finally:
            if icon_added:
                shell32.Shell_NotifyIconW(2, ctypes.byref(data))
            if hwnd and user32.IsWindow(hwnd):
                user32.DestroyWindow(hwnd)
            if icon_owned and icon:
                user32.DestroyIcon(icon)
            if registered:
                user32.UnregisterClassW(name, instance)
            self._hwnd = None
            self._started = False
            self._ready.set()
