"""The browser extension: a button in Chrome or Edge that fills in the broker form you have open.

You open a broker's form in your own browser, which gets through robot checks such as Cloudflare, and click the
button: your details go in the way the form helper would put them, and what is left for you is outlined. It touches a
page only when you click it (the browser's "active tab" permission), except the dashboard on this computer, where it
marks that it is loaded and takes over your forms and details. A form in a box from another site is out of reach until you press the
helper's button for that box and your browser asks you to allow that one site. It sends nothing anywhere, and reads its details from
a file the tool keeps up to date in its own folder, so it never needs reinstalling when your forms change.

In a browser on another computer (the dashboard opened over SSH) that folder is a copy, which the tool cannot reach. There
the dashboard's page hands the button the newest details each time they change, and writes the button's files into that
folder, once you chose it, when the tool brings a newer version (see "The browser button" in dashboard.PAGE).

It lives in your data folder, not in the project, because that file holds your name, emails and request texts."""

import getpass
import json
import os
import subprocess

from . import formfill, storage


NAME = 'Anti Data Broker form filler'
MANIFEST = {
    'manifest_version': 3, 'name': NAME, 'version': '1.18',
    'description': 'Fills in the data broker opt-out form you have open, from your Anti Data Broker details. Acts only when you click it.',
    'permissions': ['activeTab', 'scripting', 'storage'],  # storage: to remember what the dashboard handed over
    # Nothing is granted by this. It only lets the button ask you, one site at a time, to enter a form box from another site.
    'optional_host_permissions': ['https://*/*'],
    'action': {'default_title': 'Fill in this data broker form'},
    'background': {'service_worker': 'background.js'},
    # The one page it looks at without a click: the dashboard, on this computer, so it can show the button is loaded.
    'content_scripts': [{'matches': ['http://127.0.0.1/*'], 'js': ['hello.js'], 'run_at': 'document_idle'}],
}

# On the dashboard only (it carries a marker), say "the button is loaded here": an attribute on the page and an event.
# Your forms and details, which the page holds out in an event of its own, go to the button's background; nothing goes
# back to the page. On any other page of this computer it does nothing.
HELLO = r'''(() => {
  if (!document.querySelector('meta[name="anti-data-broker-dashboard"]')) return;
  document.documentElement.setAttribute('data-adb-button', chrome.runtime.getManifest().version);
  const tell = (what) => {
    try { chrome.runtime.sendMessage(what).catch(() => {}); }
    catch (problem) { document.documentElement.setAttribute('data-adb-gone', '1'); }  // it was reloaded: this page has the old one
  };
  document.addEventListener('adb-details', (event) => { if (typeof event.detail === 'string') tell({details: event.detail}); });
  document.dispatchEvent(new CustomEvent('adb-button'));
  tell('check-for-update');  // a newer copy in its folder: it reloads
})();
'''

