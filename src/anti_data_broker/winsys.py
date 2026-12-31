"""The Windows side, in plain Python: the saved app password, the daily task, the desktop shortcut, and the checks on
where the program folder sits. It runs on the Python inside the program folder, so nothing here needs PowerShell
scripts (which school and work PCs often block) or anything installed.
Linux shares the saved passwords, kept in private files there, and the daily run, which cron.py sets."""

import ctypes
import getpass
import itertools
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from xml.sax.saxutils import escape

from . import cron, errors, storage

APP_NAME = 'Anti Data Broker'
TASK_NAME = APP_NAME + ' (daily)'  # what a task was called up to 1.5.1; one made then keeps it. New ones: task_names()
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
    return storage.home() / (storage.SECRET_NAME if storage.windows() else 'app' + storage.secret_ending())


def read_secret(file):
    """A saved password, or None when there is none (or it cannot be read on this account)."""
    if not file.is_file():
        return None
    try:
        if not storage.windows():
            return file.read_text(encoding='utf-8').rstrip('\n') or None
        if os.name != 'nt':
            return None
        return unprotect(file.read_text(encoding='ascii')) or None
    except (OSError, ValueError):
        return None


def without_gaps(text):
    """A password as it is typed in: app passwords are shown as four groups of four letters, and the spaces between those are not
    part of them. A space anywhere else is kept: a mail server of your own may have such a password."""
    parts = str(text).split()
    return ''.join(parts) if len(parts) == 4 and all(len(part) == 4 and part.isalnum() for part in parts) else str(text).strip()


def save_secret(file, text):
    """Encrypted on Windows. Linux has nothing of the kind that also works for cron on a computer without a screen, and a
    key kept beside the password would hide nothing: there it is a file that only your own account can open."""
    if not storage.windows():
        new = file.with_name(file.name + '.new')
        new.unlink(missing_ok=True)
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as out:  # private before anything is in it
            out.write(without_gaps(text) + '\n')
        os.replace(new, file)
        return
    file.write_text(protect(without_gaps(text)), encoding='ascii')
    storage.only_you(file, 0o600)


def read_password():
    """The saved app password for the requests mailbox, or None."""
    return read_secret(secret_file())


def save_password(text):
    save_secret(secret_file(), text)


LOADED = None  # the saved password this process put in its environment, if it did


def set_outside():
    """The app password set in the environment by you (on Linux: from your settings file), not by this program, or None."""
    given = os.environ.get('FDB_SMTP_PASS')
    return given if given and given != LOADED else None


def for_another_address(state=None):
    """Whether the saved password is that of the address your letters went out from before. It must not go to the mail
    server of the one that sends now."""
    from . import mailboxes  # mailboxes imports this module
    try:
        state = storage.load() if state is None else state
    except Exception:  # records that cannot be read: nothing can be sent either
        return True
    main = mailboxes.main_address(state)
    return state.get('password_for', main) != main


def with_saved_password(state=None):
    """Put the saved app password in this process's environment, for the commands that send and read mail. Called again
    it takes up one saved since (the dashboard stays open while you change it). One you set yourself is left alone."""
    global LOADED
    if os.environ.get('FDB_SMTP_PASS') and os.environ['FDB_SMTP_PASS'] != LOADED:
        return
    LOADED = None if for_another_address(state) else read_password()
    if LOADED:
        os.environ['FDB_SMTP_PASS'] = LOADED
    else:
        os.environ.pop('FDB_SMTP_PASS', None)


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

MOST_TIMES = 6  # how many times a day the task may run


def task_xml(command, arguments, folder, times=('09:00',), description='', on=True):
    """A Task Scheduler task: every day at each of `times`, as this user, catching up when the PC was off, only with a network. Switched off, it keeps its
    times and Windows does not start it."""
    return ('<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            '  <RegistrationInfo><Description>' + escape(description) + '</Description></RegistrationInfo>\n'
            '  <Triggers>' + ''.join('<CalendarTrigger><StartBoundary>2026-01-01T' + escape(at) + ':00</StartBoundary>'
            '<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>' for at in times) + '</Triggers>\n'
            '  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>\n'
            '  <Settings><StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>'
            '<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>'
            '<ExecutionTimeLimit>PT2H</ExecutionTimeLimit><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>'
            '<Enabled>' + ('true' if on else 'false') + '</Enabled></Settings>\n'
            '  <Actions Context="Author"><Exec><Command>' + escape(command) + '</Command><Arguments>' + escape(arguments) +
            '</Arguments><WorkingDirectory>' + escape(folder) + '</WorkingDirectory></Exec></Actions>\n'
            '</Task>\n')


