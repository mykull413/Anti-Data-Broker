"""The form helper: open each broker's form in a browser window, fill in what your letter already gives them, and
wait while you do the rest.

You are the person making the request, so you solve any CAPTCHA, check the form and press submit yourself. Nothing
is submitted for you, no CAPTCHA is touched, and nothing is filled in beyond what a letter gives a broker: your name,
your emails, the place you chose, and the request text. A field that wants more (phone, street address, birthday,
ID) is left empty and pointed out to you. Details are filled in only on the broker's own site or a known privacy
form service, unless you say otherwise for that page."""

import json
import re
import time
import urllib.parse

from . import addresses, browser, clock, errors, formcheck, person, prompts, records, storage, tracker


# Read every visible field on the page, number it, and say what it seems to ask. Runs inside the page.
COLLECT = r'''(() => {
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const own = el => {
    let t = el.labels && el.labels.length ? [...el.labels].map(l => l.innerText).join(' ') : '';
    const by = el.getAttribute('aria-labelledby');
    if (!t && by) t = by.split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' ');
    if (!t) t = el.getAttribute('aria-label') || el.placeholder || el.getAttribute('title') || '';
    if (!t) { const p = el.closest('label'); if (p) t = p.innerText; }
    return txt(t).slice(0, 200);
  };
  const question = el => {
    const f = el.closest('fieldset');
    if (f && f.querySelector('legend')) return txt(f.querySelector('legend').innerText).slice(0, 200);
    const g = el.closest('[role=radiogroup],[role=group]');
    if (g && g.getAttribute('aria-label')) return txt(g.getAttribute('aria-label')).slice(0, 200);
    let n = el.parentElement;
    for (let up = 0; n && up < 4; up++, n = n.parentElement) {
      const t = txt(n.innerText);
      if (t.length > own(el).length + 3) return t.slice(0, 200);
    }
    return '';
  };
  const fields = [];
  window.__fdb = [];
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search'].includes(type) || el.disabled || el.readOnly || !shown(el)) continue;
    window.__fdb.push(el);
    fields.push({i: window.__fdb.length - 1, tag: el.tagName.toLowerCase(), type: type, name: el.name || el.id || '',
                 label: own(el) || txt(el.name || el.id || ''), group: (type === 'radio' || type === 'checkbox') ? question(el) : '',
                 required: el.required || el.getAttribute('aria-required') === 'true', filled: (type === 'checkbox' || type === 'radio') ? el.checked : !!el.value,
                 options: el.tagName === 'SELECT' ? [...el.options].map(o => txt(o.text)) : []});
  }
  const kinds = [['Cloudflare', 'iframe[src*="challenges.cloudflare"], iframe[src*="turnstile"], .cf-turnstile, #challenge-form, #cf-challenge-running'],
                 ['hCaptcha', 'iframe[src*="hcaptcha"], .h-captcha'], ['reCAPTCHA', 'iframe[src*="recaptcha"], .g-recaptcha'], ['CAPTCHA', '[data-sitekey]']];
  const hit = kinds.find(k => document.querySelector(k[1]));
  const captcha = hit ? hit[0] : '';
  const frames = [...document.querySelectorAll('iframe')].filter(f => shown(f) && !/recaptcha|hcaptcha|turnstile|cloudflare/.test(f.src || '')).length;
  return JSON.stringify({url: location.href, fields: fields, captcha: captcha, frames: frames, text: txt(document.body ? document.body.innerText : '').slice(0, 3000)});
})()'''

# Put the chosen values in, the way typing would (so pages built with React and the like notice), and outline each
# field: green for filled in, orange for one that waits for you.
APPLY = r'''((plan) => {
  const setValue = (el, v) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v);
  };
  let done = 0;
  for (const step of plan) {
    const el = (window.__fdb || [])[step.i];
    if (!el) continue;
    if (step.mark) { el.style.outline = '3px solid #f59e0b'; continue; }
    el.focus();
    if ('check' in step) { if (el.checked !== step.check) el.click(); }
    else if ('option' in step) { el.selectedIndex = step.option; }
    else { setValue(el, step.value); }
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    el.blur();
    el.style.outline = '3px solid #16a34a';
    done++;
  }
  const c = document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile');
  if (c) { c.style.outline = '3px solid #f59e0b'; c.scrollIntoView({block: 'center'}); }
  return done;
})'''

