"""The Windows side, in plain Python: the saved app password, the daily task, the desktop shortcut, and the checks on
where the program folder sits. It runs on the Python inside the program folder, so nothing here needs PowerShell
scripts (which school and work PCs often block) or anything installed."""

import ctypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import errors, storage

APP_NAME = 'Anti Data Broker'
TASK_NAME = APP_NAME + ' (daily)'
OLD_TASK_NAMES = ('Data broker removal (daily)',)  # made by a setup from before the rename
SHORTCUT = APP_NAME + '.lnk'
OLD_SHORTCUTS = ('Data broker dashboard.lnk',)
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a helper program started from here shows no console


# --- The app password, encrypted for this Windows account only (DPAPI) --------------------------------------------
# Stored the way PowerShell's ConvertFrom-SecureString stores it (hex of the DPAPI-encrypted UTF-16 text), so a
# password saved by an earlier version's setup still reads.

class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_char))]


def _crypt(name, data):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    given, out = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    if not getattr(crypt32, name)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):  # 1: never ask the user
        raise OSError('Windows could not ' + ('encrypt' if name == 'CryptProtectData' else 'decrypt') + ' the app password '
                      '(it only opens for the Windows account that saved it).')
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def protect(text):
    return _crypt('CryptProtectData', text.encode('utf-16-le')).hex()


def unprotect(saved):
    return _crypt('CryptUnprotectData', bytes.fromhex(saved.strip())).decode('utf-16-le')


def secret_file():
    return storage.home() / storage.SECRET_NAME


def read_password():
    """The saved app password, or None when there is none (or it cannot be read on this account)."""
    file = secret_file()
    if os.name != 'nt' or not file.is_file():
        return None
    try:
        return unprotect(file.read_text(encoding='ascii')) or None
    except (OSError, ValueError):
        return None


def save_password(text):
    file = secret_file()
    file.write_text(protect(''.join(text.split())), encoding='ascii')  # Gmail shows it in groups of four: no spaces
    storage.only_you(file, 0o600)


def with_saved_password():
    """Put the saved app password in this process's environment, for the commands that send and read mail."""
    if not os.environ.get('FDB_SMTP_PASS'):
        password = read_password()
        if password:
            os.environ['FDB_SMTP_PASS'] = password


# --- Which Python, and which program file ---------------------------------------------------------------------------

def launcher():
    """anti_data_broker.py at the top of the code: it finds the code by itself, whatever Python runs it."""
    return Path(__file__).resolve().parent.parent.parent / 'anti_data_broker.py'


def python(windowless):
    """This Python, as python.exe (with a console) or pythonw.exe (none)."""
    here = Path(sys.executable)
    want = here.with_name('pythonw.exe' if windowless else 'python.exe')
    return want if want.is_file() else here


def program(*words, windowless=False):
    return [str(python(windowless)), str(launcher())] + list(words)


# --- Where the program folder sits ----------------------------------------------------------------------------------

def inside(folder, parent):
    try:
        return bool(parent) and Path(folder).resolve().is_relative_to(Path(parent).resolve())
    except (OSError, ValueError):
        return False


