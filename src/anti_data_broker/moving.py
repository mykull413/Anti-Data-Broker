"""Bring the records of an earlier version (kept in ~/.fuck_data_brokers) into this install folder's data folder.

It copies, checks every file against the original, and only then puts the copy in place. The old folder is never
changed apart from a note saying where its contents went: it stays as a backup until the person deletes it."""

import hashlib
import os
import shutil
import time
from pathlib import Path

from . import errors, storage

NOTE = 'MOVED-TO-ANTI-DATA-BROKER.txt'  # left in the old folder; never carried into the new one
SKIP = {'state.lock', '__pycache__', NOTE}  # the lock belongs to the folder it sits in; nothing else is left behind


def fingerprint(file):
    digest = hashlib.sha256()
    with open(file, 'rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def files(folder):
    """Every file under `folder`, as paths relative to it, leaving out SKIP."""
    found = []
    for path in sorted(Path(folder).rglob('*')):
        relative = path.relative_to(folder)
        if path.is_file() and not SKIP & set(relative.parts):
            found.append(relative)
    return found


def earlier(old=None):
    """The earlier version's folder, when it holds records; otherwise None."""
    old = Path(old or storage.LEGACY_HOME)
    return old if (old / 'state.json').is_file() else None


def bring_over(old=None, secret=None, new=None):
    """Copy an earlier version's records (and its saved app password) into `new`, the data folder. Returns what was
    done, in a sentence or two. Raises errors.Oops, with nothing changed, when it cannot be done safely."""
    old, new = Path(old or storage.LEGACY_HOME), Path(new or storage.home())
    secret = Path(secret or storage.LEGACY_SECRET)
    if not (old / 'state.json').is_file():
        raise errors.Oops('No records from an earlier version were found in ' + str(old) + '. Nothing was copied.')
    if old.resolve() == new.resolve():
        raise errors.Oops('The records are already in ' + str(new) + '. Nothing was copied.')
    if (new / 'state.json').exists():
        raise errors.Oops('This folder already has records of its own in ' + str(new) + '. Nothing was copied, so neither '
                          'set is mixed with the other.')
    lock = open(old / 'state.lock', 'a+')  # a daily run still using the old folder must not change it mid-copy
    try:
        until = time.monotonic() + storage.LOCK_WAIT
        while not storage.take(lock):
            if time.monotonic() >= until:
                raise errors.Oops('The earlier version is still at work (its daily run, or a window left open). Nothing was '
                                  'copied. Try again when it has finished.')
            time.sleep(0.2)
        staging = new.parent / (new.name + '.incoming')
        if staging.exists():  # left by a copy that was cut short: it was never put in place, so it can go
            shutil.rmtree(staging)
        wanted = files(old)
        try:
            for relative in wanted:
                (staging / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old / relative, staging / relative)
            if secret.is_file() and not (staging / storage.SECRET_NAME).exists():
                shutil.copy2(secret, staging / storage.SECRET_NAME)
            bad = [str(relative) for relative in wanted if fingerprint(old / relative) != fingerprint(staging / relative)]
            if secret.is_file() and fingerprint(secret) != fingerprint(staging / storage.SECRET_NAME):
                bad.append(storage.SECRET_NAME)
            if bad:
                raise errors.Oops('The copy did not match the original (' + ', '.join(bad[:5]) + '). Nothing was changed; '
                                  'your records are still in ' + str(old) + '.')
        except OSError as problem:
            shutil.rmtree(staging, ignore_errors=True)
            raise errors.Oops('Could not copy your records (' + str(problem) + '). Nothing was changed; they are still in ' + str(old) + '.')
        except errors.Oops:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        new.mkdir(parents=True, exist_ok=True)
        top = sorted(staging.iterdir(), key=lambda path: path.name == 'state.json')  # the state file goes in last
        for item in top:
            target = new / item.name
            if target.exists() and item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
                shutil.rmtree(item)
            else:
                os.replace(item, target)
        shutil.rmtree(staging, ignore_errors=True)
    finally:
        lock.close()
    try:
        (old / NOTE).write_text('On ' + time.strftime('%Y-%m-%d %H:%M') + ' everything in this folder was copied to:\n  ' + str(new) +
                                '\nAnti Data Broker uses that copy now. This folder is a backup: delete it once you are happy.\n', encoding='utf-8')
    except OSError:
        pass
    count = len(wanted) + (1 if secret.is_file() else 0)
    return ('Copied ' + str(count) + ' files from ' + str(old) + ' to ' + str(new) + ', and checked each one against the original. '
            'The old folder is untouched and stays as a backup; delete it once you are happy.')
