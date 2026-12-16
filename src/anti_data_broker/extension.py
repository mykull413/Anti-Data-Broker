"""The browser extension: a button in Chrome or Edge that fills in the broker form you have open.

You open a broker's form in your own browser, which gets through robot checks such as Cloudflare, and click the
button: your details go in the way the form helper would put them, and what is left for you is outlined. It touches a
page only when you click it (the browser's "active tab" permission), sends nothing anywhere, and reads its details from
a file the tool keeps up to date in its own folder, so it never needs reinstalling when your forms change.

It lives in your data folder, not in the project, because that file holds your name, emails and request texts."""

import json
import os
import subprocess

from . import formfill, storage


NAME = 'Anti Data Broker form filler'
MANIFEST = {
    'manifest_version': 3, 'name': NAME, 'version': '1.0',
    'description': 'Fills in the data broker opt-out form you have open, from your Anti Data Broker details. Acts only when you click it.',
    'permissions': ['activeTab', 'scripting'],
    'action': {'default_title': 'Fill in this data broker form'},
    'background': {'service_worker': 'background.js'},
}

# Read the details fresh at every click, hand them to the page's private extension side (which the page's own scripts
# cannot see), then run the filler there. A red "!" on the button means the page refused (a browser settings page,
# say, or the web store).
BACKGROUND = r'''chrome.action.onClicked.addListener(async (tab) => {
  try {
    const data = await (await fetch(chrome.runtime.getURL('data.json') + '?' + Date.now(), {cache: 'no-store'})).json();
    await chrome.scripting.executeScript({target: {tabId: tab.id}, func: (d) => { self.__fdbFill = d; }, args: [data]});
    await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ['fill.js']});
  } catch (problem) {
    console.warn('Could not fill this page:', problem);
    chrome.action.setBadgeBackgroundColor({color: '#b42318', tabId: tab.id});
    chrome.action.setBadgeText({text: '!', tabId: tab.id});
    setTimeout(() => chrome.action.setBadgeText({text: '', tabId: tab.id}), 4000);
  }
});
'''


def folder():
    return storage.home() / 'browser-extension'


def files(state):
    """Every file of the extension, by name."""
    return {'manifest.json': json.dumps(MANIFEST, indent=2) + '\n', 'background.js': BACKGROUND,
            'fill.js': formfill.fill_code('self.__fdbFill') + '\n',
            'data.json': json.dumps(formfill.fill_data(state), indent=1) + '\n'}


def write(state):
    """Write what changed. Returns the names written."""
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in files(state).items():
        path = where / name
        if path.exists() and path.read_text(encoding='utf-8') == text:
            continue
        temporary = path.with_name(name + '.tmp')
        temporary.write_text(text, encoding='utf-8')
        os.replace(temporary, path)
        written.append(name)
    return written


def refresh(state):
    """After every save: keep the extension's details current, once it has been set up."""
    if state.get('profile') and folder().is_dir():
        write(state)


def to_clipboard(text):
    """Put the folder's path on the clipboard, so the browser's folder picker takes a paste. Windows only."""
    if os.name != 'nt':
        return False
    try:
        subprocess.run(['clip'], input=text, text=True, timeout=5, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def install(state):
    """Set up the extension's folder and say how to load it into the browser."""
    if not state.get('profile'):
        return 'Run setup first: the extension fills in your details, and there are none yet.'
    write(state)
    copied = to_clipboard(str(folder()))
    forms = len(formfill.own_browser_queue(state))
    return ('The extension is ready in:\n  ' + str(folder()) + ('\n(That folder is copied: paste it with Ctrl+V.)' if copied else '') + '\n\n'
            'Once, to add it to your browser:\n'
            '  1. Open chrome://extensions (in Edge: edge://extensions).\n'
            '  2. Turn on "Developer mode".\n'
            '  3. Click "Load unpacked" and choose the folder above.\n'
            '  4. Pin it: the puzzle-piece button on the toolbar, then the pin beside "' + NAME + '".\n\n'
            'Then open a broker form and click its button. It knows the ' + str(forms) + ' form(s) waiting now, and the tool\n'
            'keeps it up to date by itself: no need to load it again.')
