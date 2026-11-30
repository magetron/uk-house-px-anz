"""The House Map window (adapted from Banker's): a real Windows window (Edge WebView2, through pywebview) with its own place on the taskbar.
Opening it starts the servers. Closing it stops them and Claude; Claude resumes its conversation on the next open."""
import ctypes
import subprocess
import sys
import traceback
import uuid
import winreg
from ctypes import POINTER, WINFUNCTYPE, byref, c_long, c_ulong, c_ushort, c_void_p, c_wchar_p, sizeof
from pathlib import Path

from .config import APP_DIR, LOG, REPO_DIR, WEB_HOST, WEB_PORT

TITLE = "House Map"
APP_ID = "HouseMap"  # the taskbar groups and pins by this, so the shortcut and the window must both carry it
ICON = Path(__file__).parent / "static" / "icon.ico"
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
SHORTCUT = REPO_DIR / "House Map.lnk"

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32")
shell32 = ctypes.WinDLL("shell32")
ole32 = ctypes.WinDLL("ole32")

# Windows property names (propkey.h): System.AppUserModel.*
PROPERTY_GROUP = uuid.UUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3").bytes_le
ID, RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME = 5, 2, 3, 4
IID_PROPERTY_STORE = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99").bytes_le)


class _Key(ctypes.Structure):  # PROPERTYKEY
    _fields_ = [("group", ctypes.c_byte * 16), ("id", c_ulong)]


class _Value(ctypes.Structure):  # PROPVARIANT holding a string (VT_LPWSTR)
    _fields_ = [("type", c_ushort), ("_reserved", c_ushort * 3), ("text", c_wchar_p), ("_rest", c_void_p)]


def _write_properties(store, values):
    """Set string properties on an IPropertyStore (a window's or a shortcut's) and release it."""
    methods = ctypes.cast(store, POINTER(POINTER(c_void_p))).contents
    set_value = WINFUNCTYPE(c_long, c_void_p, POINTER(_Key), POINTER(_Value))(methods[6])
    commit = WINFUNCTYPE(c_long, c_void_p)(methods[7])
    release = WINFUNCTYPE(c_ulong, c_void_p)(methods[2])
    group = (ctypes.c_byte * 16).from_buffer_copy(PROPERTY_GROUP)
    for key, text in values.items():
        result = set_value(store, byref(_Key(group, key)), byref(_Value(31, text=text)))
        if result < 0:
            raise OSError(f"couldn't set window property {key}: {result:#x}")
    commit(store)
    release(store)


def _set_relaunch(hwnd):
    """Tell the taskbar what this window is. Without it, pinning the window would pin bare pythonw.exe."""
    ole32.CoInitialize(None)  # this runs on a background thread
    store = c_void_p()
    shell32.SHGetPropertyStoreForWindow(c_void_p(hwnd), byref(IID_PROPERTY_STORE), byref(store))
    _write_properties(store, {
        ID: APP_ID,
        RELAUNCH_COMMAND: f'"{PYTHONW}" -m housemap app',
        RELAUNCH_NAME: TITLE,
        RELAUNCH_ICON: f"{ICON},0",
    })


def make_shortcut():
    """(Re)create House Map.lnk in the project folder, carrying the same identity as the window."""
    make = (f'$s = (New-Object -ComObject WScript.Shell).CreateShortcut("{SHORTCUT}"); $s.TargetPath = "{PYTHONW}"; '
            f'$s.Arguments = "-m housemap app"; $s.WorkingDirectory = "{REPO_DIR}"; $s.IconLocation = "{ICON},0"; $s.Save()')
    subprocess.run(["powershell", "-NoProfile", "-Command", make], check=True)
    ole32.CoInitialize(None)
    store = c_void_p()
    get_store = shell32.SHGetPropertyStoreFromParsingName
    get_store.argtypes = [ctypes.c_wchar_p, c_void_p, ctypes.c_int, c_void_p, POINTER(c_void_p)]
    result = get_store(str(SHORTCUT), None, 2, byref(IID_PROPERTY_STORE), byref(store))  # 2 = read and write
    if result < 0:
        raise OSError(f"couldn't open {SHORTCUT}: {result:#x}")
    _write_properties(store, {ID: APP_ID})
    return str(SHORTCUT)


