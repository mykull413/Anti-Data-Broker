// Anti Data Broker add-on for Thunderbird.
//
// Thunderbird signs in to your addresses with each provider's own window. This add-on keeps a line open to the tool's own
// program on this computer ("native messaging") and does the few things the program asks for: list the mail in the Inbox
// and Junk folders of your addresses, hand over the messages about your requests, and, once you allow it, send your
// letters. Nothing goes anywhere else. It never moves, deletes, flags or marks a message.
'use strict';

const HOST = 'anti_data_broker';
const DAY = 86400000;
const KEEP = 45 * DAY; // how long it remembers which letter a message answers
const RETRY = 30000; // the program was busy, or is not set up yet: how long until it is told again
const OLD_RETRY = 180000; // the program is older than this add-on: how long until the line is opened again
const OLD_TELL = 20; // after so many tries, an hour, its page opens and says so, once
const OLD_PROGRAM = 'Your Anti Data Broker program is older than this add-on, so no mail is read or sent here until it is updated. Open the dashboard and press Check for updates. Nothing is lost, and Thunderbird does not have to be restarted.';
const SEND = {permissions: ['messages.send']};
const ADDRESS = /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/;
const REPLY = /^\s*(?:re|aw|sv|antw|r)\s*(?:\[\d+\])?\s*:/i;
const QUOTED = /req-[0-9a-f]{8}/i;

