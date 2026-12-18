"""Windows shell health check and per-data-directory restore event."""
import ctypes as c
import hashlib
from ctypes import wintypes as w


class IconId(c.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT),
                ("guidItem", c.c_byte * 16)]


def rect(hwnd, uid=0):
    ident = IconId(c.sizeof(IconId), hwnd, uid)
    area = w.RECT()
    hr = c.windll.shell32.Shell_NotifyIconGetRect(c.byref(ident), c.byref(area))
    return hr, area.left, area.top, area.right, area.bottom


def registered(status):
    hr, left, top, right, bottom = status
    return hr >= 0 and right > left and bottom > top


class Instance:
    def __init__(self, path):
        kernel = c.WinDLL("kernel32", use_last_error=True)
        self.kernel = kernel
        create = kernel.CreateEventW
        create.argtypes = (c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
        create.restype = w.HANDLE
        kernel.SetEvent.argtypes = [w.HANDLE]
        kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        key = hashlib.sha256(str(path.resolve()).casefold().encode()).hexdigest()
        self.handle = create(None, False, False, "Local\\loltext-" + key)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        self.primary = c.get_last_error() != 183
        if not self.primary:
            kernel.SetEvent(self.handle)

    def restore_requested(self):
        return self.kernel.WaitForSingleObject(self.handle, 0) == 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.kernel.CloseHandle(self.handle)