def place_problems(folder, env=None, home=None):
    """What is wrong with keeping the program and its records in `folder`: a list of (kind, message), kind 'stop'
    (setup cannot go on) or 'warn' (it can, if the person says so)."""
    env, home = os.environ if env is None else env, Path(home or Path.home())
    found = []
    temp = [env.get('TEMP'), env.get('TMP'), str(Path(tempfile.gettempdir()))]
    if any(inside(folder, place) for place in temp if place) or '.zip' in str(folder).lower():
        found.append(('stop', 'Setup is running from inside the zip file, or from a temporary folder that Windows empties.\n'
                              'Right-click the zip, choose "Extract All", move the AntiDataBroker folder where you want it '
                              '(Documents is a good place), and run Setup.cmd from there.'))
    elif any(inside(folder, env.get(key)) for key in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432')):
        found.append(('stop', 'The folder is in Program Files, where only an administrator may write, and this program saves '
                              'your records next to itself.\nMove the AntiDataBroker folder somewhere like Documents and run '
                              'Setup.cmd from there.'))
    else:
        if inside(folder, home / 'Downloads'):
            found.append(('warn', 'The folder is in Downloads, which people (and some cleanup tools) empty now and then. '
                                  'Your records live in this folder.\nBetter: close this, move the AntiDataBroker folder to '
                                  'Documents, and run Setup.cmd from there.'))
        if any(inside(folder, env.get(key)) for key in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial')) or \
                'onedrive' in str(folder).lower():
            found.append(('warn', 'The folder is inside OneDrive, so your requests, letters and replies would be copied to '
                                  'your OneDrive account online.\nTo keep them on this PC only, move the AntiDataBroker folder '
                                  'somewhere OneDrive does not sync (for example straight on C:\\, like C:\\AntiDataBroker).'))
    return found


def can_write(folder):
    try:
        with tempfile.NamedTemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def unblock(folder):
    """Clear the "downloaded from the internet" mark Windows puts on every file of a zip, so the daily run and the
    shortcut never stop at a warning. The mark is a small hidden stream, Zone.Identifier, beside each file."""
    cleared = 0
    for path in Path(folder).rglob('*'):
        if path.is_file():
            try:
                os.remove(str(path) + ':Zone.Identifier')
                cleared += 1
            except OSError:
                pass
    return cleared


# --- The daily task -------------------------------------------------------------------------------------------------

def task_xml(command, arguments, folder, at='09:00', description=''):
    """A Task Scheduler task: every day at `at`, as this user, catching up when the PC was off, only with a network."""
    return ('<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            '  <RegistrationInfo><Description>' + escape(description) + '</Description></RegistrationInfo>\n'
            '  <Triggers><CalendarTrigger><StartBoundary>2026-01-01T' + escape(at) + ':00</StartBoundary>'
            '<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>\n'
            '  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>\n'
            '  <Settings><StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>'
            '<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>'
            '<ExecutionTimeLimit>PT2H</ExecutionTimeLimit><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy></Settings>\n'
            '  <Actions Context="Author"><Exec><Command>' + escape(command) + '</Command><Arguments>' + escape(arguments) +
            '</Arguments><WorkingDirectory>' + escape(folder) + '</WorkingDirectory></Exec></Actions>\n'
            '</Task>\n')


def schtasks(*words):
    return subprocess.run(['schtasks.exe'] + list(words), capture_output=True, text=True, creationflags=NO_WINDOW)


def task_exists(name):
    return schtasks('/Query', '/TN', name).returncode == 0


def make_task(limit=40, at='09:00'):
    """Create (or replace) the daily task. It runs this program windowless: `daily` sends, reads and logs."""
    for old in OLD_TASK_NAMES:
        if task_exists(old):
            schtasks('/Delete', '/TN', old, '/F')
    command = program('daily', '--limit', str(int(limit)), windowless=True)
    xml = task_xml(command[0], subprocess.list2cmdline(command[1:]), str(launcher().parent), at,
                   'Sends data broker deletion letters and reads replies (' + APP_NAME + ').')
    handle, file = tempfile.mkstemp(suffix='.xml')
    try:
        with os.fdopen(handle, 'w', encoding='utf-16') as out:
            out.write(xml)
        done = schtasks('/Create', '/TN', TASK_NAME, '/XML', file, '/F')
    finally:
        os.remove(file)
    if done.returncode != 0:
        raise errors.Oops('Windows would not create the daily task: ' + (done.stderr or done.stdout).strip())


def remove_tasks():
    removed = []
    for name in (TASK_NAME,) + OLD_TASK_NAMES:
        if task_exists(name) and schtasks('/Delete', '/TN', name, '/F').returncode == 0:
            removed.append(name)
    return removed


# --- The desktop shortcut -------------------------------------------------------------------------------------------

def desktop():
    buffer = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer) == 0:  # CSIDL_DESKTOPDIRECTORY: OneDrive's too
        return Path(buffer.value)
    return Path.home() / 'Desktop'


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def make_shortcut():
    """An "Anti Data Broker" shortcut on the desktop that opens the dashboard, with no console window. Windows makes
    shortcuts only through its shell, so this one line goes to it; a command, not a script file, so no script policy
    applies."""
    where = desktop()
    for old in OLD_SHORTCUTS:
        try:
            (where / old).unlink()
        except OSError:
            pass
    command = program('dashboard', windowless=True)
    script = ('$s = (New-Object -ComObject WScript.Shell).CreateShortcut(' + ps_quote(where / SHORTCUT) + '); '
              '$s.TargetPath = ' + ps_quote(command[0]) + '; $s.Arguments = ' + ps_quote(subprocess.list2cmdline(command[1:])) + '; '
              '$s.WorkingDirectory = ' + ps_quote(launcher().parent) + '; '
              '$s.IconLocation = ' + ps_quote(Path(os.environ.get('WINDIR', 'C:\\Windows')) / 'System32' / 'shell32.dll') + " + ',21'; "
              '$s.Description = ' + ps_quote('Open the ' + APP_NAME + ' dashboard') + '; $s.Save()')
    done = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], capture_output=True, text=True,
                          creationflags=NO_WINDOW)
    if done.returncode != 0 or not (where / SHORTCUT).exists():
        raise errors.Oops('Could not put the shortcut on the desktop (' + (done.stderr or '').strip()[:200] + ').')
    return where / SHORTCUT


def remove_shortcut():
    try:
        (desktop() / SHORTCUT).unlink()
        return True
    except OSError:
        return False