def schtasks(*words):
    return subprocess.run(['schtasks.exe'] + list(words), capture_output=True, text=True, errors='replace', creationflags=NO_WINDOW)


def folder_label():
    """The program folder's own name ("AntiDataBroker", "AntiDataBroker (1)"), to tell copies apart."""
    top = storage.install_folder() or launcher().parent
    return top.name


def ours(text, folder=None):
    """True when a task's or shortcut's command line points into this program folder. Each extracted copy of the
    folder is one person's, so two copies on one PC each keep their own task and shortcut."""
    folder = str(folder or storage.install_folder() or launcher().parent).replace('/', '\\').rstrip('\\').lower()
    folder, text = as_listed(folder), as_listed(str(text).replace('/', '\\').lower())
    return any(folder + end in text for end in ('\\', '"'))


def as_listed(text):
    """A name or folder with each run of letters outside plain English as one "?": schtasks writes those in another code
    page than it is read in, so "Jos\xe9" comes back as something else."""
    return re.sub(r'[^ -~]+', '?', str(text))


def user_label():
    """The Windows user's name, without what a task's name may not hold."""
    try:
        name = getpass.getuser()
    except (ImportError, KeyError, OSError):
        name = ''
    return ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', ' ', name).split()) or 'user'


def task_names():
    """What this copy's task may be called, best first: "Anti Data Broker (daily, Sam)", then with the folder's name for a
    second copy of the same user, then numbered. All users of a PC share one list of names, and Windows does not show you
    the tasks of the others, so the name says whose it is."""
    yield APP_NAME + ' (daily, ' + user_label() + ')'
    yield APP_NAME + ' (daily, ' + user_label() + ', ' + folder_label() + ')'
    for number in itertools.count(2):
        yield APP_NAME + ' (daily, ' + user_label() + ', ' + folder_label() + ' ' + str(number) + ')'


def app_tasks():
    """The names of this program's tasks that Windows shows this user (any copy's, and the ones from before the rename)."""
    real = {as_listed(name): name for name in itertools.islice(task_names(), 9)}
    listed = schtasks('/Query', '/FO', 'CSV', '/NH')
    names = []
    for line in (listed.stdout or '').splitlines():
        name = line.split('","', 1)[0].strip('"').lstrip('\\')
        if name.startswith(APP_NAME) or name in OLD_TASK_NAMES:
            names.append(real.get(as_listed(name), name))
    return names


def my_tasks():
    return [name for name in app_tasks() if ours(schtasks('/Query', '/TN', name, '/XML').stdout or '')]


def task_name_for():
    """This copy's task name: the one it already has, else the first that is free (a second copy on the same PC must not
    replace the first one's task)."""
    mine = [name for name in my_tasks() if name not in OLD_TASK_NAMES]
    if mine:
        return mine[0]
    taken = set(app_tasks())
    return next(name for name in task_names() if name not in taken)


def make_task(limit=40, times=('09:00',), on=True):
    """Create (or replace) this copy's daily task. It runs this program windowless: `daily` sends, reads and logs.
    Returns the task's name."""
    if not storage.windows():
        return cron.make(limit, times, on)
    name = task_name_for()
    for old in my_tasks():
        if old in OLD_TASK_NAMES:  # this folder's task from before the rename
            schtasks('/Delete', '/TN', old, '/F')
    command = program('daily', '--limit', str(int(limit)), windowless=True)
    xml = task_xml(command[0], subprocess.list2cmdline(command[1:]), str(launcher().parent), times,
                   'Sends data broker deletion letters and reads replies (' + APP_NAME + ', ' + folder_label() + ').', on)
    handle, file = tempfile.mkstemp(suffix='.xml')
    try:
        with os.fdopen(handle, 'w', encoding='utf-16') as out:
            out.write(xml)
        done = schtasks('/Create', '/TN', name, '/XML', file, '/F')
    finally:
        os.remove(file)
    if done.returncode != 0:
        raise errors.Oops('Windows would not create the daily task: ' + (done.stderr or done.stdout).strip())
    return name


