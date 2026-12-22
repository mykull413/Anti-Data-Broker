// Anti Data Broker add-on for Thunderbird.
//
// Thunderbird signs in to your addresses with each provider's own window: the ones the tool cannot reach itself
// (Outlook.com, Hotmail, Yahoo and AOL without an app password), and any you chose to use through Thunderbird instead
// of an app password, Gmail too. This add-on hands the tool the mail in their Inbox and Junk folders that is about your
// requests, and sends the letters the tool hands it from the address of your requests. It talks only to the tool's own program on this computer ("native
// messaging"): nothing goes anywhere else. It never moves, deletes, flags or marks a message.
'use strict';

const HOST = 'anti_data_broker';
const DAY = 86400000;
const BATCH = 10;
const PAUSE = 2000; // between letters, as when the tool sends through Gmail
const AGAIN = 30000; // the tool was busy (a daily run can take minutes): how long until it is asked again
const TELLS = 10; // how often it is told that a letter went, before giving up
const LISTEN = 30000; // how often it asks the tool whether you pressed Check inbox or Send: on this computer only
const ADDRESS = /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/;

function makeBridge(api, timers) {
  // Called as plain functions: Thunderbird refuses a timer called as a method of another object.
  timers = timers || {setTimeout: (f, ms) => setTimeout(f, ms), setInterval: (f, ms) => setInterval(f, ms),
                      clearInterval: (id) => clearInterval(id), clearTimeout: (id) => clearTimeout(id)};
  const said = (problem) => String((problem && problem.message) || problem) + (problem && problem.stack ? ' | ' + problem.stack : '');
  let port = null, nextId = 1, setup = null, retry = 5000, busy = false, again = false, every = null, soon = null, listen = null, starting = null;
  const waiting = new Map();

  // A call into Thunderbird that never answers is reported by name, instead of stopping every round after it.
  function within(name, promise, seconds) {
    let timer;
    const late = new Promise((_, fail) => { timer = timers.setTimeout(() => fail(new Error(name + ' did not answer in ' + (seconds || 120) + ' seconds')), (seconds || 120) * 1000); });
    return Promise.race([promise, late]).finally(() => { if (timers.clearTimeout) timers.clearTimeout(timer); });
  }

  const step = (text) => ask('report', {stage: text});

  function ask(type, body) {
    return new Promise((resolve) => {
      if (!port) return resolve({error: 'not connected'});
      const id = nextId++;
      waiting.set(id, resolve);
      port.postMessage(Object.assign({}, body || {}, {type, id}));
    });
  }

  function connect() {
    port = api.runtime.connectNative(HOST);
    port.onMessage.addListener((message) => {
      const answer = waiting.get(message && message.id);
      if (answer) { waiting.delete(message.id); answer(message); }
    });
    port.onDisconnect.addListener(() => {
      port = null; setup = null;
      for (const answer of waiting.values()) answer({error: 'disconnected'});
      waiting.clear();
      if (every) { timers.clearInterval(every); every = null; }
      if (listen) { timers.clearInterval(listen); listen = null; }
      startIn(retry);
      retry = Math.min(retry * 2, 30 * 60000);
    });
  }

  async function identities() {
    const out = [];
    for (const account of await api.accounts.list(false)) {
      for (const identity of account.identities || []) {
        if (identity.email) out.push({id: identity.id, email: identity.email.toLowerCase(), accountId: account.id});
      }
    }
    return out;
  }

  // Tell the tool which accounts Thunderbird has. At start, and again when the tool asks (Setup waiting for it) or an
  // account is added or changed, so a newly added address counts without restarting Thunderbird.
  async function hello() {
    const info = api.runtime.getBrowserInfo ? await api.runtime.getBrowserInfo() : {};
    return ask('hello', {identities: await identities(), thunderbird: info.version || '', version: api.runtime.getManifest().version});
  }

  async function recheck() {
    if (!port || !setup) return;
    try {
      const answer = await hello();
      if (answer && !answer.error) setup = answer;
    } catch (problem) {
      console.warn('Anti Data Broker could not check its accounts:', problem);
    }
  }

  // Try to start again after a while. One try waits at a time.
  function startIn(ms) {
    if (starting) return;
    starting = {};
    timers.setTimeout(() => { starting = null; start(); }, ms);
  }

  async function start() {
    if (setup) return;
    try {
      if (!port) connect();
      const answer = await hello();
      if (answer.error) { // busy, or not set up yet: without another try nothing is read or sent until Thunderbird restarts
        console.warn('Anti Data Broker:', answer.error);
        startIn(AGAIN);
        return;
      }
      setup = answer; retry = 5000;
      every = timers.setInterval(cycle, (setup.minutes || 10) * 60000);
      listen = timers.setInterval(wake, setup.listen || LISTEN);
      await cycle();
    } catch (problem) {
      console.warn('Anti Data Broker could not start:', problem);
      await ask('report', {error: 'start: ' + said(problem).slice(0, 1500)});
      if (!setup) startIn(AGAIN);
    }
  }

  // One round: read new mail, then send what the tool asks for. Never two rounds at once. The tool is told when a
  // round begins and ends, so a Check inbox or Send you pressed can wait for it and show what it did.
  async function cycle() {
    if (busy) { again = true; return; }
    busy = true;
    try {
      do {
        again = false;
        if (!setup) return;
        await ask('begin');
        await readAll();
        await sendAll();
        await ask('done');
      } while (again);
    } catch (problem) {
      console.warn('Anti Data Broker:', problem);
      await ask('report', {error: said(problem).slice(0, 1500)});
    } finally {
      busy = false;
    }
  }

  // You pressed Check inbox or Send: a round now, instead of at the next one in ten minutes.
  async function wake() {
    if (busy || !setup) return;
    const answer = await ask('wake');
    if (answer && answer.hello) await recheck();
    if (answer && answer.go) await cycle();
  }

  // --- Reading -------------------------------------------------------------------------------------------------------

  async function handedOver() {
    const saved = await api.storage.local.get('handed');
    return saved.handed || {};
  }

  async function remember(handed) {
    const keep = Date.now() - ((setup && setup.days) || 30) * DAY - 7 * DAY;
    for (const id of Object.keys(handed)) if (handed[id] < keep) delete handed[id];
    await api.storage.local.set({handed});
  }

  async function foldersOf(accountId) {
    const out = [];
    for (const use of ['inbox', 'junk']) {
      for (const folder of await within('folders.query ' + use, api.folders.query({accountId, specialUse: [use]}))) out.push(folder);
    }
    return out;
  }

  async function headersIn(folder, since) {
    const out = [];
    let page = await within('messages.query', api.messages.query({folderId: folder.id, fromDate: since}), 300);
    for (;;) {
      out.push(...page.messages);
      if (!page.id) break;
      page = await within('messages.continueList', api.messages.continueList(page.id), 300);
    }
    return out;
  }

  function base64(binary) {
    return typeof btoa === 'function' ? btoa(binary) : Buffer.from(binary, 'binary').toString('base64');
  }

  async function readAll() {
    const handed = await handedOver();
    const since = new Date(Date.now() - setup.days * DAY);
    for (const address of setup.addresses) {
      await step(address.email + ': looking for its Inbox and Junk folders');
      const fresh = [], listed = [], folders = await foldersOf(address.accountId);
      let seen = 0;
      for (const folder of folders) {
        await step(address.email + ': listing ' + (folder.path || folder.name || folder.id));
        for (const header of await headersIn(folder, since)) {
          seen++;
          if (!header.headerMessageId) continue;
          listed.push(header);
          if (!handed[header.headerMessageId]) fresh.push(header);
        }
      }
      await ask('report', {account: address.email, folders: folders.map((f) => f.path || f.name || String(f.id)), messages: seen, fresh: fresh.length});
      if (!listed.length) { await ask('mail', {account: address.email, items: []}); continue; }
      // Every message of the last days, by its sender and subject only: the tool picks the ones about your requests,
      // as it does in Gmail. One handed over before is picked again only when it now looks like one (a sender you since
      // said is a broker's, say); a new one is handed over once, since a reply to your letter is known by its headers.
      const known = await ask('known', {account: address.email, items: listed.map((h) => ({
        id: h.headerMessageId, from: String(h.author || ''), subject: String(h.subject || ''),
        date: h.date ? new Date(h.date).getTime() : 0, fresh: !handed[h.headerMessageId]}))});
      if (known.error) return;
      const wanted = new Set(known['new'] || []);
      for (const header of fresh) if (!wanted.has(header.headerMessageId)) handed[header.headerMessageId] = Date.now();
      const todo = listed.filter((h) => wanted.has(h.headerMessageId));
      if (!todo.length) { await ask('mail', {account: address.email, items: []}); continue; } // says it was read
      for (let at = 0; at < todo.length; at += BATCH) {
        const items = [], ids = [];
        for (const header of todo.slice(at, at + BATCH)) {
          ids.push(header.headerMessageId);
          if (header.size && header.size > setup.max_bytes) continue;
          try {
            items.push({raw: base64(await within('messages.getRaw', api.messages.getRaw(header.id, {data_format: 'BinaryString'}), 180))});
          } catch (problem) { // not downloaded and the server is out of reach: tried again next round
            ids.pop();
          }
        }
        const answer = await ask('mail', {account: address.email, items});
        if (answer.error) return;
        for (const id of ids) handed[id] = Date.now();
        await remember(handed);
      }
    }
    await remember(handed);
  }

  // --- Sending -------------------------------------------------------------------------------------------------------

  const pause = (ms) => new Promise((done) => timers.setTimeout(done, ms));

  // Tell the tool what became of a letter. When it is too busy to write that down, or was just restarted, it is told
  // again: a letter that went and is not recorded would hold up the rest, and could be sent twice.
  async function tell(type, body) {
    let answer = await ask(type, body);
    for (let n = 1; answer.ok === undefined && n < TELLS; n++) {
      await pause(AGAIN);
      answer = await ask(type, body);
    }
    return answer.ok === true;
  }

  async function sendAll() {
    const addresses = setup.addresses; // kept: the connection may drop and start again meanwhile
    if (!addresses.some((a) => a.main)) return;
    for (;;) {
      const answer = await ask('outgoing');
      if (answer.error || !answer.letter) return;
      if (!(await send(answer.letter, addresses))) return;
      await pause(PAUSE);
    }
  }

  async function send(letter, addresses) {
    const failed = async (error) => { await tell('send_failed', {ref: letter.ref, label: letter.label, error}); return false; };
    const identity = addresses.find((a) => a.email === String(letter.identity || '').toLowerCase());
    if (!identity) return failed('Thunderbird has no account for ' + letter.identity + '.');
    if (!ADDRESS.test(String(letter.to || ''))) return failed('The address to write to is not one email address.');
    const details = {identityId: identity.identityId, to: [letter.to], subject: String(letter.subject || ''),
                     isPlainText: true, plainTextBody: String(letter.body || '')};
    if (letter.from && String(letter.from).toLowerCase() !== identity.email) details.from = letter.from;
    let tab, done;
    try {
      tab = await api.compose.beginNew(details);
      try { await api.windows.update(tab.windowId, {state: 'minimized'}); } catch (ignored) { /* it is sent either way */ }
      done = await api.compose.sendMessage(tab.id, {mode: 'sendNow'});
    } catch (problem) {
      return failed(String((problem && problem.message) || problem));
    }
    return tell('sent', {ref: letter.ref, label: letter.label, headerMessageId: (done && done.headerMessageId) || ''});
  }

  function newMail() {
    if (soon) return;
    soon = timers.setTimeout(() => { soon = null; cycle(); }, 30000);
  }

  return {start, cycle, wake, newMail, ask, recheck, state: () => ({setup, busy, port})};
}

if (typeof module !== 'undefined') {
  module.exports = {makeBridge};
} else {
  const bridge = makeBridge(messenger);
  messenger.messages.onNewMailReceived.addListener(bridge.newMail);
  for (const event of [messenger.accounts && messenger.accounts.onCreated, messenger.accounts && messenger.accounts.onUpdated,
                       messenger.identities && messenger.identities.onCreated, messenger.identities && messenger.identities.onUpdated]) {
    if (event && event.addListener) event.addListener(() => setTimeout(bridge.recheck, 2000));
  }
  bridge.start();
}