# Read the details fresh at every click, hand them to the page's private extension side (which the page's own scripts
# cannot see), then run the filler there. A red "!" on the button means the page refused (a browser settings page,
# say, or the web store).
BACKGROUND = r'''// Setup writes a newer copy into this folder when the tool is updated. Asked from the dashboard, the button reads its
// own folder and, if the copy there is newer than the one running, reloads itself from it.
const parts = (v) => String(v).split('.').map((n) => parseInt(n, 10) || 0);
const newer = (a, b) => { const x = parts(a), y = parts(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; };
chrome.runtime.onMessage.addListener((message) => {
  if (message !== 'check-for-update') return;
  fetch(chrome.runtime.getURL('manifest.json') + '?' + Date.now(), {cache: 'no-store'}).then((r) => r.json())
    .then((there) => { if (newer(there.version, chrome.runtime.getManifest().version)) chrome.runtime.reload(); }).catch(() => {});
});

// Your forms and details come from data.json in its own folder, which the tool keeps current. In a browser on another
// computer that folder is a copy which stands still: there the dashboard's page hands over what is new, and it is kept
// beside what the folder said at that moment. A folder that says something else since then is the newer one.
const inFolder = async () => (await fetch(chrome.runtime.getURL('data.json') + '?' + Date.now(), {cache: 'no-store'})).text();
const details = async () => {
  const [there, {handed}] = await Promise.all([inFolder(), chrome.storage.local.get('handed')]);
  return handed && handed.folder === there ? handed.details : JSON.parse(there);
};
const takeOver = async (text) => {
  const details = JSON.parse(text), there = await inFolder();
  if (!details || typeof details.values !== 'object' || !Array.isArray(details.forms)) return;
  if (JSON.stringify(JSON.parse(there)) === JSON.stringify(details)) await chrome.storage.local.remove('handed');
  else await chrome.storage.local.set({handed: {folder: there, details}});
};

// The helper on the page (never a box in it) asks for one of two things:
//   {allow: site}  you pressed its button for a box from that site: have the browser ask you. It must come first, before
//                  anything that waits, or the browser no longer counts it as your click.
//   {boxes: ref}   fill in the boxes on this page. The browser only lets the button into boxes from the page's own site
//                  and from sites you allowed.
const fillBoxes = async (tabId, ref) => {
  const seen = await chrome.scripting.executeScript({target: {tabId, allFrames: true}, func: () => self !== top, injectImmediately: true});
  const frameIds = seen.filter((f) => f.result).map((f) => f.frameId);
  if (!frameIds.length) return [];
  const data = {...await details(), part: true}, parts = [];
  await Promise.all(frameIds.map(async (id) => { // each box on its own: one that went away does not stop the others
    try {
      const target = {tabId, frameIds: [id]};
      await chrome.scripting.executeScript({target, func: (d) => { self.__fdbFill = d; }, args: [data]});
      await chrome.scripting.executeScript({target, files: ['fill.js']});
      const [done] = await chrome.scripting.executeScript({target, func: (r) => self.__fdbPart(r), args: [ref]});
      if (done && done.result) parts.push(done.result);
    } catch (problem) { console.warn('Could not fill a box on this page:', problem); }
  }));
  return parts;
};
chrome.runtime.onMessage.addListener((message, sender, answer) => {
  if (!message || typeof message !== 'object' || !sender.tab || sender.frameId !== 0) return;
  if (typeof message.details === 'string') {  // from the dashboard's page only
    if (/^http:\/\/127\.0\.0\.1(:\d+)?\//.test(sender.url || '')) takeOver(message.details).catch((problem) => console.warn('Could not take over the details:', problem));
    return;
  }
  if (typeof message.allow === 'string') {
    if (!/^https:\/\/[^/*]+$/.test(message.allow)) return;
    const host = new URL(message.allow).hostname;
    chrome.permissions.request({origins: ['https://' + host + '/*']}).then((allowed) => answer({allowed}), () => answer({allowed: false}));
    return true;
  }
  if (typeof message.boxes === 'string') {
    fillBoxes(sender.tab.id, message.boxes).then((parts) => answer({parts}), () => answer({parts: []}));
    return true;
  }
});

chrome.action.onClicked.addListener(async (tab) => {
  try {
    const data = {...await details(), button: true};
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
    return {'manifest.json': json.dumps(MANIFEST, indent=2) + '\n', 'background.js': BACKGROUND, 'hello.js': HELLO,
            'fill.js': formfill.fill_code('self.__fdbFill') + '\n',
            'data.json': json.dumps(formfill.fill_data(state), indent=1) + '\n'}


def version(text):
    return tuple(int(part) for part in str(text).split('.') if part.isdigit())


def older_there(where):
    try:
        there = json.loads((where / 'manifest.json').read_text(encoding='utf-8')).get('version', '')
    except (OSError, ValueError, AttributeError):
        return True
    return version(there) < version(MANIFEST['version'])


def newer_there(where):
    try:
        there = json.loads((where / 'manifest.json').read_text(encoding='utf-8')).get('version', '')
    except (OSError, ValueError, AttributeError):
        return False
    return version(there) > version(MANIFEST['version'])


def write(state):
    """Write what changed. Returns the names written."""
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    if newer_there(where):  # a newer copy of the tool wrote these: an older one still running leaves them alone
        return []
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


def ready(state):
    """Write the folder if it is missing (a setup from before Setup wrote it), so there is always one to load, or if it
    holds an older version than this copy comes with, so the button finds the newer one there and reloads itself."""
    if state.get('profile') and (not folder().is_dir() or older_there(folder())):
        try:
            write(state)
        except OSError:
            pass
    return folder().is_dir()


def over_ssh():
    """Whether this was started through SSH: then the browser is most likely on another computer."""
    return bool(os.environ.get('SSH_CONNECTION') or os.environ.get('SSH_CLIENT'))


def copy_command():
    """What copies the folder to the computer in front of you, for a browser whose pages cannot write files."""
    server = (os.environ.get('SSH_CONNECTION') or '').split()[2:3]
    server = server[0].split('%')[0] if server else 'your-server'
    try:
        user = getpass.getuser()
    except (ImportError, KeyError, OSError):
        user = 'you'
    return 'scp -r "' + user + '@' + ('[' + server + ']' if ':' in server else server) + ':' + folder().as_posix() + '" .'


def install(state):
    """Set up the extension's folder and say how to load it into the browser."""
    if not state.get('profile'):
        return 'Run setup first: the extension fills in your details, and there are none yet.'
    write(state)
    if over_ssh():
        return ('Your browser is on another computer than the program, so the extension needs a folder there.\n\n'
                'Once, to add it to your browser (Chrome, Edge or Opera):\n'
                '  1. In the dashboard, under Forms, press "Put the extension on this computer" and follow what it says.\n\n'
                'If your browser cannot do that, copy the folder yourself. In a terminal on your own computer:\n  ' + copy_command() + '\n'
                'Then open the browser\'s extensions page (chrome://extensions, edge://extensions or opera://extensions), turn on\n'
                '"Developer mode", click "Load unpacked", and choose the browser-extension folder you copied.\n\n'
                'New forms and changed details reach it by themselves, each time the dashboard is open.')
    to_clipboard(str(folder()))  # quietly: the folder picker takes a paste
    return ('The extension is ready in:\n  ' + str(folder()) + '\n\n'
            'Once, to add it to your browser:\n'
            '  1. Open chrome://extensions (in Edge: edge://extensions; in Opera: opera://extensions).\n'
            '  2. Turn on "Developer mode", and leave it on: Chrome may switch the button off without it.\n'
            '  3. Click "Load unpacked" and choose the folder above.\n'
            '  4. Pin it: the puzzle-piece button on the toolbar, then the pin beside "' + NAME + '".\n\n'
            'How To Use: Open a broker form and click the extension button for "' + NAME + '".\n'
            "If filling in a field reveals new fields, you may need to press the button a couple times to get everything filled in. It can't do CAPTCHAs.\n"
            'If the form is in a box from another site, press "Fill in the box from ..." in the helper. Your browser asks once if you allow that site.')
