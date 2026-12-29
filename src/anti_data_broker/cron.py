"""The daily run on Linux: this copy's lines in your crontab. Setup adds them and the dashboard changes them, the way
winsys does with Windows' Task Scheduler. Every other line in the crontab stays exactly as it is."""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from . import errors, storage

OFF = '#off# '  # in front of a line that is switched off: cron skips it, and its time is kept
LINE = re.compile(r'(?P<off>#off# )?\s*(?P<minute>\d{1,2})\s+(?P<hour>\d{1,2})\s+\*\s+\*\s+\*\s')
NOT_THERE = 'This computer has no cron, which starts the daily run. On Debian or Ubuntu: sudo apt install cron   Then run setup again.'


def folder():
    return Path(__file__).resolve().parent.parent.parent


def crontab(*words, given=None):
    try:
        return subprocess.run(['crontab', *words], input=given, stdin=subprocess.DEVNULL if given is None else None, capture_output=True, text=True, timeout=20,
                              env=dict(os.environ, LC_ALL='C'), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        raise errors.Oops(NOT_THERE) from None


def lines():
    """Your crontab as it is. When it cannot be read it is never written over."""
    done = crontab('-l')
    if done.returncode == 0:
        return done.stdout.splitlines()
    if re.search(r'no crontab|no such file', done.stderr or '', re.I):
        return []
    raise errors.Oops('Your crontab could not be read: ' + (done.stderr or done.stdout or 'no reason given').strip()[:200])


def ours(line):
    """Whether a line starts this copy's daily run: one made here, or typed by hand from the guide."""
    if line.lstrip().startswith('#') and not line.startswith(OFF):
        return False
    home = str(Path.home())
    text = re.sub(r'\$\{?HOME\b\}?|(?<![\w/])~(?=/)', lambda _: home, line.replace('\\%', '%'))
    return bool(re.search(r'anti_data_broker\.py[\'"]?\s+daily\b', text) and re.search(re.escape(str(folder())) + r'(?=[/\'"\s;&]|$)', text))


def command(limit):
    """What cron runs. The settings file is read when there is one, so what is set there counts in the daily run too."""
    settings, kept = shlex.quote(str(storage.home() / 'settings')), os.environ.get('FDB_HOME')
    text = ('cd ' + shlex.quote(str(folder())) + ' && { ' + ('export FDB_HOME=' + shlex.quote(str(storage.home())) + '; ' if kept else '')
            + 'if [ -f ' + settings + ' ]; then . ' + settings + '; fi; ' + shlex.quote(sys.executable) + ' anti_data_broker.py daily --limit '
            + str(int(limit)) + '; } >/dev/null 2>&1')
    return text.replace('%', '\\%')  # cron ends the command at a bare one


def write(kept):
    done = crontab('-', given=''.join(line + '\n' for line in kept))
    if done.returncode != 0:
        raise errors.Oops('The daily run could not be saved in your crontab: ' + (done.stderr or done.stdout or 'no reason given').strip()[:200])


def make(limit=40, times=('09:00',), on=True):
    """Set this copy's daily run, in place of the lines it had."""
    others = [line for line in lines() if not ours(line)]
    write(others + [('' if on else OFF) + str(int(at[3:])) + ' ' + str(int(at[:2])) + ' * * * ' + command(limit) for at in sorted(times)])


def daily_run():
    """{'times': ['09:00'], 'limit': 40, 'on': True}, as winsys.daily_run. None without one, or when nothing can tell."""
    try:
        mine = [line for line in lines() if ours(line)]
    except errors.Oops:
        return None
    found = [(line, LINE.match(line)) for line in mine]
    found = [(line, match) for line, match in found if match and int(match['hour']) < 24 and int(match['minute']) < 60]
    if not found:
        return None
    limit = re.search(r'--limit[ =](\d+)', found[0][0])
    return {'times': sorted({'%02d:%02d' % (int(match['hour']), int(match['minute'])) for _, match in found}),
            'limit': int(limit.group(1)) if limit else 40, 'on': any(not match['off'] for _, match in found)}


def remove():
    """Take this copy's lines out. Returns whether there were any."""
    try:
        now = lines()
    except errors.Oops:
        return False
    others = [line for line in now if not ours(line)]
    if len(others) == len(now):
        return False
    write(others)
    return True


def running(proc=Path('/proc')):
    """Whether cron itself is at work. True when this system does not say."""
    names = []
    for file in proc.glob('[0-9]*/comm'):
        try:
            names.append(file.read_text(encoding='utf-8', errors='replace').strip())
        except OSError:  # it ended meanwhile
            pass
    return not names or any(name in ('cron', 'crond', 'fcron', 'anacron', 'busybox') for name in names)
