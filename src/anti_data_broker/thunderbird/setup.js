// The add-on's page in Thunderbird: whether it is connected, which addresses it serves, and the one click that lets it
// send. Thunderbird shows its question for that only right after a click, so it needs this button.
'use strict';

const $ = (id) => document.getElementById(id);

async function show() {
  const now = await messenger.runtime.sendMessage({type: 'state'});
  const mayNot = now.connected && now.sends && !now.permission;
  $('status').textContent = !now.connected ? now.problem || 'Connecting to the Anti Data Broker program...'
    : mayNot ? 'One step left: allow sending.' : 'Ready. Keep Thunderbird open, in the background is fine.';
  $('addresses').replaceChildren(...now.addresses.map((address) => {
    const line = document.createElement('li');
    line.textContent = address + (address === now.sends ? ': sends your letters and reads the replies' : ': reads replies only');
    return line;
  }), ...now.missing.map((address) => {
    const line = document.createElement('li');
    line.textContent = address + ': not in Thunderbird yet. Add it under Account Settings.';
    return line;
  }));
  $('sending').hidden = !mayNot;
  $('why').textContent = 'Your deletion letters go out from ' + now.sends + '. Thunderbird asks you to agree to this once. Its question speaks of sending in bulk: '
    + 'the add-on sends only the letters the program hands it, one at a time.';
}

$('allow').addEventListener('click', () => messenger.permissions.request({permissions: ['messages.send']}).then(show));
messenger.runtime.onMessage.addListener((message) => { if (message && message.type === 'changed') show(); });
messenger.permissions.onAdded.addListener(show);
show();
