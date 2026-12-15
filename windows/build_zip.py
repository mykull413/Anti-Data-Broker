"""Make AntiDataBroker.zip, the folder you hand out:

    AntiDataBroker/
      Setup.cmd       double-click to set up
      README.txt
      LICENSE
      app/            the program: anti_data_broker.py and src/anti_data_broker
      python/         Python's official Windows embeddable package: nothing to install

Run from the project folder:   py windows\\build_zip.py
It writes build\\AntiDataBroker.zip.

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
import zipfile
from pathlib import Path

PYTHON_VERSION = '3.14.11'
PYTHON_URL = 'https://www.python.org/ftp/python/' + PYTHON_VERSION + '/python-' + PYTHON_VERSION + '-embed-amd64.zip'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'  # from python.org's release page

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
TOP = 'AntiDataBroker'

# What goes in, from the repository (path in git, path in the zip). Folders take everything git has under them.
PICK = [('Setup.cmd', 'Setup.cmd'), ('windows/README.md', 'README.txt'), ('LICENSE', 'LICENSE'),
        ('anti_data_broker.py', 'app/anti_data_broker.py'), ('src/anti_data_broker/', 'app/src/anti_data_broker/')]
CRLF = ('.cmd', '.txt')  # cmd.exe misreads labels in a batch file with bare LF line ends; Notepad prefers CRLF too
NEVER = ('state.json', '.dpapi', '.eml', '.lock', 'send.html', 'forms.html', 'dashboard.json')


def git(*words):
    return subprocess.run(['git'] + list(words), cwd=ROOT, capture_output=True, check=True).stdout


def committed_files():
    """(path in the zip, bytes) for every picked file git tracks."""
    listed = git('ls-files', '-z').decode('utf-8').split('\0')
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
    return found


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


def main():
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


if __name__ == '__main__':
    main()
