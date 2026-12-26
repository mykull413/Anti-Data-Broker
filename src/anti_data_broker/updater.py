"""Updates from the project's GitHub releases: look for a newer version, download it, check it, put it in place.

The releases live at one GitHub repository, named in data/update.json (empty: no update source, nothing is asked).
Each release carries AntiDataBroker.zip and AntiDataBroker.zip.sha256. Only the program changes: the files in app/
and the four files beside it. The data folder and the bundled Python are never touched. Nothing is sent but the
request for the release (no details of yours), and a download that does not match its checksum is thrown away."""

import hashlib
import io
import json
import os
import re
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION, clock, errors, storage

CONFIG = storage.DATA / 'update.json'
ZIP, SUM = 'AntiDataBroker.zip', 'AntiDataBroker.zip.sha256'
TOP = 'AntiDataBroker/'
BESIDE = ('Setup.cmd', 'Uninstall.cmd', 'README.txt', 'LICENSE')  # the files at the top of the folder that come with the program
MOST = 150 * 1024 * 1024  # a release zip is about 15 MB: anything near this is not ours
CHECK_EVERY = 20 * 3600  # however often the daily task runs, GitHub is asked at most about once a day


def repo():
    """owner/name of the GitHub repository releases come from, or '' when none is set."""
    try:
        found = str(json.loads(CONFIG.read_text(encoding='utf-8')).get('repo') or '').strip()
    except (OSError, ValueError, AttributeError):
        return ''
    return found if re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', found) else ''


def version(text):
    return tuple(int(part) for part in re.findall(r'\d+', str(text))[:4])


def is_on(state):
    return bool(state.get('auto_update'))


def set_auto(state, on):
    state['auto_update'] = bool(on)
    return 'Auto update: ' + ('On. The daily run installs a newer version when there is one.' if on else
                              'Off. The daily run only looks, and Status says when a newer version is out.')


def fetch(url, accept='application/octet-stream', most=MOST):
    asked = urllib.request.Request(url, headers={'User-Agent': 'anti_data_broker/' + VERSION + ' (update check)', 'Accept': accept})
    with urllib.request.urlopen(asked, timeout=60) as answer:  # nosec B310: https to GitHub only
        data = answer.read(most + 1)
    if len(data) > most:
        raise errors.Oops('The download is far larger than a release of this program. It was not used.')
    return data


def latest(fetcher=fetch):
    """The newest release: {'version', 'zip', 'sum', 'page'}. Raises Oops when there is no update source or no release."""
    where = repo()
    if not where:
        raise errors.Oops('No update source is set for this copy.')
    try:
        release = json.loads(fetcher('https://api.github.com/repos/' + where + '/releases/latest', 'application/vnd.github+json', 2 * 1024 * 1024))
    except errors.Oops:
        raise
    except Exception as problem:
        raise errors.Oops('Could not reach GitHub to look for updates: ' + (str(problem) or type(problem).__name__)[:160])
    assets = {a.get('name'): a.get('browser_download_url', '') for a in release.get('assets') or []}
    found = {'version': str(release.get('tag_name') or '').lstrip('v'), 'zip': assets.get(ZIP, ''), 'sum': assets.get(SUM, ''),
             'page': str(release.get('html_url') or '')}
    if not found['version'] or not found['zip'] or not found['sum']:
        raise errors.Oops('The latest release on GitHub is missing its program files. Nothing was changed.')
    for url in (found['zip'], found['sum']):
        if not url.startswith('https://github.com/' + where + '/releases/download/'):
            raise errors.Oops('The latest release points somewhere other than its own GitHub page. Nothing was changed.')
    return found


def check(state, fetcher=fetch):
    """Look for a newer version and remember what was found, for Status. Returns the release when it is newer, else None."""
    info = state.setdefault('update', {})
    info['checked_at'] = int(clock.now())
    try:
        found = latest(fetcher)
    except errors.Oops as problem:
        info['problem'] = str(problem)
        return None
    info.update(latest=found['version'], problem='')
    return found if version(found['version']) > version(VERSION) else None


def after_run(fetcher=fetch):
    """After a daily run, scheduled or from the dashboard: with Auto update on, install a newer version; off, only look,
    so Status can say one is out. GitHub is asked at most once every CHECK_EVERY, so a task that runs several times a day
    asks once; a check that failed is tried again on the next run. Check for updates is never held back by this.
    Returns what happened, in words, or '' when nothing was asked."""
    if not repo():
        return ''
    try:
        with storage.one_at_a_time():
            state = storage.load()
            info = state.get('update') or {}
            if not info.get('problem') and clock.now() - int(info.get('checked_at') or 0) < CHECK_EVERY:
                return ''
            if is_on(state):
                said = install(state, fetcher)
            else:
                found = check(state, fetcher)
                said = (state.get('update') or {}).get('problem') or ('Anti Data Broker ' + found['version'] + ' is out. Auto update is off: '
                                                                       'press Check for updates in the dashboard.' if found else 'Up to date.')
            storage.save(state)
        return 'Update: ' + said
    except Exception as problem:  # the run itself is done: an update that fails waits for the next one
        return 'Update: ' + (str(problem) or type(problem).__name__)[:200]


