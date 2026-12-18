"""The lists: shipped with the program, and kept up to date from the project's GitHub repository between releases.

The lists live in the repository's src/anti_data_broker/data folder, beside an index.json that names each list, says
what kind it is, and holds its SHA-256 checksum and a version stamp:

  registries  brokers.json: the official registries, rebuilt with the update-list command
  reported    more_brokers.json, and any other list of companies in the same format: companies on no registry, each
              with evidence, and in more_brokers.json the corrections ("dead", "found", "same", "left_out").
              our_brokers.json is the same, for what this project keeps itself: tools/sync_lists.py brings more_brokers.json
              up to date with the project this one is a fork of, and never touches it
  platforms   platforms.json: companies that are not data brokers but may hold your data, with links to
              their own privacy pages. Only shown, never written to

To change a list, edit it in the repository and run the index-lists command (or update-list, which runs it), which
writes the new checksums and version. To add a list, put the file beside the others, add it to index.json with its kind,
and run index-lists. The tests check that index.json matches the files, so a list pushed without its index is caught.

Each list refresh asks GitHub for index.json. When its version is newer than the lists in use, every file it names is
downloaded, checked against its checksum, read as JSON and checked by the caller, and only then put in place, all at
once, in the lists folder of your data. A release that ships newer lists than the downloaded ones wins again."""

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from . import errors, storage, updater

INDEX = 'index.json'
KINDS = ('registries', 'reported', 'platforms')
DEFAULT_KINDS = {'brokers.json': 'registries', 'more_brokers.json': 'reported', 'platforms.json': 'platforms'}
NAME = re.compile(r'[a-z0-9][a-z0-9_-]{0,60}\.json')
BRANCH, WHERE = 'main', 'src/anti_data_broker/data/'
MOST = 32 * 1024 * 1024  # the whole registry list is about 1 MB


def shipped_dir():
    return storage.DATA


def pulled_dir():
    return storage.home() / 'lists'


def digest(data):
    """The checksum of a list, the same whichever line endings the file was saved with."""
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def valid(index):
    """index.json as read, when it is one: a version stamp and files with safe names, known kinds and checksums."""
    files = index.get('files') if isinstance(index, dict) else None
    if not isinstance(files, dict) or not files or not isinstance(index.get('version'), str):
        return None
    for name, entry in files.items():
        if not NAME.fullmatch(str(name)) or not isinstance(entry, dict) or entry.get('kind') not in KINDS or not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('sha256', ''))):
            return None
    return index


def read_index(folder):
    try:
        return valid(json.loads((Path(folder) / INDEX).read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return None


def complete(folder, index):
    """Every file the index names is there and matches its checksum."""
    return all((Path(folder) / name).is_file() and digest((Path(folder) / name).read_bytes()) == entry['sha256'] for name, entry in index['files'].items())


def folder():
    """Where the lists in use are: the ones downloaded from GitHub when they are newer than the ones shipped and whole,
    else the ones shipped with the program."""
    shipped, pulled = read_index(shipped_dir()), read_index(pulled_dir())
    if pulled and (not shipped or pulled['version'] > shipped['version']) and complete(pulled_dir(), pulled):
        return pulled_dir()
    return shipped_dir()


def path(default):
    """The file in use for one of the shipped lists (registry.BUNDLED_LIST and the others). A path outside the shipped
    folder, such as a test's own file, is used as it is."""
    default = Path(default)
    if default.parent != shipped_dir():
        return default
    return folder() / default.name


def extra(kind):
    """The lists of one kind besides the three every copy has: lists added to index.json later."""
    where = folder()
    index = read_index(where) or {'files': {}}
    return [where / name for name, entry in sorted(index['files'].items()) if entry['kind'] == kind and name not in DEFAULT_KINDS]


def version():
    return (read_index(folder()) or {}).get('version', '')


def raw(repo, name):
    return 'https://raw.githubusercontent.com/' + repo + '/' + BRANCH + '/' + WHERE + name


def pull(fetcher=None, check=None):
    """Download the lists from GitHub when the repository has a newer set. `check(folder)` is the caller's own test of the
    downloaded set, and raises errors.Oops to refuse it. Returns what happened, in words, or '' when nothing changed.
    Anything wrong leaves the lists in use as they were."""
    repo = updater.repo()
    if not repo:
        return ''
    fetcher = fetcher or updater.fetch
    try:
        index = valid(json.loads(fetcher(raw(repo, INDEX), 'application/json', 1024 * 1024).decode('utf-8')))
    except ValueError:
        index = None
    if not index:
        raise errors.Oops('the list index on GitHub could not be read. The lists in use were kept.')
    if index['version'] <= version():
        return ''
    home = storage.home()
    fresh, old = home / 'lists.new', home / 'lists.old'
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir()
    try:
        for name, entry in sorted(index['files'].items()):
            data = fetcher(raw(repo, name), 'application/json', MOST)
            if digest(data) != entry['sha256']:
                raise errors.Oops(name + ' on GitHub does not match its checksum. The lists in use were kept.')
            json.loads(data.decode('utf-8'))
            (fresh / name).write_bytes(data)
        (fresh / INDEX).write_text(json.dumps(index, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        if check:
            check(fresh)
        shutil.rmtree(old, ignore_errors=True)
        if pulled_dir().exists():
            pulled_dir().rename(old)
        fresh.rename(pulled_dir())
        shutil.rmtree(old, ignore_errors=True)
    except ValueError as problem:
        raise errors.Oops('a list on GitHub is not valid JSON (' + str(problem)[:80] + '). The lists in use were kept.')
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    return 'Broker lists updated from GitHub (version ' + index['version'] + ').'


def write_index(where=None):
    """The index-lists command: write index.json for the lists in `where` (the shipped folder by default). A list keeps
    the kind index.json gives it; the three every copy has get theirs by name. The version changes only when a list does.
    Returns (changed, version)."""
    where = Path(where or shipped_dir())
    try:
        old = json.loads((where / INDEX).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        old = {}
    old_files = old.get('files') if isinstance(old, dict) and isinstance(old.get('files'), dict) else {}
    kinds = {name: entry.get('kind') for name, entry in old_files.items() if NAME.fullmatch(str(name)) and isinstance(entry, dict) and entry.get('kind') in KINDS}
    kinds.update({name: kind for name, kind in DEFAULT_KINDS.items() if name not in kinds})
    files = {name: {'kind': kind, 'sha256': digest((where / name).read_bytes())} for name, kind in sorted(kinds.items()) if (where / name).is_file()}
    changed = files != old_files or not isinstance(old.get('version'), str)
    stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) if changed else old['version']
    with open(where / INDEX, 'w', encoding='utf-8', newline='\n') as out:
        out.write(json.dumps({'files': files, 'version': stamp}, indent=1, sort_keys=True) + '\n')
    return changed, stamp