def daily_run():
    """When this copy's daily task starts, how many new letters each run writes, and whether it is switched on:
    {'times': ['09:00'], 'limit': 40, 'on': True}. None without one."""
    if not storage.windows():
        return cron.daily_run()
    for name in my_tasks() if os.name == 'nt' else []:
        xml = schtasks('/Query', '/TN', name, '/XML').stdout or ''
        times, limit = sorted(set(re.findall(r'<StartBoundary>[^<T]*T(\d\d:\d\d)', xml))), re.search(r'--limit (\d+)', xml)
        if times:
            off = re.search(r'<Settings>(?:(?!</Settings>).)*<Enabled>\s*false', xml, re.S | re.I)
            return {'times': times, 'limit': int(limit.group(1)) if limit else 40, 'on': not off}
    return None


def remove_tasks():
    """Remove this copy's tasks only: another copy's task on the same PC stays."""
    removed = []
    for name in my_tasks():
        if schtasks('/Delete', '/TN', name, '/F').returncode == 0:
            removed.append(name)
    return removed


# --- The desktop shortcut -------------------------------------------------------------------------------------------

PROGRAM_FILE, PROGRAM_NAME, FILE_KIND = 2, 4, 20  # what Windows is asked about a kind of file


def opens(kind, what):
    """What Windows says about the program for a kind of file (".eml", or its name in the registry, "ThunderbirdEML"), or ''."""
    text, size = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
    failed = ctypes.WinDLL('shlwapi').AssocQueryStringW(0x400, what, ctypes.c_wchar_p(kind), None, text, ctypes.byref(size))  # 0x400: an unknown kind has none
    return '' if failed else text.value


def mail_programs():
    """(the kind of file .eml is now or '', {kind: name} of every mail program that opens saved emails)."""
    import winreg

    def values(root, path):
        try:
            with winreg.OpenKey(root, path) as key:
                return [winreg.EnumValue(key, n)[:2] for n in range(winreg.QueryInfoKey(key)[1])]
        except OSError:
            return []

    def folders(root, path):
        try:
            with winreg.OpenKey(root, path) as key:
                return [winreg.EnumKey(key, n) for n in range(winreg.QueryInfoKey(key)[0])]
        except OSError:
            return []
    first = opens('.eml', FILE_KIND)
    kinds = [first, *(name for name, _ in values(winreg.HKEY_CLASSES_ROOT, r'.eml\OpenWithProgids'))]
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for mail in folders(root, r'Software\Clients\Mail'):
            kinds += [kind for ending, kind in values(root, 'Software\\Clients\\Mail\\' + mail + r'\Capabilities\FileAssociations') if ending.lower() == '.eml']
    names = {}
    for kind in kinds:
        name = opens(kind, PROGRAM_NAME) if kind else ''
        if name and (kind == first or name not in names.values()):
            names[kind] = name
    return (first if first in names else ''), names


class ShellExecute(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('mask', ctypes.c_ulong), ('window', ctypes.c_void_p), ('verb', ctypes.c_wchar_p), ('file', ctypes.c_wchar_p),
                ('parameters', ctypes.c_wchar_p), ('folder', ctypes.c_wchar_p), ('show', ctypes.c_int), ('instance', ctypes.c_void_p), ('id_list', ctypes.c_void_p),
                ('kind', ctypes.c_wchar_p), ('kind_key', ctypes.c_void_p), ('hot_key', ctypes.c_uint32), ('icon', ctypes.c_void_p), ('process', ctypes.c_void_p)]


def open_as(path, kind):
    """Open a file as a double-click would if it were of this kind: in that kind's program, whichever is the default."""
    asked = ShellExecute(mask=0x1 | 0x100 | 0x400, file=os.path.abspath(path), show=1, kind=kind)  # by kind; waits until it is handed over; no error box
    asked.size = ctypes.sizeof(asked)
    if not ctypes.WinDLL('shell32', use_last_error=True).ShellExecuteExW(ctypes.byref(asked)):
        raise ctypes.WinError(ctypes.get_last_error())