def program_folder():
    """The AntiDataBroker folder to update, or None: a copy run from its project folder (with git) updates through git."""
    top = storage.install_folder()
    if top is None or (top / '.git').exists() or not (top / 'app' / 'anti_data_broker.py').is_file():
        return None
    return top


def unpack(data, digest_text):
    """The program files of a release zip, by path inside the folder, after checking the zip against its checksum."""
    want = (digest_text.split() or [''])[0].strip().lower()
    if not re.fullmatch(r'[0-9a-f]{64}', want) or hashlib.sha256(data).hexdigest() != want:
        raise errors.Oops('The download does not match its checksum. It was thrown away and nothing was changed.')
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zipped:
        for entry in zipped.infolist():
            name = entry.filename
            if entry.is_dir() or not name.startswith(TOP):
                continue
            inside = name[len(TOP):]
            parts = inside.split('/')
            if '..' in parts or inside.startswith('/') or '\\' in inside or ':' in inside:
                raise errors.Oops('The download has a file that would land outside its folder. Nothing was changed.')
            if parts[0] == 'app' or inside in BESIDE:
                files[inside] = zipped.read(entry)
    if 'app/anti_data_broker.py' not in files or 'app/src/anti_data_broker/__init__.py' not in files:
        raise errors.Oops('The download is not a copy of this program. Nothing was changed.')
    return files


def new_version(files):
    found = re.search(r"VERSION = '([^']+)'", files['app/src/anti_data_broker/__init__.py'].decode('utf-8', 'replace'))
    return found.group(1) if found else ''


def put_in_place(top, files):
    """Write the new program over the old one, file by file (Windows lets running Python's files be replaced, not a
    folder it works in be renamed), with a copy of the old app folder to go back to if anything fails."""
    app = top / 'app'
    backup = storage.home() / 'updates' / ('app-' + VERSION)
    if backup.exists():
        shutil.rmtree(backup)
    shutil.copytree(app, backup, ignore=shutil.ignore_patterns('__pycache__'))
    try:
        for inside, data in files.items():
            target = top / inside
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and target.read_bytes() == data:
                continue
            fresh = target.with_name(target.name + '.new')
            fresh.write_bytes(data)
            os.replace(fresh, target)
        wanted = {top / inside for inside in files if inside.startswith('app/')}
        for old in list(app.rglob('*')):
            if old.is_file() and old not in wanted and '__pycache__' not in old.parts:
                old.unlink()
    except OSError as problem:
        for inside in files:
            leftover = (top / inside).with_name((top / inside).name + '.new')
            if leftover.exists():
                leftover.unlink()
        shutil.copytree(backup, app, dirs_exist_ok=True)
        raise errors.Oops('Could not put the update in place (' + str(problem) + '). The program is as it was.')
    return backup


def install(state, fetcher=fetch, top=None):
    """Look for a newer version and install it. Returns what happened, in words."""
    found = check(state, fetcher)
    if found is None:
        problem = (state.get('update') or {}).get('problem')
        return problem or 'Anti Data Broker ' + VERSION + ' is up to date.'
    top = top or program_folder()
    if top is None:
        return ('Anti Data Broker ' + found['version'] + ' is out. This copy runs from a project folder, so it is updated there, '
                'not from GitHub: ' + found['page'] + ('' if storage.windows() else '\nTo update it: git pull'))
    files = unpack(fetcher(found['zip']), fetcher(found['sum'], most=1024).decode('ascii', 'replace'))
    got = new_version(files)
    if version(got) <= version(VERSION):
        raise errors.Oops('The download is version ' + (got or 'unknown') + ', not newer than this one. Nothing was changed.')
    put_in_place(top, files)
    state['update'].update(installed=got, installed_at=int(clock.now()))
    return 'Updated Anti Data Broker from ' + VERSION + ' to ' + got + '. Your details and records were not touched.'


def code_files():
    """The program's files on disk, as (name, size, when changed)."""
    return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in Path(__file__).resolve().parent.glob('*.py'))


LOADED = code_files()  # as they were when this process started
SETTLED_FOR = 15  # seconds with no file changing: an update being copied in is left to finish


def files_changed():
    """Whether the program was put in place again since this process started, under the same version number too."""
    try:
        now = code_files()
    except OSError:  # being replaced this moment
        return False
    return bool(now) and now != LOADED and max(when for _, _, when in now) / 1e9 < time.time() - SETTLED_FOR


def running_old():
    """Whether the program on disk is newer than the one this process loaded: an update was put in place meanwhile."""
    try:
        text = (Path(__file__).resolve().parent / '__init__.py').read_text(encoding='utf-8')
    except OSError:
        return False
    found = re.search(r"VERSION = '([^']+)'", text)
    return bool(found) and found.group(1) != VERSION