function makeBridge(api, timers) {
  // Called as plain functions: Thunderbird refuses a timer called as a method of another object.
  timers = timers || {setTimeout: (f, ms) => setTimeout(f, ms), clearTimeout: (id) => clearTimeout(id)};
  const said = (problem) => String((problem && problem.message) || problem);
  let port = null, setup = null, problem = '', wait = 2000, soon = null, shown = false, looked = null, old = 0;
  const sending = new Map(); // letters on their way: a second request for the same one waits for the first

  // A call into Thunderbird that never answers is reported by name, instead of holding up the program.
  function within(name, promise, seconds) {
    let timer;
    const late = new Promise((_, fail) => { timer = timers.setTimeout(() => fail(new Error(name + ' did not answer in ' + seconds + ' seconds')), seconds * 1000); });
    return Promise.race([promise, late]).finally(() => timers.clearTimeout(timer));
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

  async function identityOf(address) {
    const email = String(address || '').toLowerCase(), found = (await identities()).find((one) => one.email === email);
    if (!found) throw new Error('Thunderbird has no account for ' + email + '.');
    return found;
  }

  const allowed = () => api.permissions.contains(SEND);

  // --- The line to the program --------------------------------------------------------------------------------------

  // Which addresses Thunderbird has, and whether it may send. At start, and again when either changes.
  async function hello() {
    if (!port) return;
    const to = port, info = await api.runtime.getBrowserInfo();
    to.postMessage({type: 'hello', id: 1, identities: await identities(), can_send: await allowed(), thunderbird: info.version || '', version: api.runtime.getManifest().version});
  }

  async function heard(from, message) {
    if (message.do) return answer(from, message);
    if (message.id !== 1 || from !== port) return undefined;
    if (message.error) { // busy, or not set up yet
      problem = message.error;
      timers.setTimeout(hello, RETRY);
      return tell();
    }
    if (typeof message.sends !== 'string') return tooOld(from);
    setup = message; problem = ''; wait = 2000; old = 0;
    if (setup.sends && !shown && !(await allowed())) { shown = true; openPage(); } // your letters go out here: it needs one click
    return tell();
  }

  // Thunderbird updated this add-on before the program was updated. That program never asks for anything, and it stays
  // the old one for as long as the line is open. So the line is closed, and opened again later: it is the new one then.
  function tooOld(from) {
    problem = OLD_PROGRAM; setup = null; port = null;
    from.disconnect();
    timers.setTimeout(connect, OLD_RETRY);
    old += 1;
    if (old === OLD_TELL) openPage();
    return tell();
  }

  function connect() {
    const mine = port = api.runtime.connectNative(HOST);
    mine.onMessage.addListener((message) => heard(mine, message || {}));
    mine.onDisconnect.addListener(() => {
      if (port !== mine) return;
      port = null; setup = null;
      problem = 'The Anti Data Broker program on this computer is not answering. It is tried again by itself. ' + ((mine.error && mine.error.message) || '');
      tell();
      timers.setTimeout(connect, wait);
      wait = Math.min(wait * 2, 60000);
    });
    hello().catch((failed) => { problem = said(failed); });
  }

  async function answer(from, {ask, do: what, ...details}) {
    let reply;
    try {
      if (!Object.prototype.hasOwnProperty.call(CAN, what)) throw new Error('The add-on cannot do that: ' + String(what).slice(0, 40));
      reply = await CAN[what](details);
    } catch (failed) {
      console.warn('Anti Data Broker:', failed);
      reply = {error: said(failed).slice(0, 500), before: Boolean(failed && failed.before)};
    }
    try { from.postMessage(Object.assign({}, reply, {answer: ask})); } catch (gone) { /* the program left meanwhile, and asks again */ }
  }

  // --- Reading -------------------------------------------------------------------------------------------------------

  async function memory() {
    if (!looked) looked = new Map(Object.entries((await api.storage.local.get('looked')).looked || {}));
    return looked;
  }

  async function remember() {
    for (const [ident, one] of looked) if (one.at < Date.now() - KEEP) looked.delete(ident);
    await api.storage.local.set({looked: Object.fromEntries(looked)});
  }

  // Which letter a message answers, and whether it quotes one of the tool's references. A reply is searched here, in
  // Thunderbird, for a reference in its text; of any other message only the headers are looked at.
  async function lookAt(header) {
    if (!REPLY.test(header.subject || '')) {
      const heads = await within('messages.getHeaders', api.messages.getHeaders(header.id), 60);
      return {at: Date.now(), answers: ['in-reply-to', 'references'].flatMap((name) => heads[name] || []).join(' ').slice(0, 4000), quotes: false};
    }
    const raw = await within('messages.getRaw', api.messages.getRaw(header.id, {data_format: 'BinaryString'}), 60);
    const heads = raw.split(/\r?\n\r?\n/, 1)[0].replace(/\r?\n[ \t]+/g, ' ');
    return {at: Date.now(), answers: (heads.match(/^(?:in-reply-to|references):.*$/gim) || []).map((line) => line.slice(line.indexOf(':') + 1)).join(' ').slice(0, 4000), quotes: QUOTED.test(raw)};
  }

  // The messages of one folder: sender, subject and date, and which letter each answers. The program picks the ones
  // about your requests, as it does in Gmail, and asks for only those. `all` also looks at mail that is no "Re:".
  async function list({account, folder, since, look_for, all, max_bytes}) {
    const identity = await identityOf(account), known = await memory(), headers = [], paths = [];
    for (const {id, path, name} of await within('folders.query', api.folders.query({accountId: identity.accountId, specialUse: [folder]}), 60)) {
      paths.push(path || name || String(id));
      let page = await within('messages.query', api.messages.query({folderId: id, fromDate: new Date(since), messagesPerPage: 500}), 240);
      for (;;) {
        headers.push(...page.messages.filter((one) => one.headerMessageId));
        if (!page.id) break;
        page = await within('messages.continueList', api.messages.continueList(page.id), 240);
      }
    }
    const when = (one) => (one.date ? new Date(one.date).getTime() : 0), isReply = (one) => REPLY.test(one.subject || '');
    const todo = headers.filter((one) => !known.has(one.headerMessageId) && (all || isReply(one)) && !(one.size > max_bytes))
      .sort((a, b) => isReply(b) - isReply(a) || when(b) - when(a));
    const until = Date.now() + look_for * 1000, work = todo.values();
    let left = 0, learned = 0;
    await Promise.all(Array.from({length: 4}, async () => {
      for (const one of work) {
        if (Date.now() > until) { left++; continue; } // the next check goes on from there
        try { known.set(one.headerMessageId, await lookAt(one)); learned++; } catch (gone) { left++; } // moved meanwhile, or its server is out of reach
      }
    }));
    if (learned) await remember();
    return {folders: paths, left, messages: headers.map((one) => {
      const found = known.get(one.headerMessageId) || {};
      return {id: one.id, ident: one.headerMessageId, from: String(one.author || ''), subject: String(one.subject || ''), date: when(one), size: one.size || 0, answers: found.answers || '', quotes: Boolean(found.quotes)};
    })};
  }

  const base64 = (binary) => (typeof btoa === 'function' ? btoa(binary) : Buffer.from(binary, 'binary').toString('base64'));

  async function read({message}) {
    return {raw: base64(await within('messages.getRaw', api.messages.getRaw(message, {data_format: 'BinaryString'}), 100))};
  }

  // --- Sending -------------------------------------------------------------------------------------------------------

  // Said before the letter was handed to Thunderbird, so it certainly did not go.
  const refuse = (text) => Object.assign(new Error(text), {before: true});

  async function send({key, account, from, to, subject, body}) {
    if (!(await allowed())) throw refuse('It may not send yet. In Thunderbird, press the Anti Data Broker button, then Allow sending.');
    if (!ADDRESS.test(String(to || ''))) throw refuse('The address to write to is not one email address.');
    const identity = await identityOf(account).catch((failed) => { throw refuse(said(failed)); });
    if (!sending.has(key)) {
      const details = {identityId: identity.id, to: [to], subject: String(subject || ''), plainTextBody: String(body || ''), isPlainText: true, deliveryFormat: 'plaintext'};
      if (from && String(from).toLowerCase() !== identity.email) details.from = from;
      const going = api.messages.sendMessage(details, {mode: 'sendNow'});
      sending.set(key, going);
      going.catch(() => {}).finally(() => sending.delete(key));
    }
    const done = await sending.get(key);
    return {messageId: (done && done.headerMessageId) || ''};
  }

  const bare = (text) => String(text || '').replace(/\s+/g, '');

  // A letter handed over before, whose answer was lost: did it go after all? Looked for in Sent.
  async function find({key, to, subject, body, since}) {
    if (sending.has(key)) {
      try { return {messageId: (await sending.get(key)).headerMessageId || ''}; } catch (failed) { /* it did not go, or only its copy failed */ }
    }
    for (const folder of await within('folders.query', api.folders.query({specialUse: ['sent']}), 60)) {
      let page = await within('messages.query', api.messages.query({folderId: folder.id, fromDate: new Date(since), subject}), 60);
      for (;;) {
        for (const one of page.messages) {
          if (one.subject !== subject || !(one.recipients || []).some((who) => who.toLowerCase().includes(String(to).toLowerCase()))) continue;
          const parts = await within('messages.listInlineTextParts', api.messages.listInlineTextParts(one.id), 60);
          if (parts.some((part) => bare(part.content).includes(bare(body)))) return {messageId: one.headerMessageId || ''};
        }
        if (!page.id) break;
        page = await within('messages.continueList', api.messages.continueList(page.id), 60);
      }
    }
    return {messageId: null};
  }

  const CAN = {list, read, send, find, hello: async () => { hello(); return {}; }};

  // --- The add-on's page, and what happens in Thunderbird -----------------------------------------------------------

  const openPage = () => api.tabs.create({url: 'setup.html'});
  const tell = () => { api.runtime.sendMessage({type: 'changed'}).catch(() => {}); }; // nobody has the page open
  const state = async () => ({connected: Boolean(setup), problem, sends: (setup && setup.sends) || '', addresses: (setup && setup.addresses) || [], missing: (setup && setup.missing) || [], permission: await allowed()});

  function newMail() { // one word for everything that comes in the next half minute
    if (soon) return;
    soon = timers.setTimeout(() => { soon = null; if (port && setup) port.postMessage({type: 'mail_came'}); }, 15000);
  }

  return {connect, hello, newMail, openPage, state};
}

if (typeof module !== 'undefined') {
  module.exports = {makeBridge};
} else {
  const bridge = makeBridge(messenger);
  messenger.messages.onNewMailReceived.addListener(bridge.newMail);
  for (const event of [messenger.accounts.onCreated, messenger.accounts.onUpdated, messenger.accounts.onDeleted, messenger.identities && messenger.identities.onCreated, messenger.identities && messenger.identities.onUpdated]) {
    if (event && event.addListener) event.addListener(() => setTimeout(bridge.hello, 2000));
  }
  messenger.permissions.onAdded.addListener(bridge.hello);
  messenger.permissions.onRemoved.addListener(bridge.hello);
  messenger.browserAction.onClicked.addListener(bridge.openPage);
  messenger.runtime.onMessage.addListener((message) => (message && message.type === 'state' ? bridge.state() : undefined));
  messenger.storage.local.remove('handed'); // kept by the add-on before 2.0
  bridge.connect();
}
