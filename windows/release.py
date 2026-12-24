"""Publish a new version on GitHub, where every installed copy looks for updates.

    py windows\\release.py 1.0.1              build everything into build\\release-v1.0.1 and say what would happen
    py windows\\release.py 1.0.1 --publish    also: set the version, run the tests, commit, push, and publish the release

A release carries:
  AntiDataBroker.zip and .sha256   the program: installed copies download it, check it and put it in place
  anti-data-broker.xpi              the Thunderbird add-on
  thunderbird-updates.json          where Thunderbird finds that add-on: it installs a newer one by itself

What is new goes in windows\\release-notes\\1.0.1.md, in plain words: it is shown on the release's page.

Publishing needs the GitHub command line (gh), signed in to the account that owns the repository named in
src\\anti_data_broker\\data\\update.json. Your data folder is never part of a release: build_zip checks for it.
"""

import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'windows'))

from anti_data_broker import VERSION, tbridge, updater  # noqa: E402
import build_zip  # noqa: E402

NOTES = ROOT / 'windows' / 'release-notes'  # one file per release, such as 1.3.0.md: what it says goes on the release's page
INIT = ROOT / 'src' / 'anti_data_broker' / '__init__.py'


def run(*words, check=True):
    print('> ' + ' '.join(words))
    done = subprocess.run(list(words), cwd=str(ROOT))
    if check and done.returncode:
        sys.exit('Stopped: "' + ' '.join(words) + '" failed. Nothing more was done.')
    return done.returncode


def set_version(new):
    text = INIT.read_text(encoding='utf-8')
    INIT.write_text(re.sub(r"VERSION = '[^']+'", "VERSION = '" + new + "'", text, count=1), encoding='utf-8')


def assemble(new):
    """Every file of the release, in build\\release-vNEW. Returns that folder."""
    tag = 'v' + new
    out = build_zip.BUILD / ('release-' + tag)
    out.mkdir(parents=True, exist_ok=True)
    build_zip.build()
    data = (build_zip.BUILD / updater.ZIP).read_bytes()
    (out / updater.ZIP).write_bytes(data)
    (out / updater.SUM).write_text(hashlib.sha256(data).hexdigest() + '  ' + updater.ZIP + '\n', encoding='ascii')
    with zipfile.ZipFile(out / tbridge.XPI, 'w', zipfile.ZIP_DEFLATED) as xpi:
        xpi.writestr('manifest.json', json.dumps(tbridge.addon_manifest(), indent=2) + '\n')
        xpi.write(tbridge.SOURCE / 'background.js', 'background.js')
    (out / tbridge.UPDATES).write_text(json.dumps(tbridge.updates_file(tag), indent=2) + '\n', encoding='utf-8')
    return out


def main():
    words = sys.argv[1:]
    publish = '--publish' in words
    words = [w for w in words if w != '--publish']
    if len(words) != 1 or not re.fullmatch(r'\d+\.\d+\.\d+', words[0]):
        sys.exit('Usage: py windows\\release.py 1.2.3 [--publish]')
    new, repo = words[0], updater.repo()
    if not repo:
        sys.exit('No GitHub repository is named in src\\anti_data_broker\\data\\update.json ("repo": "owner/name"). Nothing was done.')
    if updater.version(new) <= updater.version(VERSION):
        sys.exit('This is ' + VERSION + ' already: a release needs a higher number than that. Nothing was done.')
    notes = NOTES / (new + '.md')
    if not notes.exists() or not notes.read_text(encoding='utf-8').strip():
        if publish:
            sys.exit('Write what is new in ' + str(notes.relative_to(ROOT)) + ' first. Nothing was done.')
        print('Still to write before publishing: ' + str(notes.relative_to(ROOT)))
    if publish:
        if subprocess.run(['git', 'status', '--porcelain'], cwd=str(ROOT), capture_output=True, text=True).stdout.strip():
            sys.exit('Commit or put aside your changes first: a release is made from committed work only. Nothing was done.')
        if run('gh', 'auth', 'status', check=False):
            sys.exit('Sign in to GitHub first: gh auth login. Nothing was done.')
    set_version(new)
    try:
        if publish:
            run(sys.executable, '-m', 'unittest', '-q')
        out = assemble(new)
    except BaseException:
        if not publish:
            set_version(VERSION)
        raise
    if not publish:
        set_version(VERSION)
        print('\nBuilt release ' + new + ' in ' + str(out) + ' (the version number in the code is back to ' + VERSION + ').')
        print('Add --publish to commit, push and publish it at https://github.com/' + repo + '/releases.')
        return
    tag = 'v' + new
    run('git', 'commit', '-m', 'Release ' + new, '--', str(INIT.relative_to(ROOT)))
    where = 'https://github.com/' + repo + '.git'  # the repository updates come from, never whatever origin is
    run('git', 'push', where, 'HEAD:refs/heads/main')
    run('git', 'tag', tag)
    run('git', 'push', where, 'refs/tags/' + tag)
    run('gh', 'release', 'create', tag, '--repo', repo, '--verify-tag', '--title', 'Anti Data Broker ' + new,
        '--notes-file', str(notes),
        *[str(out / name) for name in (updater.ZIP, updater.SUM, tbridge.XPI, tbridge.UPDATES)])
    print('\nPublished Anti Data Broker ' + new + ': https://github.com/' + repo + '/releases/tag/' + tag)


if __name__ == '__main__':
    main()
