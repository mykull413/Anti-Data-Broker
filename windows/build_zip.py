"""Make AntiDataBroker.zip, the folder you hand out:

    AntiDataBroker/
      Setup.cmd       double-click to set up
      Uninstall.cmd   double-click to undo the setup (asks first)
      README.txt
      LICENSE
      app/            the program: anti_data_broker.py and src/anti_data_broker
      python/         Python's official Windows embeddable package: nothing to install

Run from the project folder:   py windows\\build_zip.py
It writes build\\AntiDataBroker.zip.

To update the copy installed on this PC with what is in this folder now:   py windows\\build_zip.py --install
It builds the zip, then swaps the new program into the installed copy (found through its daily task; or name the
folder: --install "C:\\path\\AntiDataBroker"). Your data folder is never touched. It stops the dashboard first, waits
for a daily run that is under way, checks the new copy starts, and puts the old one back if it does not.

Only files git tracks go in (as they are in this folder now), so your data folder, logs and saved password, which
git never tracks, can never end up in the zip. As a second check it looks for the details in your own profile (name,
email addresses, town) in every file of the zip and stops if it finds one. The Python download is checked against
the SHA-256 python.org publishes, and kept in build\\cache for the next build."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import time
import zipfile
from pathlib import Path

PYTHON_VERSION = '3.14.11'
PYTHON_URL = 'https://www.python.org/ftp/python/' + PYTHON_VERSION + '/python-' + PYTHON_VERSION + '-embed-amd64.zip'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'  # from python.org's release page

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
TOP = 'AntiDataBroker'

# What goes in, from the repository (path in git, path in the zip). Folders take everything git has under them.
PICK = [('Setup.cmd', 'Setup.cmd'), ('Uninstall.cmd', 'Uninstall.cmd'), ('windows/README.md', 'README.txt'), ('LICENSE', 'LICENSE'),
        ('anti_data_broker.py', 'app/anti_data_broker.py'), ('src/anti_data_broker/', 'app/src/anti_data_broker/')]
CRLF = ('.cmd', '.txt')  # cmd.exe misreads labels in a batch file with bare LF line ends; Notepad prefers CRLF too
NEVER = ('state.json', '.dpapi', '.password', '.eml', '.lock', 'send.html', 'forms.html', 'dashboard.json')


def git(*words):
    return subprocess.run(['git'] + list(words), cwd=ROOT, capture_output=True, check=True).stdout


def committed_files():
    """(path in the zip, bytes) for every picked file git tracks, and new ones not committed yet that git does not
    ignore: a new module left out would stop the program from starting."""
    listed = (git('ls-files', '-z') + git('ls-files', '--others', '--exclude-standard', '-z')).decode('utf-8').split('\0')
    out = []
    for source, target in PICK:
        names = [name for name in listed if name == source or (source.endswith('/') and name.startswith(source))]
        if not names:
            sys.exit('Not in git: ' + source)
        for name in names:
            if '__pycache__' in name:
                continue
            if not (ROOT / name).is_file():
                continue  # deleted here, not yet in a commit
            data = (ROOT / name).read_bytes()
            path = target + name[len(source):] if source.endswith('/') else target
            if path.endswith(CRLF):
                data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
            out.append((path, data))
    return out


def python_package():
    """Python's embeddable package, downloaded once, checked against its published SHA-256."""
    cache = BUILD / 'cache' / PYTHON_URL.rsplit('/', 1)[1]
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        print('Downloading ' + PYTHON_URL)
        with urllib.request.urlopen(PYTHON_URL, timeout=120) as answer:  # nosec B310: python.org, checked below
            data = answer.read(64 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != PYTHON_SHA256:
            sys.exit('The Python download does not match the SHA-256 python.org publishes. Nothing was built.')
        cache.write_bytes(data)
    data = cache.read_bytes()
    if hashlib.sha256(data).hexdigest() != PYTHON_SHA256:
        cache.unlink()
        sys.exit('The cached Python download is damaged and was deleted. Run this again.')
    return cache


def python_files(package):
    """(path in the zip, bytes) for the bundled Python. Its ._pth file lists where Python looks for code: the
    program's own src folder is added, so `-m anti_data_broker` works as well as the launcher."""
    out = []
    with zipfile.ZipFile(package) as source:
        for info in source.infolist():
            if info.is_dir():
                continue
            data = source.read(info)
            if info.filename.endswith('._pth'):
                lines = data.decode('utf-8').splitlines()
                data = ('\r\n'.join(lines[:2] + ['..\\app\\src'] + lines[2:]) + '\r\n').encode('utf-8')
            out.append(('python/' + info.filename, data))
    return out


def installed_data_folders():
    """The data folders of the copies installed on this PC, found through their daily tasks."""
    folders = []
    try:
        listed = subprocess.run(['schtasks.exe', '/Query', '/FO', 'CSV', '/NH'], capture_output=True, text=True).stdout
    except OSError:
        return folders
    for line in listed.splitlines():
        name = line.split('","', 1)[0].strip('"').lstrip('\\')
        if not name.startswith('Anti Data Broker'):
            continue
        xml = subprocess.run(['schtasks.exe', '/Query', '/TN', name, '/XML'], capture_output=True, text=True).stdout
        for match in re.findall(r'([A-Za-z]:\\[^"<]*?)\\anti_data_broker\.py', xml):
            for folder in [Path(match), *Path(match).parents]:
                if (folder / 'Setup.cmd').is_file():
                    folders.append(folder / 'data')
                    break
    return folders


def own_details():
    """The strings that would give away whose copy this is: from your own profile, wherever it is on this PC (this
    project's data folders, and every installed copy that has a daily task)."""
    found = set()
    places = [ROOT / 'data', *sorted(ROOT.glob('data-*')), *installed_data_folders()]
    if os.environ.get('FDB_HOME'):
        places.append(Path(os.environ['FDB_HOME']))
    for folder in places:
        try:
            profile = json.loads((folder / 'state.json').read_text(encoding='utf-8')).get('profile') or {}
        except (OSError, ValueError):
            continue

        def walk(value):
            if isinstance(value, str) and len(value.strip()) >= 4:
                found.add(value.strip().lower())
            elif isinstance(value, dict):
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk({key: value for key, value in profile.items() if key not in ('place', 'country', 'region', 'state')})
    return found - public_words()


def public_words():
    """What saved mail settings hold that says nothing about you: the servers of the big providers, which the program lists
    for everyone, and the name of an encryption. A server of your own is not among them."""
    sys.path.insert(0, str(ROOT / 'src'))
    from anti_data_broker import mailboxes
    return {'starttls', *mailboxes.SENDING, *(smtp for smtp, _ in mailboxes.SENDING.values())}


def check(files):
    bad = [path for path, _ in files if path.split('/')[0] == 'data' or path.endswith(NEVER) or path.startswith('app/data')]
    if bad:
        sys.exit('These must never be handed out: ' + ', '.join(bad[:5]) + '. Nothing was built.')
    details = own_details()
    leaks = []
    for path, data in files:
        if path.startswith('python/'):
            continue
        text = data.decode('utf-8', errors='ignore').lower()
        leaks += [path for detail in details if detail in text]
    if leaks:
        sys.exit('Your own details appear in: ' + ', '.join(sorted(set(leaks))[:5]) + '. Nothing was built.')
    return len(details)


def installed_copies():
    """The AntiDataBroker folders installed on this PC, found through their daily tasks."""
    return sorted({folder.parent for folder in installed_data_folders()})


def stop_dashboard(data):
    """Press Stop on the installed copy's dashboard, if it is running. True when one was stopped."""
    try:
        known = json.loads((data / 'dashboard.json').read_text(encoding='utf-8'))
        origin = 'http://127.0.0.1:' + str(int(known['port']))
        asked = urllib.request.Request(origin + '/api/run', data=b'{"do": "stop"}', headers={
            'X-Key': str(known['key']), 'Content-Type': 'application/json'})
        urllib.request.urlopen(asked, timeout=5).read()  # nosec B310: this computer only
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for _ in range(50):  # it lets go of the dashboard.json file as it ends
        if not (data / 'dashboard.json').exists():
            break
        time.sleep(0.2)
    return True


def hold_lock(data, minutes=30):
    """Take the installed copy's lock, so no daily run starts while its program is swapped, and wait for one that is
    under way to finish. The open file is the lock: it is let go when the file is closed."""
    sys.path.insert(0, str(ROOT / 'src'))
    from anti_data_broker import storage
    handle = open(data / 'state.lock', 'a+')
    until, told = time.monotonic() + minutes * 60, False
    while not storage.take(handle):
        if time.monotonic() > until:
            handle.close()
            sys.exit('The installed copy has been busy for ' + str(minutes) + ' minutes (a daily run?). Nothing was changed. Try again later.')
        if not told:
            print('The daily run is under way in the installed copy. Waiting for it to finish...')
            told = True
        time.sleep(2)
    return handle


def same(folder, files, prefix):
    """True when `folder` already holds exactly these files (those under `prefix` in the zip)."""
    wanted = {path[len(prefix):]: data for path, data in files if path.startswith(prefix)}
    have = {str(file.relative_to(folder)).replace(os.sep, '/') for file in folder.rglob('*') if file.is_file() and '__pycache__' not in file.parts} if folder.is_dir() else set()
    if have != set(wanted):
        return False
    return all((folder / name).read_bytes() == data for name, data in wanted.items())


def swap_in(target, files, prefix):
    """Write the new folder beside the old one, then swap them by renaming. Returns the old folder (to put back or
    delete), or None when nothing changed."""
    live = target / prefix.rstrip('/')
    if same(live, files, prefix):
        return None
    fresh, old = live.with_name(live.name + '.new'), live.with_name(live.name + '.old')
    for leftover in (fresh, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    for path, data in files:
        if path.startswith(prefix):
            file = fresh / path[len(prefix):]
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
    if live.exists():
        try:
            os.rename(live, old)
        except OSError as problem:
            shutil.rmtree(fresh, ignore_errors=True)
            raise OSError(live.name + ' is in use (' + str(problem) + ')')
    os.rename(fresh, live)
    return old


def starts(target):
    """The installed copy runs: its Python, its program, every command it knows."""
    env = {key: value for key, value in os.environ.items() if key != 'FDB_HOME'}
    for words in (['--version'], ['--help']):
        done = subprocess.run([str(target / 'python' / 'python.exe'), str(target / 'app' / 'anti_data_broker.py')] + words,
                              cwd=str(target), env=env, capture_output=True, text=True, timeout=120)
        if done.returncode != 0:
            return False, (done.stdout + done.stderr).strip()[-600:]
    return True, ''


def install(files, target=None):
    """Put the program just built into the copy installed on this PC. Its data folder is never touched."""
    if target:
        target = Path(target).resolve()
    else:
        copies = installed_copies()
        if not copies:
            sys.exit('No installed copy found (none has a daily task). Name it: --install "C:\\path\\AntiDataBroker"')
        if len(copies) > 1:
            sys.exit('More than one installed copy: ' + ', '.join(str(copy) for copy in copies) + '. Name the one to update with --install "path".')
        target = copies[0]
    if not (target / 'Setup.cmd').is_file() or not (target / 'app' / 'anti_data_broker.py').is_file():
        sys.exit(str(target) + ' is not an installed AntiDataBroker folder. Nothing was changed.')
    if target == ROOT:
        sys.exit('That is this project folder, not an installed copy. Nothing was changed.')
    data = target / 'data'
    data.mkdir(exist_ok=True)
    print('Updating ' + str(target) + ' (its data folder is not touched).')
    stopped = stop_dashboard(data)
    if stopped:
        print('Stopped its dashboard.')
    lock = hold_lock(data)
    swapped = []
    try:
        try:
            for prefix in ('app/', 'python/'):
                old = swap_in(target, files, prefix)
                if old is not None:
                    swapped.append((prefix, old))
        except OSError as problem:
            for prefix, old in reversed(swapped):
                live = target / prefix.rstrip('/')
                shutil.rmtree(live, ignore_errors=True)
                os.rename(old, live)
            sys.exit('Could not update: ' + str(problem) + '. Close anything using it (the dashboard, a console window) and try again. '
                     'The installed copy is as it was.')
        if not swapped:
            print('The installed copy already has this exact program. Nothing to change.')
            return
        for path, content in files:  # Setup.cmd, README.txt and LICENSE beside them
            if '/' not in path and (not (target / path).exists() or (target / path).read_bytes() != content):
                (target / path).write_bytes(content)
    finally:
        lock.close()
    ok, said = starts(target)
    if not ok:
        for prefix, old in reversed(swapped):
            live = target / prefix.rstrip('/')
            shutil.rmtree(live, ignore_errors=True)
            os.rename(old, live)
        sys.exit('The updated copy did not start, so the old program was put back:\n' + said)
    for _, old in swapped:
        shutil.rmtree(old, ignore_errors=True)
    print('Updated ' + ' and '.join(prefix.rstrip('/') for prefix, _ in swapped) + ' in ' + str(target) + ', and checked it starts.')
    if stopped:
        print('Open the dashboard again from its desktop shortcut.')


def main():
    wanted = sys.argv[1:]
    if wanted and wanted[0] not in ('--install',) or len(wanted) > 2:
        sys.exit('Usage: py windows\\build_zip.py [--install ["C:\\path\\AntiDataBroker"]]')
    files = build()
    if wanted:
        install(files, wanted[1] if len(wanted) > 1 else None)


def build():
    """Write build\\AntiDataBroker.zip and return its files."""
    dirty = bool(git('status', '--porcelain', '--', *[source for source, _ in PICK]).strip())
    if dirty:
        print('Note: some program files have changes that are not committed yet. The zip has them as they are now.')
    files = committed_files()
    files += python_files(python_package())
    checked = check(files)
    BUILD.mkdir(exist_ok=True)
    target = BUILD / (TOP + '.zip')
    partial = target.with_suffix('.zip.partial')
    with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for path, data in sorted(files):
            info = zipfile.ZipInfo(TOP + '/' + path, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            out.writestr(info, data)
    os.replace(partial, target)
    commit = git('rev-parse', '--short', 'HEAD').decode().strip()
    print('Built ' + str(target) + ': ' + str(len(files)) + ' files, ' + str(round(target.stat().st_size / 1048576, 1)) + ' MB, '
          'from commit ' + commit + (' plus changes not committed yet' if dirty else '') + ', with Python ' + PYTHON_VERSION + '.')
    print('Checked: no data folder, saved password or letters inside' + (', and none of your ' + str(checked) +
          ' profile details appear in any file.' if checked else '. (No profile here to check for your details.)'))
    return files


if __name__ == '__main__':
    main()
