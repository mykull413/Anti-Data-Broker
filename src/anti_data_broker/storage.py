"""Where the tool keeps your things: one state file and an outbox folder in your home, and the lists shipped with it."""

import contextlib
import errno
import json
import os
import shutil
import time
from pathlib import Path

from . import errors, pages


# The lists shipped with the tool: brokers.json, more_brokers.json, platforms.json and learned.json.
DATA = Path(__file__).resolve().parent / 'data'


def only_you(path, mode):
    """Your name, email and city are in these files. On a computer you share, other accounts get no way in."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def windows():
    """Whether this is Windows. Elsewhere (Linux, experimental) there is no Setup.cmd or Thunderbird add-on, a saved
    password is not encrypted (see winsys.save_secret) and cron starts the daily run (cron.py). See linux/README.md."""
    return os.name == 'nt'


def secret_ending():
    """The end of the name of a file with a saved password: each system passes over the other's, which it cannot use."""
    return '.dpapi' if windows() else '.password'


MARKER = 'Setup.cmd'  # the file at the top of an Anti Data Broker folder; the data folder sits beside it


def install_folder(start=None):
    """The AntiDataBroker folder this copy runs from: the nearest folder above the code that holds Setup.cmd. None for
    a copy without it, which keeps its data in the user's home folder instead."""
    for folder in Path(start or __file__).resolve().parents:
        if (folder / MARKER).is_file():
            return folder
    return None


def default_home():
    """Everything the tool saves lives in one folder: `data` inside the install folder, so the whole program and its
    records move, back up and delete together, and each extracted copy is one person's."""
    top = install_folder()
    return top / 'data' if top else Path.home() / '.anti_data_broker'


# Where versions before the move to the install folder kept everything, and the Windows app password.
LEGACY_HOME = Path.home() / '.fuck_data_brokers'
LEGACY_SECRET = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'fuck_data_brokers' / 'app-password.dpapi'
SECRET_NAME = 'app-password.dpapi'


def home():
    path, ours = Path(os.environ.get('FDB_HOME') or default_home()), not os.environ.get('FDB_HOME')
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
        ours = True
    if ours:  # a folder FDB_HOME names that was already there is yours to arrange; what the tool puts in it is closed below
        only_you(path, 0o700)
    return path


HELD_WAIT = 10  # seconds a file that something else has open is tried again


def patiently(action):
    """Do something to a file, trying again while Windows refuses it (PermissionError). It refuses to replace a file that
    anything else has open, even only to read it: the dashboard, the Thunderbird bridge, a virus scanner or a backup. A
    save given up at once could forget a letter that just went out, and it would go out twice."""
    until, pause = time.monotonic() + HELD_WAIT, 0.02
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= until:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.5)


def load():
    """Your state, as the last run left it. A file that is there but cannot be read is never treated as a fresh start:
    that would forget every letter that went out, and write them all again."""
    file = home() / 'state.json'
    if not file.exists():
        return {'profile': None, 'brokers': {}, 'requests': {}}
    try:
        state = json.loads(patiently(lambda: file.read_text(encoding='utf-8')))
    except ValueError:
        state = None
    if not isinstance(state, dict):
        state = damaged(file, file.with_suffix('.bak'))
    for key, empty in (('profile', None), ('brokers', {}), ('requests', {})):
        state.setdefault(key, empty)
    return state


def damaged(file, backup):
    """state.json is there and is not a state: cut short, emptied, or overwritten by something else. `backup` is the copy
    of the state as it was one save earlier, if a save has been made since this version was installed (check
    backup.exists()). Return the state to carry on with, or raise errors.Oops with what the person should do."""
    # Stop and tell. The earlier copy is one save behind: carrying on from it unasked could forget a letter that was
    # already sent and send it again. So nothing is changed here, and the person decides.
    said = 'Your record of what was sent cannot be read: ' + str(file) + ' is damaged. Nothing was changed and nothing was sent.\n'
    if backup.exists():
        raise errors.Oops(said + 'A copy from one step earlier is next to it: ' + str(backup) + '. To go back to it, keep the damaged file under another name, '
                          'then copy ' + backup.name + ' to ' + file.name + '. The copy may be missing your last step, so look at "status" before you send anything.')
    raise errors.Oops(said + 'There is no earlier copy. To start again, move that file somewhere else (keep it: it may still be readable by eye) and run "setup".')


def save(state):
    file = home() / 'state.json'
    temp = file.with_suffix('.tmp')
    patiently(lambda: temp.touch(mode=0o600))  # closed before anything is in it, not after
    only_you(temp, 0o600)
    text = json.dumps(state, indent=1, ensure_ascii=False)
    patiently(lambda: temp.write_text(text, encoding='utf-8'))
    if file.exists():  # the state as it was before this save: the way back if this file is ever damaged
        backup = file.with_suffix('.bak')
        patiently(lambda: backup.touch(mode=0o600))
        only_you(backup, 0o600)
        patiently(lambda: shutil.copyfile(file, backup))
    patiently(lambda: os.replace(temp, file))
    pages.refresh_pages(state)


LOCK_WAIT = 10  # seconds a run waits for another to finish before it says so and stops
held = 0


BUSY = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}  # what a system says when another run holds the lock


def take(handle):
    """True when this run may go ahead, False when another run holds the lock. A system or a folder that has no such
    locks (some network drives) is as it always was: the run goes ahead."""
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass
    except OSError as problem:
        return problem.errno not in BUSY
    return True


@contextlib.contextmanager
def one_at_a_time(wait=None):
    """From reading the state to saving it, one run at a time. Two at once (a scheduled "auto" while you "send") would
    each save what it read, and the later save would forget what the earlier one recorded: a letter that went out
    would be a draft again, and would go out twice. The system holds the lock and lets go of it when the run ends,
    however it ends, so a run that crashed never blocks the next."""
    global held
    if held:  # this run already has it
        yield
        return
    try:
        handle = open(home() / 'state.lock', 'a+')
    except OSError:  # a folder that takes no new file: no lock, as before, and the save says what is wrong
        handle = None
    try:
        until = time.monotonic() + (LOCK_WAIT if wait is None else wait)
        while handle and not take(handle):
            if time.monotonic() >= until:
                raise errors.Oops('Another run of this tool is still working (a scheduled "auto", or a window you left open in the middle of something). '
                                  'Nothing was changed. Try again when it has finished.')
            time.sleep(0.2)
        held += 1
        try:
            yield
        finally:
            held -= 1
    finally:
        if handle:
            handle.close()  # closing the file lets go of the lock


LOG_LIMIT = 1024 * 1024  # bytes: a log that has grown to this starts afresh


def log_file(name):
    """A log that is added to for as long as the tool is used. When it is full it is kept as name.old.log, in place of the
    one before, and a new one starts: the two together never take much more than twice LOG_LIMIT."""
    folder = home() / 'logs'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    try:
        if path.stat().st_size >= LOG_LIMIT:
            os.replace(path, path.with_suffix('.old.log'))
    except OSError:  # there is none yet, or another run has it open: it is added to as it is, and changed over next time
        pass
    return path


def daily_log():
    """Today's log of the daily run: the scheduled one, and Run daily task now on the dashboard."""
    folder = home() / 'logs'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / ('auto-' + time.strftime('%Y-%m-%d') + '.log')


def outbox(name):
    folder = home() / 'outbox'
    folder.mkdir(exist_ok=True)
    only_you(folder, 0o700)
    return folder / name