def windows_of(program_file):
    """The windows a program has open now, as a set. One minimized to the tray has none."""
    user, kernel = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32')  # copies of our own, so the types set here touch nobody else's
    found = set()
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    user.IsWindowVisible.argtypes = user.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]

    def look(window, _):
        if user.IsWindowVisible(window) and user.GetWindowTextLengthW(window):
            process = ctypes.c_uint32()
            user.GetWindowThreadProcessId(window, ctypes.byref(process))
            handle = kernel.OpenProcess(0x1000, False, process.value)  # 0x1000: only to ask its name
            if handle:
                name, length = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
                if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length)) and os.path.normcase(name.value) == os.path.normcase(program_file):
                    found.add(window)
                kernel.CloseHandle(handle)
        return True

    user.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(look), None)
    return found


def bring_forward(window):
    """Put a window on top of the others. Windows keeps a program in the background, as the dashboard is, from handing
    over the keyboard, but lets it mark a window "always on top": marked and unmarked at once, it stays in front."""
    user = ctypes.WinDLL('user32')
    user.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_uint]
    user.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    for place in (-1, -2):  # always on top, and no longer
        user.SetWindowPos(window, place, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # neither moved nor resized
    user.SetForegroundWindow(window)  # the keyboard too, where Windows allows it


def open_in_front(path, kind, wait=15):
    """Open a file in the program for this kind of file (see mail_programs), and bring the window it opens in front of your browser."""
    try:
        opener = opens(kind, PROGRAM_FILE)
        before = windows_of(opener) if opener else None
    except (AttributeError, OSError):
        before = None
    open_as(path, kind)

    def watch():
        until = time.monotonic() + wait  # a mail program that was closed takes a while to start
        try:
            while time.monotonic() < until:
                new = windows_of(opener) - before
                if new:
                    return [bring_forward(window) for window in new]
                time.sleep(0.15)
        except (AttributeError, OSError):
            pass  # it did open, only not in front
        return []

    if before is not None:
        threading.Thread(target=watch, daemon=True).start()


def desktop():
    buffer = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer) == 0:  # CSIDL_DESKTOPDIRECTORY: OneDrive's too
        return Path(buffer.value)
    return Path.home() / 'Desktop'


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def shortcut_points_here(path):
    """A shortcut file keeps its target and arguments as UTF-16 text: enough to see whether it opens this copy."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return False
    return ours(raw.decode('utf-16-le', errors='ignore')) or ours(raw.decode('latin-1'))


def shortcut_name():
    """This copy's shortcut: "Anti Data Broker.lnk", or with the folder's name added when another copy has that one."""
    plain = desktop() / SHORTCUT
    if not plain.exists() or shortcut_points_here(plain):
        return SHORTCUT
    return APP_NAME + ' (' + folder_label() + ').lnk'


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
    name = shortcut_name()
    command = program('dashboard', windowless=True)
    script = ('$s = (New-Object -ComObject WScript.Shell).CreateShortcut(' + ps_quote(where / name) + '); '
              '$s.TargetPath = ' + ps_quote(command[0]) + '; $s.Arguments = ' + ps_quote(subprocess.list2cmdline(command[1:])) + '; '
              '$s.WorkingDirectory = ' + ps_quote(launcher().parent) + '; '
              '$s.IconLocation = ' + ps_quote(Path(os.environ.get('WINDIR', 'C:\\Windows')) / 'System32' / 'shell32.dll') + " + ',21'; "
              '$s.Description = ' + ps_quote('Open the ' + APP_NAME + ' dashboard') + '; $s.Save()')
    done = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], capture_output=True, text=True,
                          creationflags=NO_WINDOW)
    if done.returncode != 0 or not (where / name).exists():
        raise errors.Oops('Could not put the shortcut on the desktop (' + (done.stderr or '').strip()[:200] + ').')
    return where / name


def remove_shortcut():
    """Remove this copy's shortcuts only: another copy's stays."""
    removed = False
    for path in desktop().glob(APP_NAME + '*.lnk'):
        if shortcut_points_here(path):
            try:
                path.unlink()
                removed = True
            except OSError:
                pass
    return removed
