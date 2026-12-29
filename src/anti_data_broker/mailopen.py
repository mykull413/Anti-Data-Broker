"""Opening a saved email: in this computer's own mail program, or in the dashboard's reader.

The default mail program is used when there is one, and the reader when there is not. A setting in the dashboard picks
another program, or always the reader. The reader is text only: no pictures are fetched, and nothing in it can be
clicked by accident."""

import email
import email.policy
import html
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from . import clock, errors, inbound, storage, winsys

DEFAULT, READER = 'default', 'reader'
MAIL_TYPE = 'message/rfc822'
KEEP = 60  # seconds the list of programs is kept: the dashboard asks for it each time it draws
MOST = 200000  # characters of one email shown at most
HIDDEN = re.compile('[\u00ad\u034f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]')  # padding, and marks that turn text around to disguise it
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # 0 on Linux
_seen = {}


# --- Linux: programs are .desktop files --------------------------------------------------------------------------------

def desktop_files():
    """The programs that say they open saved emails, as {id: (name, command)}. Your own folder goes before the system's."""
    home = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    found = {}
    for place in [home, *(os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')]:
        for path in sorted(Path(place, 'applications').glob('*.desktop')) if place else ():
            try:
                entry = path.read_text(encoding='utf-8', errors='replace').split('[Desktop Entry]', 1)[1].split('\n[', 1)[0]
            except (OSError, IndexError):
                continue
            said = dict(reversed([line.split('=', 1) for line in entry.splitlines() if '=' in line and not line.startswith('#')]))
            said = {key.strip(): value.strip() for key, value in said.items()}
            if MAIL_TYPE in said.get('MimeType', '').split(';') and said.get('Exec') and said.get('Hidden') != 'true':
                found.setdefault(path.name, (said.get('Name') or path.stem, said['Exec']))
    return found


def linux_default():
    if not shutil.which('xdg-mime'):
        return ''
    try:
        return subprocess.run(['xdg-mime', 'query', 'default', MAIL_TYPE], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def command_line(line, path):
    """A .desktop file's Exec line, with the email's file where it asks for one."""
    out, put = [], False
    for word in shlex.split(line):
        if word in ('%f', '%F', '%u', '%U'):
            out.append(str(path) if word in ('%f', '%F') else Path(path).resolve().as_uri())
            put = True
        elif not re.fullmatch('%[a-zA-Z]', word):
            out.append(word.replace('%%', '%'))
    return out if put else out + [str(path)]


# --- Any computer --------------------------------------------------------------------------------------------------------

def programs():
    """(the default mail program's id or '', {id: name} of every one found)."""
    if _seen and clock.now() - _seen['at'] < KEEP:
        return _seen['found']
    first, names = '', {}
    try:
        if storage.windows():
            first, names = winsys.mail_programs()
        elif os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'):  # with no screen there is nothing to open it on
            names, first = {ident: name for ident, (name, _) in desktop_files().items()}, linux_default()
    except (AttributeError, ImportError, OSError):  # not known here: the reader does it
        pass
    found = (first if first in names else '', names)
    _seen.update(at=clock.now(), found=found)
    return found


def chosen(state):
    """What you picked: 'default', 'reader' or a program's id. One that is no longer installed counts as 'default'."""
    pick = state.get('open_mail') or DEFAULT
    return pick if pick in (DEFAULT, READER) or pick in programs()[1] else DEFAULT


def choices():
    """What the setting offers, as (id, words)."""
    first, names = programs()
    return [(DEFAULT, 'My default mail program (' + (names[first] if first else 'none found: uses the built-in reader') + ')'), (READER, 'The built-in reader'),
            *sorted(((ident, name) for ident, name in names.items() if ident != first), key=lambda item: item[1].lower())]


def choose(state, pick):
    if pick not in dict(choices()):
        raise errors.Oops('No such mail program on this computer. Pick one of: ' + ', '.join(ident for ident, _ in choices()) + '.')
    state['open_mail'] = pick
    storage.save(state)


def program_now(state):
    """The program an email opens in, or '' for the reader."""
    pick, first = chosen(state), programs()[0]
    return first if pick == DEFAULT else '' if pick == READER else pick


def start(path, ident):
    if storage.windows():
        winsys.open_in_front(path, ident)
    else:
        subprocess.Popen(command_line(desktop_files()[ident][1], path), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, creationflags=NO_WINDOW)


def open_file(state, path, in_program=False):
    """Open a saved email. Returns {'output': words, 'mail': the email} when the dashboard's reader is to show it, else
    {'output': words}. `in_program`: the reader's own button, which wants the mail program whatever the setting says."""
    first, names = programs()
    ident = program_now(state) or (first or next(iter(names), '') if in_program else '')
    if ident and path.suffix == '.eml':  # a reply you pasted is text, which a mail program does not open
        try:
            start(path, ident)
            return {'output': 'Opened ' + path.name + ' in ' + names[ident] + '.'}
        except (AttributeError, KeyError, OSError, ValueError) as problem:
            return {'output': names.get(ident, 'Your mail program') + ' could not open it (' + str(problem)[:120] + '), so it is shown here.', 'mail': read(path)}
    return {'output': 'Opened ' + path.name + '.', 'mail': {**read(path), 'program': names.get(first or next(iter(names), ''), '') if path.suffix == '.eml' else ''}}


def tidy(text):
    text = HIDDEN.sub('', str(text)).replace('\r\n', '\n').replace('\xa0', ' ')
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(re.sub(r'[ \t]{2,}', ' ', line).strip() for line in text.split('\n'))).strip()


def links_shown(page):
    """An HTML mail with each link's address written out after its words, so you see where it really goes."""
    def shown(found):
        address = html.unescape(found.group(1)).strip()
        words = ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', found.group(2))).split())
        return found.group(2) if address in words or not re.match(r'(?i)https?:', address) else found.group(2) + ' (' + html.escape(address) + ') '
    return re.sub(r'(?is)<a\b[^>]*?\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', shown, page)


def read(path):
    """A saved email as plain text for the reader: who, when, what, and the names of the files that came with it."""
    raw = path.read_bytes()
    if path.suffix != '.eml':
        return {'subject': path.name, 'from': '', 'to': '', 'date': '', 'text': tidy(raw.decode('utf-8', 'replace'))[:MOST], 'files': [], 'program': ''}
    message = email.message_from_bytes(raw, policy=email.policy.default)

    def head(name):
        try:
            return ' '.join(HIDDEN.sub('', str(message[name] or '')).split())[:1000]
        except (LookupError, ValueError, TypeError, AttributeError):  # a header no rule can read
            return ''
    text = ''
    for kind in ('plain', 'html'):  # some send an empty plain text beside the real one
        try:
            part = message.get_body((kind,))
            words = str(part.get_content()) if part else ''
        except (LookupError, ValueError, TypeError, AttributeError):
            continue
        text = tidy(inbound.html_text(links_shown(words)) if kind == 'html' or inbound.MARKUP.search(words) else words)
        if text:
            break
    try:
        files = [' '.join(HIDDEN.sub('', str(part.get_filename() or 'a file with no name')).split())[:200] for part in message.iter_attachments()]
    except (LookupError, ValueError, TypeError, AttributeError):
        files = []
    at = inbound.came_at(message)  # shown in your own time, as the rest of the dashboard
    return {'subject': head('Subject') or '(no subject)', 'from': head('From'), 'to': head('To'), 'date': time.strftime('%Y-%m-%d %H:%M', time.localtime(at)) if at else head('Date'), 'files': files, 'program': '',
            'text': (text[:MOST] + ('\n\n(The rest is too long to show here.)' if len(text) > MOST else '')) or '(This email has no text.)'}