def _stop_children_on_exit():
    """Put this process in a Windows job, so all it starts (servers, Claude) ends with it, even after a crash."""
    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit; only LimitFlags is used
        _fields_ = [("_before", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("_after", ctypes.c_byte * 124)]
    kernel32.CreateJobObjectW.restype = c_void_p
    kernel32.GetCurrentProcess.restype = c_void_p
    job = c_void_p(kernel32.CreateJobObjectW(None, None))
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (kernel32.SetInformationJobObject(job, 9, byref(limits), sizeof(limits))  # 9 = extended limits
            and kernel32.AssignProcessToJobObject(job, c_void_p(kernel32.GetCurrentProcess()))):
        raise ctypes.WinError(ctypes.get_last_error())


def _already_open() -> bool:
    """If House Map is already open, bring its window to the front. Each port gets its own, for test copies."""
    kernel32.CreateMutexW(None, False, f"HouseMap-{WEB_PORT}")  # released by Windows when this process ends
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    hwnd = user32.FindWindowW(None, TITLE)
    if hwnd:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
    return True


def _page_colour() -> str:
    """The page's background for the current Windows theme, so the window doesn't flash white while it loads."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return "#f9f9f7" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "#0d0d0d"
    except OSError:
        return "#0d0d0d"


def _message(text, colour) -> str:
    return (f'<!doctype html><meta name="color-scheme" content="light dark"><title>{TITLE}</title>'
            f'<body style="margin:0;height:100vh;display:grid;place-items:center;background:{colour};'
            f'color:#898781;font:15px system-ui,sans-serif">{text}</body>')


def _storage() -> Path:
    """The window's own browser profile (remembers the Claude pane's width etc.), in the app folder."""
    folder = APP_DIR / "window"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class _Api:
    """What the pages can call in this window (the zoom keys in web.py). The leading _ keeps _window from the pages."""
    _window = None

    def zoom(self, step):
        """One step bigger (1) or smaller (-1), or back to normal (0)."""
        from System import Action  # .NET, loaded by webview.start
        form = self._window.native
        view = form.browser.webview

        def apply():
            view.ZoomFactor = 1.0 if step == 0 else max(.5, min(3.0, round(view.ZoomFactor + step * .1, 2)))
        form.Invoke(Action(apply))


def _run(start_servers):
    if _already_open():
        return
    shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    _stop_children_on_exit()
    import webview  # slow to load, and only the window needs it

    colour = _page_colour()
    api = _Api()
    window = webview.create_window(TITLE, html=_message("Starting…", colour), maximized=True, background_color=colour,
                                   text_select=True, zoomable=True, js_api=api)
    api._window = window

    def boot():
        try:
            window.events.loaded.wait()  # "Starting…" is up, so the window and the browser inside it exist
            form = window.native
            _set_relaunch(form.Handle.ToInt64())
            # Without this the keyboard stays on the outer window: nothing typed reaches Claude until you click.
            from System import Action  # .NET, loaded by webview.start

            def prepare():
                form.browser.webview.Focus()
                form.browser.webview.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True  # right-click: Reload, Copy...
            form.Invoke(Action(prepare))
            if not all(start_servers().values()):
                raise RuntimeError("the servers didn't start")
            window.load_url(f"http://{WEB_HOST}:{WEB_PORT}/")
        except Exception:
            _log_failure()
            window.load_html(_message(f"House Map couldn't start. See {LOG}", colour))

    webview.start(boot, gui="edgechromium", private_mode=False, storage_path=str(_storage()), icon=str(ICON))


def _log_failure():
    """pythonw has no console, so a failure would otherwise be silent."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(traceback.format_exc())


def main(start_servers):
    try:
        _run(start_servers)
    except Exception:
        _log_failure()
        user32.MessageBoxW(None, f"House Map couldn't open. See {LOG}", TITLE, 0x10)