DELETE = r'\b(?:delet|eras|remov)\w*|right to be forgotten'
OPT_OUT = r'do not (?:sell|share)|don.t (?:sell|share)|opt.?out|stop (?:selling|sharing)|limit (?:the )?(?:use|sale)|sale or sharing'
REQUEST_TYPE = r'\b(?:request|right)s?\b.{0,40}\b(?:type|kind|like|want|exercise|make|submit)\b|\btype of request\b|what (?:would|do) you|how can we help|which (?:right|request)'
SELF = r'\b(?:myself|my ?self|for me|my own|i am the (?:consumer|individual|data subject|person)|the data subject|consumer \(?(?:myself|me)\)?|self)\b'
AGENT = r'\bagent\b|on behalf|someone else|another person|authori[sz]ed|representative|parent|guardian'
WHO = r'\bwho\b|\brelationship\b|\bbehalf\b|\bare you\b|\bi am\b|submitting'
FREE_TEXT = r'\b(?:detail|request|message|comment|describe|description|additional|more information|explain|anything else)\b'
ATTEST = r'\b(?:certify|attest|declare|swear|affirm|penalty of perjury|i agree|i consent|i understand|i acknowledge|terms)\b'
NOT_DELETE = r'\bnot\b|correct|access|know'
MIDDLE = r'middle.?(?:name|initial)|\bm\.?i\.?(?!\w)|\bmname\b'
MIDDLE_INITIAL = r'initial|\bm\.?i\.?(?!\w)'
NAME_WORDS = r'first.?name|given.?name|last.?name|sur.?name|family.?name|full.?name'
FIRST = r'first|given|fname'
LAST = r'last|sur.?name|family|lname'
COMPANY = r'company|business|employer|organi[sz]ation|agent'
# A whole page that checks for robots before it shows the site (Cloudflare's "Just a moment...", and the like).
CHALLENGE = r'verify (?:that )?you are (?:a )?human|just a moment\.\.\.|checking if the site connection is secure|needs to review the security of your connection|press (?:&|and) hold|are you a robot'
DONE_WORDS = r'\b(?:thank you|thanks)\b.{0,80}\b(?:request|submission)\b|\b(?:request|submission) (?:has been|was|is) (?:received|submitted|sent)\b|\bwe have received\b|\bconfirmation (?:number|id|code)\b'


# Words that belong with the surname after them ("Van Buren", "de la Cruz") and endings that stay with it ("Smith Jr").
PARTICLES = {'van', 'von', 'der', 'den', 'de', 'del', 'della', 'di', 'da', 'du', 'la', 'le', 'st', 'st.', 'bin', 'ibn', 'al', 'el', 'mac', 'ter', 'ten'}
SUFFIXES = {'jr', 'jr.', 'sr', 'sr.', 'ii', 'iii', 'iv', 'v'}


def name_parts(full):
    """First, middle and last name. "Last name" gets the surname alone; the middle name goes only in a box of its own."""
    words = full.split()
    if not words:
        return '', '', ''
    if len(words) == 1:
        return words[0], '', words[0]
    end = len(words) - 1
    while end > 1 and words[end].lower() in SUFFIXES:
        end -= 1
    start = end
    while start > 1 and words[start - 1].lower() in PARTICLES:
        start -= 1
    return words[0], ' '.join(words[1:start]), ' '.join(words[start:])


def what_text_field(field):
    """What a text box wants: 'first', 'last', 'name', 'email', 'city', 'region', 'country', 'body', or what else it
    asks for that the letter never gave (a phone number, an address, ...), or '' when it cannot tell."""
    label = (field['label'] + ' ' + field['name']).lower()
    if field['type'] == 'email':
        return 'email'
    if re.search(MIDDLE, label):
        return 'middle initial' if re.search(MIDDLE_INITIAL, label) else 'middle'
    asks = formcheck.asks_for(field['label'] or field['name'])
    if asks == 'name' or re.search(NAME_WORDS, label):
        if re.search(FIRST, label):
            return 'first'
        if re.search(LAST, label):
            return 'last'
        if re.search(COMPANY, label):
            return 'company name'
        return 'name'
    if asks:
        return asks
    if field['tag'] == 'textarea' and (re.search(FREE_TEXT, label) or not field['label']):
        return 'body'
    return ''


def pick_option(options, wanted):
    """The index of the option that is `wanted` (a place, compared as words), or None."""
    wanted = ' '.join(str(wanted).lower().split())
    if not wanted:
        return None
    for rule in (lambda o: o == wanted, lambda o: o.startswith(wanted) or wanted.startswith(o) and len(o) > 3):
        for index, option in enumerate(options):
            if rule(' '.join(option.lower().split())):
                return index
    return None


def plan(fields, profile, body):
    """Decide what goes where. Returns the steps for the page, and what is left for you: a list of short notes.
    Only what a letter gives a broker is ever filled in; anything else is pointed out and left empty."""
    first, middle, last = name_parts(profile['name'])
    emails = person.lookup_emails(profile)
    values = {'first': first, 'last': last, 'name': profile['name'], 'email': emails[0] if emails else '',
              'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), 'body': body}
    steps, left, radios_set = [], [], set()
    for field in fields:
        label, group, kind = field['label'], field['group'], field['type']
        if kind in ('checkbox', 'radio'):
            text = (label + ' ' + group).lower()
            option = label.lower()
            if kind == 'checkbox' and re.search(ATTEST, option):
                left.append('Read and tick it yourself if it is true: "' + label[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            elif re.search(DELETE, option) and not re.search(NOT_DELETE, option):
                steps.append({'i': field['i'], 'check': True})
                if kind == 'radio':
                    radios_set.add(group)
            elif kind == 'checkbox' and re.search(OPT_OUT, option):
                steps.append({'i': field['i'], 'check': True})
            elif kind == 'radio' and re.search(SELF, option) and not re.search(AGENT, option) and re.search(WHO, text):
                steps.append({'i': field['i'], 'check': True})
                radios_set.add(group)
            elif field['required'] and not field['filled'] and not (kind == 'radio' and group in radios_set):
                left.append('A choice for you: "' + (group or label)[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            continue
        if field['tag'] == 'select':
            want = formcheck.asks_for(label, 'Select') or ('request' if re.search(REQUEST_TYPE, label.lower()) else 'who' if re.search(WHO, label.lower()) else '')
            index = None
            if want in ('region', 'country', 'city'):
                index = pick_option(field['options'], values[want])
            elif want == 'request':
                index = next((n for n, o in enumerate(field['options']) if re.search(DELETE, o.lower())), None)
                index = index if index is not None else next((n for n, o in enumerate(field['options']) if re.search(OPT_OUT, o.lower())), None)
            elif want == 'who':
                index = next((n for n, o in enumerate(field['options']) if re.search(SELF, o.lower()) and not re.search(AGENT, o.lower())), None)
            if index is not None:
                steps.append({'i': field['i'], 'option': index})
            elif field['required'] or want:
                left.append('Pick one yourself: "' + label[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            continue
        if kind == 'file':
            left.append('It wants a file uploaded ("' + label[:60] + '"). If that is your ID, close the tab and choose "n".')
            steps.append({'i': field['i'], 'mark': True})
            continue
        what = what_text_field(field)
        if what in ('middle', 'middle initial'):
            if not field['filled'] and middle:  # its own box: the middle name goes there, never into "last name"
                steps.append({'i': field['i'], 'value': middle[0] if what == 'middle initial' else middle})
            continue
        if what in values and values[what]:
            if not field['filled']:
                steps.append({'i': field['i'], 'value': values[what]})
        elif field['required'] and not field['filled']:
            left.append('It insists on ' + (what or '"' + label[:60] + '"') + ', which your letter never gave them. Fill it in only if you are willing to.')
            steps.append({'i': field['i'], 'mark': True})
    return steps, left


# The same plan as plan() above, for the "Fill this form" bookmark, which runs in your own browser. R holds the
# patterns above, so both read a form the same way; tests compare the two on the same fields.
PLAN_JS = r'''
const t = s => String(s || '').toLowerCase().split(/\s+/).filter(Boolean).join(' ');
const has = (p, s) => new RegExp(p).test(s);
const asks = (label, kind) => { const text = t(label); let what = '';
  for (const a of R.asks) { if (has(a[1], text)) { what = a[0]; break; } }
  if (kind === 'Select') return ['identity document', 'photo of you', 'region', 'country'].indexOf(what) >= 0 ? what : '';
  return what; };
const whatText = f => { const label = (f.label + ' ' + f.name).toLowerCase();
  if (f.type === 'email') return 'email';
  if (has(R.middle, label)) return has(R.middleInitial, label) ? 'middle initial' : 'middle';
  const a = asks(f.label || f.name);
  if (a === 'name' || has(R.nameWords, label)) {
    if (has(R.first, label)) return 'first';
    if (has(R.last, label)) return 'last';
    if (has(R.company, label)) return 'company name';
    return 'name'; }
  if (a) return a;
  if (f.tag === 'textarea' && (has(R.freeText, label) || !f.label)) return 'body';
  return ''; };
const pick = (options, wanted) => { wanted = t(wanted); if (!wanted) return null;
  const rules = [o => o === wanted, o => o.indexOf(wanted) === 0 || (wanted.indexOf(o) === 0 && o.length > 3)];
  for (const rule of rules) for (let n = 0; n < options.length; n++) if (rule(t(options[n]))) return n;
  return null; };
const firstOption = (options, test) => { for (let n = 0; n < options.length; n++) if (test(options[n].toLowerCase())) return n; return null; };
const plan = (fields, V, middle) => { const steps = [], left = [], radios = {};
  for (const f of fields) { const label = f.label, group = f.group, kind = f.type;
    if (kind === 'checkbox' || kind === 'radio') { const text = (label + ' ' + group).toLowerCase(), option = label.toLowerCase();
      if (kind === 'checkbox' && has(R.attest, option)) { left.push('Read and tick it yourself if it is true: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      else if (has(R.del, option) && !has(R.notDelete, option)) { steps.push({i: f.i, check: true}); if (kind === 'radio') radios[group] = 1; }
      else if (kind === 'checkbox' && has(R.optOut, option)) steps.push({i: f.i, check: true});
      else if (kind === 'radio' && has(R.self, option) && !has(R.agent, option) && has(R.who, text)) { steps.push({i: f.i, check: true}); radios[group] = 1; }
      else if (f.required && !f.filled && !(kind === 'radio' && radios[group])) { left.push('A choice for you: "' + (group || label).slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    if (f.tag === 'select') { const l = label.toLowerCase();
      const want = asks(label, 'Select') || (has(R.requestType, l) ? 'request' : has(R.who, l) ? 'who' : '');
      let index = null;
      if (want === 'region' || want === 'country' || want === 'city') index = pick(f.options, V[want]);
      else if (want === 'request') { index = firstOption(f.options, o => has(R.del, o)); if (index === null) index = firstOption(f.options, o => has(R.optOut, o)); }
      else if (want === 'who') index = firstOption(f.options, o => has(R.self, o) && !has(R.agent, o));
      if (index !== null) steps.push({i: f.i, option: index});
      else if (f.required || want) { left.push('Pick one yourself: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    if (kind === 'file') { left.push('It wants a file uploaded ("' + label.slice(0, 60) + '"). If that is your ID, leave this form and press "Wants ID" in the dashboard.'); steps.push({i: f.i, mark: true}); continue; }
    const what = whatText(f);
    if (what === 'middle' || what === 'middle initial') { if (!f.filled && middle) steps.push({i: f.i, value: what === 'middle initial' ? middle[0] : middle}); continue; }
    if (Object.prototype.hasOwnProperty.call(V, what) && V[what]) { if (!f.filled) steps.push({i: f.i, value: V[what]}); }
    else if (what === 'body') steps.push({i: f.i, mark: true});
    else if (f.required && !f.filled) { left.push('It insists on ' + (what || '"' + label.slice(0, 60) + '"') + ', which your letter never gave them. Fill it in only if you are willing to.'); steps.push({i: f.i, mark: true}); }
  }
  return [steps, left]; };
'''

# The bookmark's own part: work out which broker this page belongs to, fill it in, and show a small box saying what
# is left for you. Everything it shows is set as text, never as HTML, and it sends nothing anywhere.
PANEL_JS = r'''
const regDom = h => { const p = String(h).toLowerCase().replace(/^\.+|\.+$/g, '').split('.');
  return (p.length > 2 && p[p.length - 1].length === 2 && ['co', 'com', 'org', 'net', 'gov', 'ac'].indexOf(p[p.length - 2]) >= 0 ? p.slice(-3) : p.slice(-2)).join('.'); };
const bare = u => String(u || '').split(/[?#]/)[0].toLowerCase().replace(/\/+$/, '');
const here = bare(location.href), dom = regDom(location.hostname);
const score = e => (e.url && here.indexOf(bare(e.url)) === 0 ? 2 : 0) + (e.domains.indexOf(dom) >= 0 ? 1 : 0);
const scores = D.forms.map(score), best = Math.max.apply(null, [0].concat(scores));
const matched = best > 0 && scores.filter(s => s === best).length === 1 ? D.forms[scores.indexOf(best)] : null;
const old = document.getElementById('fdb-helper'); if (old) old.remove();
const host = document.createElement('div'); host.id = 'fdb-helper';
host.style.cssText = 'all:initial;position:fixed;top:12px;right:12px;z-index:2147483647';
const root = host.attachShadow({mode: 'open'}); document.documentElement.appendChild(host);
const el = (tag, css, text) => { const e = document.createElement(tag); if (css) e.style.cssText = css; if (text) e.textContent = text; return e; };
const run = entry => {
  let page; try { page = JSON.parse(collect()); } catch (e) { page = {fields: []}; }
  const V = Object.assign({}, D.values, {body: entry ? entry.body : ''});
  const r = plan(page.fields || [], V, D.middle);
  const n = (page.fields || []).length ? apply(r[0]) : 0;
  root.innerHTML = '';
  const box = el('div', 'font:14px/1.4 system-ui,Segoe UI,sans-serif;color:#16181d;background:#fff;border:2px solid #1f5fd6;border-radius:10px;padding:12px 14px;width:330px;max-height:80vh;overflow:auto;box-shadow:0 6px 24px rgba(0,0,0,.25)');
  const top = el('div', 'display:flex;align-items:center;gap:8px;margin-bottom:6px');
  top.append(el('b', 'flex:1', 'Data broker helper'));
  const x = el('button', 'border:0;background:none;font-size:18px;cursor:pointer', '×'); x.onclick = () => host.remove(); top.append(x);
  box.append(top);
  const which = el('select', 'width:100%;margin:2px 0 8px;font:inherit');
  which.append(el('option', '', entry ? 'Broker: ' + entry.company : 'Which broker is this? Pick one'));
  D.forms.forEach((e, k) => { const o = el('option', '', e.company + '  ' + e.ref); o.value = String(k); which.append(o); });
  which.onchange = () => { if (which.value !== '') run(D.forms[Number(which.value)]); };
  box.append(which);
  const say = (text, css) => box.append(el('div', 'margin:4px 0;' + (css || ''), text));
  if (!(page.fields || []).length) say('No form fields here yet. Click through to their request form, then click the bookmark again.' + (page.frames ? ' The form may be in a box from another site: fill that part in by hand.' : ''));
  else {
    say('Filled in ' + n + ' field' + (n === 1 ? '' : 's') + ' (outlined green).', 'color:#147a3d;font-weight:600');
    if (!entry) say('Pick the broker above to fill in the request text.', 'color:#a15c00');
    r[1].forEach(note => say('• ' + note, 'color:#a15c00'));
    if (page.captcha) say('• ' + page.captcha + ' check (outlined orange): that one is yours.', 'color:#a15c00');
    if (page.frames) say('• Part of this page is a box from another site: fill that in by hand.', 'color:#a15c00');
    say('Check it, press their submit button, then press "Submitted" in the dashboard.', 'color:#5d6472;margin-top:8px');
  }
  if (D.note) say(D.note, 'color:#5d6472;font-size:12px;margin-top:8px');
  root.append(box);
};
run(matched);
'''


def bookmark_patterns():
    """The patterns plan() reads a form with, for the bookmark's copy of it."""
    return {'asks': [list(pair) for pair in formcheck.ASKS], 'del': DELETE, 'optOut': OPT_OUT, 'requestType': REQUEST_TYPE,
            'self': SELF, 'agent': AGENT, 'who': WHO, 'freeText': FREE_TEXT, 'attest': ATTEST, 'notDelete': NOT_DELETE,
            'middle': MIDDLE, 'middleInitial': MIDDLE_INITIAL, 'nameWords': NAME_WORDS, 'first': FIRST, 'last': LAST, 'company': COMPANY}


def bookmark_values(profile):
    first, middle, last = name_parts(profile['name'])
    emails = person.lookup_emails(profile)
    return {'first': first, 'last': last, 'name': profile['name'], 'email': emails[0] if emails else '',
            'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', '')}, middle


def own_browser_queue(state):
    """The forms waiting for you, in the order to do them: the ones with a robot check first, as only you can do those."""
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)]
    waiting.sort(key=lambda r: (not r.get('own_browser'), state['brokers'][r['broker']]['name'].lower()))
    return [{'ref': r['ref'], 'company': state['brokers'][r['broker']]['name'], 'url': formcheck.request_form(state, r),
             'domains': sorted(formcheck.their_domains(state['brokers'][r['broker']])), 'body': r['body'], 'own_browser': r.get('own_browser', '')}
            for r in waiting]


def fill_data(state, note=''):
    """What filling a form in your own browser needs: your name, emails and place, and the request text for each form
    waiting, with the sites each belongs to."""
    values, middle = bookmark_values(state['profile'])
    forms = [{k: e[k] for k in ('ref', 'company', 'url', 'domains', 'body')} for e in own_browser_queue(state)]
    return {'values': values, 'middle': middle, 'forms': forms, 'note': note}


def fill_code(data_expression):
    """The script that fills the page, given a JavaScript expression for its data."""
    return ('(()=>{const D=' + data_expression + ';const R=' + json.dumps(bookmark_patterns()) + ';const collect=()=>' + COLLECT.strip()
            + ';const apply=' + APPLY.strip() + ';' + PLAN_JS + PANEL_JS + '})()')


def bookmarklet(state):
    """The "Fill this form" bookmark: a javascript: link that fills a broker's form in your own browser. It holds your
    name, emails, place and the request text for each form waiting, and sends them nowhere; it only types them in."""
    count = len(own_browser_queue(state))
    data = fill_data(state, 'This bookmark holds ' + str(count) + ' form(s). A broker missing from the list? Drag a fresh bookmark from the dashboard.')
    return 'javascript:' + urllib.parse.quote(fill_code(json.dumps(data)), safe="()[]{};:,=!<>+*/'?&|.-_~$@")


def anti_bot(page):
    """Which robot check a page has, if any: those refuse a browser that a program drives, whoever clicks them."""
    if page.get('captcha'):
        return page['captcha']
    return 'robot check' if re.search(CHALLENGE, page.get('text') or '', re.IGNORECASE) else ''


def leave_for_own_browser(state, request, reason):
    request['own_browser'] = reason
    records.log(request, 'Its form has a ' + reason + ' check, which refuses the helper\'s browser: left for your own browser (dashboard, Forms to do).')


class FormBrowser(browser.Browser):
    """A visible browser window that you work in. A page's own pop-up questions are left for you to answer."""

    def heard(self, event):
        if 'method' in event:
            self.events.append(event['method'])

    def run(self, expression, wait=15):
        got = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True}, tab=True, wait=wait)
        if 'exceptionDetails' in got:
            raise errors.Oops('The page would not let the helper read it.')
        return (got.get('result') or {}).get('value')

    def open(self, url):
        self.events = []
        if self.call('Page.navigate', {'url': url}, tab=True).get('errorText'):
            return False
        self.listen(browser.LOAD_WAIT, 'Page.loadEventFired')
        return True

    def read_fields(self, settle=8):
        """The page's fields. Many forms are built by scripts after the page loads, so it looks again for a few seconds."""
        until = time.monotonic() + settle
        while True:
            page = json.loads(self.run(COLLECT) or '{}')
            if page.get('fields') or time.monotonic() > until:
                return page
            self.listen(1)


def fill_page(window, state, request, ask=prompts.read_prompt, page=None):
    """Fill in the page the window shows now. Returns a few lines to tell you what happened."""
    broker, profile = state['brokers'][request['broker']], state['profile']
    page = page or window.read_fields()
    url = page.get('url', '')
    host = (urllib.parse.urlsplit(url).hostname or '')
    if not page.get('fields'):
        hint = ' The form may be inside a box from another site; fill that part in by hand.' if page.get('frames') else ''
        return ['No form fields on this page yet. If it is their privacy page, click through to the request form, then press Enter.' + hint]
    if not formcheck.form_host_allowed(url, broker, request.get('form_url', '')):
        if not ask('This page is on ' + host + ', which is not ' + broker['name'] + '\'s own site or a known privacy form service. Fill in your details here anyway? [y/N] ').strip().lower().startswith('y'):
            return ['Nothing was filled in on ' + host + '.']
    steps, left = plan(page['fields'], profile, request['body'])
    filled = window.run(APPLY + '(' + json.dumps(steps) + ')') or 0
    lines = ['Filled in ' + str(filled) + ' field' + 's' * (filled != 1) + ' (outlined green).']
    lines += ['  - ' + note for note in left]
    if page.get('captcha'):
        lines.append('  - There is a CAPTCHA (outlined orange): that one is yours.')
    if page.get('frames'):
        lines.append('  - Part of this page is a box from another site; the helper cannot fill that in. Check it.')
    return lines


CHOICES = ('\n  [d] I submitted it      [Enter] fill this page again (after "Next", or once you reach the form)'
           '\n  [s] skip for now       [n] it demands ID: carry on without the form       [q] stop\n> ')


def fill_forms(state, limit=10, match='', ask=prompts.read_prompt, window_class=FormBrowser):
    """Go through the forms waiting for you, one at a time. Returns the references you submitted."""
    person.need_profile(state)
    tracker.prepare_forms(state, limit, match)
    matching = [r for r in state['requests'].values() if records.form_waiting(r)
                and (not match or match.lower() in state['brokers'][r['broker']]['name'].lower())]
    waiting = [r for r in matching if not r.get('own_browser')][:max(0, limit)]
    yours = len([r for r in matching if r.get('own_browser')])
    if yours:
        print(str(yours) + ' form' + 's' * (yours != 1) + ' with a robot check wait for your own browser: open the dashboard, "Forms to do".')
    if not waiting:
        print('No forms are waiting for the helper.' + ('' if yours else ' Brokers that only take a form show up here after "letters", "forms" or "auto".'))
        return []
    print(str(len(waiting)) + ' form' + 's' * (len(waiting) != 1) + ' to go. A browser window will open; it has its own profile, apart from your everyday browser.\n'
          'For each form: the helper fills in what your letter already gives them. You check it, do the CAPTCHA, press their submit button, then come back here.')
    submitted = []
    with window_class(show=True, profile=storage.home() / 'form-browser') as window:
        for number, request in enumerate(waiting, 1):
            broker = state['brokers'][request['broker']]
            url = formcheck.request_form(state, request)
            print('\n[' + str(number) + '/' + str(len(waiting)) + '] ' + addresses.printable(broker['name']) + '  ' + request['ref'] + '\n' + url)
            if not url or not url.lower().startswith('https://') or not window.open(url):
                print('Their form page would not open. It stays on your forms page (outbox/forms.html).')
                continue
            tried = False
            while True:
                page = window.read_fields()
                reason = '' if tried else anti_bot(page)
                if reason:
                    print('This page has a ' + reason + ' check. Those refuse a browser that a program drives, however you click them,\n'
                          'so this one is for your own browser: the dashboard lists it under "Forms to do".')
                    choice = ask('  [Enter] leave it for your own browser      [t] try here anyway      [q] stop\n> ').strip().lower()
                    if choice == 'q':
                        return submitted
                    if choice != 't':
                        leave_for_own_browser(state, request, reason)
                        storage.save(state)
                        break
                    tried = True
                print('\n'.join(fill_page(window, state, request, ask, page)))
                page_text = (json.loads(window.run(COLLECT) or '{}').get('text') or '')
                if re.search(DONE_WORDS, page_text, re.IGNORECASE):
                    print('  (The page reads like a confirmation. If you submitted it, press d.)')
                choice = ask(CHOICES).strip().lower()
                if choice == 'd':
                    submitted += tracker.mark_sent(state, [request['ref']])
                    storage.save(state)
                    print('Recorded as submitted. ' + broker['name'] + ' has until ' + clock.day(request['due_at']) + ' to act.')
                    break
                if choice == 'n':
                    result = tracker.form_demands_id(state, request['ref'])
                    storage.save(state)
                    print(result['meaning'])
                    break
                if choice == 's':
                    break
                if choice == 'q':
                    return submitted
    return submitted
