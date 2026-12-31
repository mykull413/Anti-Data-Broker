"""The form helper: open each broker's form in a browser window, fill in what your letter already gives them, and
wait while you do the rest.

You are the person making the request, so you solve any CAPTCHA, check the form and press submit yourself. Nothing
is submitted for you, no CAPTCHA is touched, and nothing is filled in beyond the details you chose to use in forms:
your name, your emails, where you live (a street address, ZIP and phone only if you saved them), and the request
text. A field that wants more (birthday, ID) is left empty and pointed out to you. Details are filled in only on the broker's own site or a known privacy
form service, unless you say otherwise for that page."""

import json
import re
import urllib.parse

from . import clock, errors, formcheck, person, records, rounds, templates


# Read every visible field on the page, number it, and say what it seems to ask. Runs inside the page.
COLLECT = r'''(() => {
  // The page, and what its web components hold (a form or a box in one is not found by asking the page alone).
  const roots = [];
  const dig = root => { roots.push(root); for (const el of root.querySelectorAll('*')) if (el.shadowRoot && el.id !== 'fdb-helper') dig(el.shadowRoot); };
  dig(document);
  const all = what => roots.flatMap(root => [...root.querySelectorAll(what)]);
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  // A site that gives two boxes the same id ties every label for it to the first box. Each box then has the one just above it.
  const twinLabel = el => {
    if (!el.id || el.type === 'radio' || el.type === 'checkbox' || el.closest('label')) return '';
    const root = el.getRootNode(), same = what => [...root.querySelectorAll(what + '="' + CSS.escape(el.id) + '"]')];
    if (same('[id').length < 2) return '';
    const above = same('label[for').filter(l => l.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
    return above ? above.innerText : ''; };
  const own = el => {
    let t = twinLabel(el) || (el.labels && el.labels.length ? [...el.labels].map(l => l.innerText).join(' ') : '');
    const by = el.getAttribute('aria-labelledby');
    if (!t && by) t = by.split(/\s+/).map(id => (el.getRootNode().getElementById(id) || {}).innerText || '').join(' ');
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
  // A drop-down styled by Select2, Chosen, Selectize and the like hides the real list and shows a look-alike beside it.
  const behind = el => el.tagName === 'SELECT' && !el.multiple && el.parentElement && shown(el.parentElement);
  const boxed = 'input:not([type=hidden]), select, textarea, [role=combobox]';
  // A label wrapped up with another box is that box's, not this one's.
  const taken = (l, el, n) => { for (let a = l.parentElement; a && a !== n; a = a.parentElement) if (!a.contains(el) && a.querySelector(boxed)) return true; return false; };
  const near = el => { // the label of a drop-down built from scratch: often a <label> just above it, tied to nothing
    for (let n = el.parentElement, up = 0; n && up < 3; up++, n = n.parentElement) {
      const free = [...n.querySelectorAll('label')].filter(l => !l.contains(el) && !(l.control && l.control !== el) && !taken(l, el, n));
      const l = free.filter(l => l.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).pop() || (n.querySelectorAll(boxed).length < 2 ? free[0] : null); // the one above it, not the first on the form
      if (l) return txt(l.innerText).slice(0, 200); }
    return ''; };
  const beside = el => { // a question in plain text, for a Yes / No list with no label at all
    const before = el.previousElementSibling;
    if (before && !before.matches(boxed) && !before.querySelector(boxed) && txt(before.innerText)) return txt(before.innerText).slice(0, 200);
    for (let n = el.parentElement, up = 0; n && up < 4 && n.querySelectorAll(boxed).length < 2; up++, n = n.parentElement) {
      const c = n.cloneNode(true); c.querySelectorAll('select, input, script, style, [role=listbox]').forEach(x => x.remove());
      if (txt(c.textContent)) return txt(c.textContent).slice(0, 200);
      const b = n.previousElementSibling; if (b && !b.matches(boxed) && !b.querySelector(boxed) && txt(b.innerText)) return txt(b.innerText).slice(0, 200); }
    return ''; };
  const yesNo = el => ['yes', 'no'].every(w => [...el.options].some(o => txt(o.text).toLowerCase().indexOf(w) === 0));
  // A box's hidden name as words: "streetAddress" and "street_address" are "street Address", "email2" is "email 2".
  const spaced = s => txt(String(s || '').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/([a-z])(\d)/gi, '$1 $2').replace(/[^\p{L}\d]+/gu, ' ')).replace(/\buser name\b/i, 'username');
  // The words a box shows above or before it, when they are no <label> of its own. They say more than its hidden name.
  const seenBy = (el, ups = 3) => { if (el.tagName === 'SELECT' || ['checkbox', 'radio', 'file'].includes(el.type)) return '';
    for (let n = el, up = 0; n && up < ups && (n === el || n.querySelectorAll(boxed).length < 2); up++, n = n.parentElement) { const b = n.previousElementSibling;
      if (b && (/^(?:H[1-6]|LEGEND|HR)$/.test(b.tagName) || b.matches(boxed) || b.querySelector(boxed + ', [aria-haspopup=listbox]'))) return ''; // a heading is about more than this box
      const t = b ? txt(b.innerText) : ''; if (t) return t.length <= 60 ? t : ''; }
    return ''; };
  const named = el => { const l = own(el); return el.tagName === 'SELECT' && yesNo(el) && /^(?:$|\W*(?:please )?(?:select|choose|pick)\b)/i.test(l) ? near(el) || beside(el) || l : l || near(el) || seenBy(el); };
  const showing = el => { // what a drop-down built from scratch shows now: some keep it outside the box you type in
    if (el.tagName !== 'INPUT') return txt(el.innerText);
    for (let n = el, up = 0; n && up < 5; up++, n = n.parentElement) { const t = n === el ? txt(el.value) : n.querySelector('label') || n.querySelectorAll(boxed).length > 1 ? '' : txt(n.innerText); if (t) return t.slice(0, 200); }
    return ''; };
  // Whether an answer was picked, by you or by an earlier press of the button, and did not come with the page.
  const chosen = el => !!el.__fdbSet || (el.tagName === 'SELECT' ? el.selectedIndex !== Math.max(0, [...el.options].findIndex(o => o.defaultSelected)) : !!el.checked && !el.defaultChecked);
  // A box you cannot type in may still be a drop-down: a click on it opens the list.
  const opens = el => el.tagName === 'INPUT' && el.readOnly && ['text', 'search', ''].includes(el.type) && (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-haspopup') === 'listbox' || /^\W*(?:please )?(?:select|choose|pick)\b/i.test(el.placeholder));
  // An email address the site already put in a box you cannot change (often the one its link went to).
  const locked = all('input').filter(el => (el.disabled || el.readOnly) && el.type !== 'hidden' && shown(el) && /^\S+@\S+\.\S+$/.test(txt(el.value))).map(el => txt(el.value).toLowerCase());
  const ticks = '[role=checkbox]:not(input), [role=radio]:not(input)';
  for (const el of all('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (!el.disabled && shown(el) && opens(el)) {
      window.__fdb.push(el);
      fields.push({i: window.__fdb.length - 1, tag: 'combo', type: 'combo', name: el.name || el.id || '', label: (el.labels && el.labels.length ? own(el) : near(el)) || own(el), group: '', required: el.required || el.getAttribute('aria-required') === 'true',
                   filled: !!el.value, options: [], values: [], shows: txt(el.value), chosen: true, combo: true});
      continue; }
    if (el.getAttribute('aria-hidden') === 'true' && el.previousElementSibling && el.previousElementSibling.matches(ticks)) continue; // the hidden half of a tick box drawn by the page
    if (['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search'].includes(type) || el.disabled || el.readOnly || !(shown(el) || behind(el))) continue;
    window.__fdb.push(el);
    const select = el.tagName === 'SELECT', role = (el.getAttribute('role') || '').toLowerCase();
    const combo = !select && (role === 'combobox' || el.getAttribute('aria-autocomplete') === 'list' || el.getAttribute('aria-haspopup') === 'listbox');
    fields.push({i: window.__fdb.length - 1, tag: el.tagName.toLowerCase(), type: type, name: el.name || el.id || '',
                 label: (named(el) || spaced(el.name || el.id)).replace(/^select in (?=\S)/i, ''), group: (type === 'radio' || type === 'checkbox') ? question(el) : '',
                 required: el.required || el.getAttribute('aria-required') === 'true', filled: (type === 'checkbox' || type === 'radio') ? el.checked : select ? el.selectedIndex > 0 : !!el.value,
                 holds: /^\S+@\S+\.\S+$/.test(txt(el.value)) ? txt(el.value).toLowerCase() : '',
                 options: select ? [...el.options].map(o => txt(o.text)) : [], values: select ? [...el.options].map(o => txt(o.value)) : [],
                 shows: select ? txt((el.options[el.selectedIndex] || {}).text) : combo ? showing(el) : '', chosen: combo || chosen(el), combo: combo});
  }
  // Tick boxes built from scratch: a button that says whether it is ticked. Never one that could send the form.
  for (const el of all(ticks)) {
    if (el.tagName === 'BUTTON' && el.type !== 'button' || el.tagName === 'A' || el.disabled || el.closest('[aria-disabled=true]') || !shown(el) || el.querySelector('input')) continue;
    const type = el.getAttribute('role'), filled = el.getAttribute('aria-checked') === 'true';
    if ([...(el.closest('label') || el.parentElement).querySelectorAll('input')].some(x => x.type === type && window.__fdb.includes(x))) continue; // its real box is on the list already
    window.__fdb.push(el);
    fields.push({i: window.__fdb.length - 1, tag: 'input', type: type, name: '', label: own(el) || txt(el.innerText) || txt((el.nextElementSibling || {}).innerText).slice(0, 200), group: type === 'radio' || el.closest('fieldset, [role=group]') ? question(el) : '',
                 required: el.getAttribute('aria-required') === 'true', filled: filled, holds: '', options: [], values: [], shows: '', chosen: filled, combo: false});
  }
  // Drop-downs built from scratch: a box you click that pops up a list. Their choices only exist once it is open.
  for (const el of all('[role=combobox], [aria-haspopup=listbox]')) {
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) || el.querySelector('input, select, textarea') || el.closest('[aria-disabled=true]') || !shown(el)) continue;
    if (window.__fdb.some(f => f.contains && (f.contains(el) || el.contains(f)))) continue;
    window.__fdb.push(el);
    const label = own(el), shows = txt(el.innerText), above = near(el) || seenBy(el, 6);
    fields.push({i: window.__fdb.length - 1, tag: 'combo', type: 'combo', name: el.id || '', label: (label && label !== shows ? label : above) || label,
                 group: '', required: el.getAttribute('aria-required') === 'true' || /(?:^|[^t] )\(?required\)?$|\*$/i.test(above || label), filled: false, options: [], values: [], shows: showing(el), chosen: true, combo: true});
  }
  // A plain button or box that says "Select state" and opens a list, with nothing in the page to say it is a drop-down.
  // Only for a state or a country, never one that sends the form, and not the country switch at the top or bottom of a site.
  for (const el of all('button, [role=button], [tabindex], [aria-haspopup]')) {
    if (['INPUT', 'SELECT', 'TEXTAREA', 'A'].includes(el.tagName) || el.tagName === 'BUTTON' && el.type !== 'button' || el.disabled || el.closest('header, footer, nav, a, [aria-disabled=true]') || !shown(el) || el.querySelector('input, select, textarea, button')) continue;
    const shows = txt(el.innerText), label = near(el) || own(el) || shows;
    if (!/^\W*(?:please )?(?:select|choose|pick)\b/i.test(shows) || shows.length > 60 || !/\b(?:state|province|country)\b/i.test(label + ' ' + shows)) continue;
    if (window.__fdb.some(f => f.contains(el) || el.contains(f))) continue;
    window.__fdb.push(el);
    fields.push({i: window.__fdb.length - 1, tag: 'combo', type: 'combo', name: el.id || '', label: /\b(?:state|province|country)\b/i.test(label) ? label : shows, group: '', required: /\*$/.test(label), filled: false, options: [], values: [], shows: shows, chosen: false, combo: true});
  }
  const kinds = [['Cloudflare', 'iframe[src*="challenges.cloudflare"], iframe[src*="turnstile"], .cf-turnstile, #challenge-form, #cf-challenge-running'],
                 ['hCaptcha', 'iframe[src*="hcaptcha"], .h-captcha'], ['reCAPTCHA', 'iframe[src*="recaptcha"], .g-recaptcha'], ['CAPTCHA', '[data-sitekey]']];
  const hit = kinds.find(k => all(k[1]).length);
  const captcha = hit ? hit[0] : '';
  // Boxes from another site big enough to hold a form. What is in them cannot be seen from here. Robot checks, ads, videos and maps are left out.
  const other = /captcha|turnstile|cloudflare|doubleclick|googlesyndication|googletagmanager|adservice|amazon-adsystem|criteo|taboola|outbrain|youtube|vimeo|facebook\.com|twitter\.com|\/maps/i;
  const boxes = [];
  for (const f of all('iframe')) {
    let u; try { u = new URL(f.src); } catch (e) { continue; }
    const r = f.getBoundingClientRect();
    if (!/^https?:$/.test(u.protocol) || u.origin === location.origin || other.test(u.href) || !shown(f) || r.width < 200 || r.height < 100) continue;
    if (!boxes.some(b => b.url === u.href)) boxes.push({url: u.href, origin: u.origin, host: u.hostname});
  }
  return JSON.stringify({url: location.href, fields: fields, captcha: captcha, boxes: boxes, locked: locked, text: txt(document.body ? document.body.innerText : '').slice(0, 3000)});
})()'''

# Put the chosen values in, the way typing would (so pages built with React and the like notice), and outline each
# field: green for filled in, orange for one that waits for you.
APPLY = r'''((plan) => {
  const setValue = (el, v) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v);
  };
  const seen = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const whole = el => { // the small box to type in that a list has inside it: the list around it
    for (let n = el, up = 0; n && up < 5; up++, n = n.parentElement) { const r = n.getBoundingClientRect(); if (r.width >= 100) return r.height < 120 ? n : el; }
    return el; };
  const outline = (el, colour) => { const box = el.tagName === 'INPUT' && el.getAttribute('role') === 'combobox' ? whole(el) : seen(el) && getComputedStyle(el).opacity !== '0' ? el : (el.nextElementSibling && seen(el.nextElementSibling) ? el.nextElementSibling : el.parentElement);
    if (box) box.style.outline = '3px solid ' + colour; };
  const choose = el => { // tell a styled look-alike that its hidden list changed
    const $ = window.jQuery, v = el.value;
    if ($) { try { $(el).trigger('change'); $(el).trigger('chosen:updated'); if ($.fn && $.fn.selectpicker) $(el).selectpicker('refresh'); } catch (e) {} }
    try { if (el.selectize) el.selectize.setValue(v, true); if (el.tomselect) el.tomselect.setValue(v, true); } catch (e) {} };
  const on = el => 'checked' in el ? el.checked : el.getAttribute('aria-checked') === 'true';
  let done = 0;
  const picks = [], ticked = [], drawn = [], dated = [];
  window.__fdbMissed = [];
  window.__fdbUnsure = [];
  window.__fdbOther = [];
  window.__fdbUnticked = [];
  for (const step of plan) {
    const el = (window.__fdb || [])[step.i];
    if (!el) continue;
    if (step.mark) { outline(el, '#f59e0b'); continue; }
    if (step.pick) { picks.push([el, step]); continue; }
    if ('check' in step && !('checked' in el)) { drawn.push([el, step]); continue; }
    el.focus();
    if ('check' in step) { if (on(el) !== step.check) el.click(); ticked.push([el, step]); }
    else {
      if ('option' in step) { el.selectedIndex = step.option; setValue(el, el.value); }
      else setValue(el, step.value);
      // Not after a click, which says all this itself: some forms take a second word of it for a second click, and untick the box.
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
    }
    if ('option' in step) choose(el);
    if ('option' in step || 'check' in step) el.__fdbSet = true;
    el.blur();
    outline(el, '#16a34a');
    done++;
    if (step.dates) dated.push([el, step]);
  }
  const c = document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile');
  if (c) { c.style.outline = '3px solid #f59e0b'; c.scrollIntoView({block: 'center'}); }
  if (!picks.length && !ticked.length && !drawn.length && !dated.length) return done;
  // Drop-downs built from scratch: open each one (or type into its search box), wait for its list, click the right choice.
  const norm = s => String(s || '').toLowerCase().replace(/\./g, '').replace(/\s+/g, ' ').trim();
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const press = e => { for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
    const E = t.indexOf('pointer') === 0 && window.PointerEvent ? PointerEvent : MouseEvent;
    e.dispatchEvent(new E(t, {bubbles: true, cancelable: true, view: window})); } };
  const listed = el => { const ids = ((el.getAttribute('aria-controls') || '') + ' ' + (el.getAttribute('aria-owns') || '')).split(/\s+/).filter(Boolean);
    let found = [];
    for (const id of ids) { const l = el.getRootNode().getElementById(id) || document.getElementById(id); if (l) found = found.concat([...l.querySelectorAll('[role=option]')]); }
    if (!found.length) found = [...new Set([document, el.getRootNode()])].flatMap(root => [...root.querySelectorAll('[role=option]')]);
    return [...new Set(found)].filter(seen); }; // some name the same list twice
  const best = (options, names, exact) => { const wanted = names.map(norm);
    return options.find(o => wanted.indexOf(norm(o.innerText)) >= 0)
      || !exact && options.find(o => wanted.some(w => w.length > 3 && norm(o.innerText).indexOf(w) === 0)) || null; };
  // A list that does not say it is one: whatever shows your choice, word for word, and was not there before the click. Never a link.
  const saying = step => { const wanted = step.pick.map(norm), roots = [...new Set([document, ...picks.map(p => p[0].getRootNode())])];
    const found = roots.flatMap(root => [...root.querySelectorAll('li, div, span, button, p, td, [role]')]).filter(e => (e.textContent || '').length < 60 && wanted.indexOf(norm(e.textContent)) >= 0 && seen(e) && !e.closest('a[href], label') && !(e.closest('button') || {type: 'button'}).type.match(/submit|reset/));
    return found.filter(e => !found.some(o => o !== e && e.contains(o))).sort((a, b) => wanted.indexOf(norm(a.textContent)) - wanted.indexOf(norm(b.textContent))); };
  // "I am: Customer, Employee, Authorized agent, Other" has no word for you but "Other". Not when any other choice may be you.
  const other = (options, [agents, you]) => { const said = options.map(o => norm(o.innerText)), agent = s => new RegExp(agents).test(s);
    return said.some(agent) && !said.some(s => !agent(s) && new RegExp(you).test(s)) && options[said.indexOf('other')] || null; };
  // A list whose choices are not known before it opens: a list of states counts only when it plainly is one, and a request goes by its words.
  // "Yes, I am submitting this for myself" is a Yes too, when it is the only one and says nothing more than that.
  const longer = (options, step) => { const those = options.filter(o => norm(o.innerText).split(/[^a-z]/)[0] === norm(step.pick[0]));
    return those.length === 1 && !new RegExp(step.longer).test(norm(those[0].innerText)) ? those[0] : null; };
  const fits = (options, step) => step.states && options.filter(o => step.states.indexOf(norm(o.innerText)) >= 0).length < 10 ? null
    : best(options, step.pick, step.exact) || (step.longer ? longer(options, step) : null) || (step.like || []).reduce((hit, [want, never]) => hit || options.find(o => new RegExp(want).test(norm(o.innerText)) && !new RegExp(never).test(norm(o.innerText))) || null, null);
  // A page may want the day first and say so only by marking your date of birth as wrong: write it another way until it does not.
  const wrong = el => el.getAttribute('aria-invalid') === 'true' || /(?:^|[\s-])(?:has-error|is-invalid|ng-invalid)(?![\w-])/.test(el.className);
  return (async () => {
    for (const [el, step] of dated) {
      await sleep(300);
      for (const date of wrong(el) ? step.dates.filter(d => d !== step.value).concat(step.value) : []) {
        el.focus(); setValue(el, date); for (const t of ['input', 'change']) el.dispatchEvent(new Event(t, {bubbles: true})); el.blur();
        await sleep(300);
        if (!wrong(el)) break; } }
    // Tick boxes drawn by the page, one at a time: such a page forgets the first of two clicks that come at once.
    for (const [el, step] of drawn) {
      await sleep(100);
      if (on(el) !== step.check) { el.click(); for (let wait = 0; wait < 10 && on(el) !== step.check; wait++) await sleep(50); }
      el.__fdbSet = true; outline(el, '#16a34a'); done++; ticked.push([el, step]); }
    for (const [el, step] of picks) {
      if (el.tagName !== 'INPUT' && step.pick.map(norm).indexOf(norm(el.innerText)) >= 0) { outline(el, '#16a34a'); done++; continue; } // its hidden list, filled in just now, set it
      const already = new Set(step.exact ? [] : saying(step));
      el.scrollIntoView({block: 'center'});
      el.focus();
      let came = false;
      if (step.open) press(el); // typing would hide the choices that do not start that way
      else if (el.tagName === 'INPUT' && !el.readOnly) { setValue(el, step.type || step.pick[0]); el.dispatchEvent(new Event('input', {bubbles: true})); }
      else press(el);
      let hit = null;
      for (let wait = 0; wait < 25 && !hit; wait++) { await sleep(100); const options = listed(el); came = came || options.length > 0;
        if (step.open && !came && wait === 4) el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true}));
        if (!step.open && el.tagName === 'INPUT' && !el.readOnly && (wait === 5 || wait === 10) && el.getAttribute('aria-expanded') !== 'true') { // typing did not open it: click it, then try the arrow key
          if (wait === 5) press(el); else el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true})); }
        if (step.open && came && wait > 7) wait = 25; // it is open, and nothing in it fits
        if (step.other && wait === 25) { hit = other(options, step.other); if (hit) window.__fdbOther.push(step.label); }
        hit = hit || fits(options, step) || (step.exact || step.open || wait < 2 ? null : saying(step).find(e => !already.has(e) && !el.contains(e)) || null); }
      if (hit) { hit.scrollIntoView({block: 'nearest'}); press(hit); await sleep(150); if (step.open) el.blur(); outline(el, '#16a34a'); done++; }
      else { el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
        if (el.tagName === 'INPUT' && !el.readOnly && !step.open) { setValue(el, ''); el.dispatchEvent(new Event('input', {bubbles: true})); }
        if (step.open) el.blur();
        outline(el, '#f59e0b'); (came && step.open ? window.__fdbUnsure : window.__fdbMissed).push(step.label || 'a drop-down'); }
    }
    if (ticked.length) await sleep(200);
    for (let again = 0; again < 2 * drawn.length; again++) { // a slow page still dropped one: tick it once more, by itself
      const lost = drawn.find(([el, step]) => el.isConnected && on(el) !== step.check);
      if (!lost) break;
      lost[0].click(); await sleep(400); }
    for (const [el, step] of ticked) if (el.isConnected && on(el) !== step.check) { // the page took it back: say so, rather than show it as done
      el.__fdbSet = false; done--; outline(el, '#f59e0b');
      window.__fdbUnticked.push(((el.labels && el.labels[0] || {}).innerText || el.value || 'a box').trim().slice(0, 90)); }
    return done;
  })();
})'''

DELETE = r'\b(?:delet|eras|remov)\w*|right to be forgotten'
OPT_OUT = r'do not (?:sell|share)|don.t (?:sell|share)|opt.?out|stop (?:selling|sharing)|limit (?:the )?(?:use|sale)|sale or sharing'
REQUEST_TYPE = r'\b(?:request|right)s?\b.{0,40}\b(?:type|kind|like|want|exercise|make|submit)\b|\btype of request\b|what (?:would|do) you|how can we help|which (?:right|request)'
SELF = r'\b(?:myself|my ?self|for me|my own|i am the (?:consumer|individual|data subject|person)|the data subject|consumer \(?(?:myself|me)\)?|self)\b'
YOU_MAYBE = r'\b(?:me|my|mine|myself|self|yourself|i|consumer|individual|person|subject|resident|visitor|user|public)\b'
AGENT = r'\bagent\b|on behalf|someone else|another person|authori[sz]ed|representative|parent|guardian|other than|\bnot\b'
WHO = r'\bwho\b|\brelationship\b|\bbehalf\b|\bare you\b|\bi am\b|submitting'
FREE_TEXT = r'\b(?:detail|request|message|comment|describe|description|additional|more information|explain|anything else|notes?|reason|question|inquiry|enquiry|information|tell us|how can we help|help you)'
A_LINK = r'linked.?in|(?<![a-z])urls?(?![a-z])|\b(?:web ?site|web ?page|facebook|instagram|twitter|(?:social media|profile) (?:link|page|handle|account|profile)s?)\b'
# A box for one more of the same ("2nd Email", "Third phone"), not a "third party".
ONE_MORE = r'\b(?:2nd|3rd|[4-9]th|second|third|fourth|fifth)\b(?!.part)'
AGAIN = r'\b(?:confirm|verify|repeat|re-?enter|re-?type)'
# A second email box for another address of yours ("Other email", "Alternate email address"), not "Confirm email".
OTHER_EMAIL = r'\b(?:other|additional|alternate|alternative|secondary|previous|old|another|2nd|3rd|[4-9]th|second|third(?!.part)|fourth|fifth)\b.{0,25}e-?mail|e-?mail.{0,15}\b(?:2|3|two|three)\b'
# The address to be taken off their lists ("Email address(es) to remove"): the one they know you by, never the one for replies.
EMAIL_TO_REMOVE = (r'\be-?mails?\b.{0,30}\b(?:to|should|be) (?:be )?(?:(?:remov|delet|eras|suppress)\w*|opt\w*.?out)\W*(?:optional|required)?\W*$'
                   r'|^\W*(?:remove|delete|erase|suppress|opt.?out)\W+(?:(?:this|these|the|my|your)\W+)?e-?mail')
# A drop-down that asks who the request is for. "On my own behalf" is you, whatever AGENT makes of its "on behalf".
MY_BEHALF = r'\bon (?:my|your) (?:own )?behalf\b|\bon behalf of (?:my|your) ?self\b'
CONSUMER = r'^\W*(?:(?:i am|as) )?(?:an? |the )?(?:individual |private )?(?:consumer|individual|data subject)\W*$'
# Asked with Yes and No: "Are you acting as an agency on behalf of a consumer?" is a no, "Is this request for yourself?" a yes.
# A question that is both ("yourself or someone else?"), or that also asks where you live or anything else, is left for you.
ASKS_AGENT = (r'\b(?:are you|is this|is the|was this)\b.{0,60}(?:\bagent\b|\bagency\b|\brepresentative\b|\bbehalf of\b|\bsome(?:one|body) else\b|\banother (?:person|individual|consumer)\b)'
              r'|^\W*(?:acting|submitting|filing)\b.{0,40}(?:\bagent\b|\bagency\b|\brepresentative\b|\bbehalf of\b|\bsome(?:one|body) else\b)')
ASKS_SELF = (r'\b(?:are you|is this|is the|was this)\b.{0,60}\byour ?self\b|^\W*(?:acting|submitting|filing)\b.{0,40}\byour ?self\b'
             r'|\bare you (?:a consumer|the (?:consumer|data subject|individual|person))\b(?!.s\b| (?:report|credit|protect))')
ASKS_MORE = (r'\bif\b|\bnot\b|\baware\b|\bauthori[sz]ed to\b|\bemploye|\bcontact|\bresid|\bcitizen|\blocated\b|\bliv(?:e|es|ing)\b|\bage\b|\bolder\b|\bover\b|\bminor\b|\bchild'
             r'|\bgovernment|\breporting\b|\bcertify|\bswear|\bperjury')
YES, NO = r'^\W*(?:yes|y|true)\b', r'^\W*(?:no|n|false)\b'
# A longer Yes or No that says something else as well, about an agent or where you live.
YES_BUT, NO_BUT = AGENT + '|' + ASKS_MORE, r'\bresid|\bcitizen|\blocated\b|\bliv(?:e|es|ing)\b|\bif\b'
# One Yes / No question for each thing you can ask for. Your letters ask them to delete and to stop selling, so those two get
# Yes, and the other two No. The question has to be the request itself: "Have you asked us to delete it before?" is not.
ASKED_FOR = (r'^\W*(?:\d+\W+)?(?:(?:would you like|do you (?:want|wish)|are you (?:asking|requesting)|i(?: am|.m)? (?:want|would like|wish|request|requesting|asking)|please|request|right|exercise (?:my|your) right)\b\W*'
             r'(?:(?:for )?(?:us|you)\b\W*)?(?:to\b\W*)?)?(?:the right to\b\W*)?')
ABOUT_YOU = r'(?:(?:my|your|the|all|of|personal|data|information|records?)\b\W*){0,5}'
REQUESTS = {
    'delete': ASKED_FOR + ABOUT_YOU + r'(?:delet|eras|remov)\w*',
    'opt out': ASKED_FOR + r'(?:opt\w*.?out\b|(?:do not|don.t|stop) (?:sell|shar)|limit (?:the )?(?:use|sale))',
    'correct': ASKED_FOR + ABOUT_YOU + r'(?:correct|rectif|fix|amend|update)\w*\b(?=.{0,40}\b(?:data|information|records?|details|mistakes?|errors?|inaccura\w*)\b|\W*$)',
    'know': ASKED_FOR + ABOUT_YOU + r'(?:(?:tell me|know|access|disclose|see|view|confirm)\b.{0,60}\b(?:data|information|records?|you (?:hold|have)|collect\w*)\b|(?:know|access|portability)\W*$|(?:provide|send|give|receive|get|obtain)\b.{0,20}\b(?:copy|what|categories)\b)'}
ASKS_ELSE = {'delete': r'\bcorrect|\brectif|\baccess|\bknow\b|\bcopy\b', 'opt out': r'\bcorrect|\brectif|\baccess|\bknow\b|\bcopy\b', 'correct': r'\bdelet|\beras|\bremov|\bopt\w*.?out', 'know': r'\bdelet|\beras|\bremov|\bopt\w*.?out|\bcorrect'}
NOT_PLAIN = r'\bif\b|\bunderstand|\baware\b|\balready\b|\bprevious|\bbefore\b|\bhave you (?:ever |asked|made|sent|submitted)|\baccounts?\b|\bresid|\bcertify|\bi agree|\bagent\b|\bbehalf of\b'
SAYS_NO = 'It says No to "{}". Change it to Yes if that is not what you want.'
# A list that only exists once it is open is asked for one of these, word for word.
SELF_WORDS = ['Myself', 'Self', 'For myself', 'Consumer', 'The consumer', 'I am the consumer', 'Individual', 'Data subject', 'The data subject', 'Consumer (myself)', 'Consumer (self)', 'On my own behalf']
ROLE = r'\brelationship\b|\bbehalf\b|\bi am\b|\bwho (?:are you|is)\b|\bagent\b|\bsubmitting\b'
# A box about someone who writes for you ("Agent email", "Name of authorized agent"): never yours to fill in.
AGENT_BOX = r'^\W*(?:authori[sz]ed )?(?:agent|representative)(?![a-z])|\bof (?:the |your )?(?:authori[sz]ed )?(?:agent|representative)(?![a-z])'
ATTEST = r'\b(?:certify|attest|declare|swear|affirm|penalty of perjury|i agree|i consent|i understand|i acknowledge|terms)\b'
# "I confirm I am a California resident": a form for one state's residents. Never ticked or answered for you.
RESIDENT = r'\breside(?:nt|nts|ncy|nce)\b'
NOT_FOR_YOU = 'This form may be only for residents of one place: "{}". Tick or answer it only if it is true; if it is not, '
NOT_DELETE = r'\bnot\b|correct|access|know'
MIDDLE = r'middle.?(?:name|initial)|\bm\.?i\.?(?!\w)|\bmname\b'
MIDDLE_INITIAL = r'initial|\bm\.?i\.?(?!\w)'
NAME_WORDS = r'first.?name|given.?name|last.?name|sur.?name|family.?name|full.?name'
FIRST = r'first|given|fname'
LAST = r'last|sur.?name|family|(?<!ful)lname'  # not the one in "fullname"
# A name split into boxes labelled only "First", "Middle" and "Last" (under a heading the box does not carry).
NAME_PART = r'^\W*(first|middle|last)\W*$'
COMPANY = r'company|business|employer|organi[sz]ation|agent'


# A state or province by its name and its code, so "Ohio" also picks "OH" from a list and the other way round.
REGIONS = {
    'Alabama': 'AL', 'Alaska': 'AK', 'Arizona': 'AZ', 'Arkansas': 'AR', 'California': 'CA', 'Colorado': 'CO', 'Connecticut': 'CT',
    'Delaware': 'DE', 'District of Columbia': 'DC', 'Florida': 'FL', 'Georgia': 'GA', 'Hawaii': 'HI', 'Idaho': 'ID', 'Illinois': 'IL',
    'Indiana': 'IN', 'Iowa': 'IA', 'Kansas': 'KS', 'Kentucky': 'KY', 'Louisiana': 'LA', 'Maine': 'ME', 'Maryland': 'MD',
    'Massachusetts': 'MA', 'Michigan': 'MI', 'Minnesota': 'MN', 'Mississippi': 'MS', 'Missouri': 'MO', 'Montana': 'MT', 'Nebraska': 'NE',
    'Nevada': 'NV', 'New Hampshire': 'NH', 'New Jersey': 'NJ', 'New Mexico': 'NM', 'New York': 'NY', 'North Carolina': 'NC',
    'North Dakota': 'ND', 'Ohio': 'OH', 'Oklahoma': 'OK', 'Oregon': 'OR', 'Pennsylvania': 'PA', 'Rhode Island': 'RI',
    'South Carolina': 'SC', 'South Dakota': 'SD', 'Tennessee': 'TN', 'Texas': 'TX', 'Utah': 'UT', 'Vermont': 'VT', 'Virginia': 'VA',
    'Washington': 'WA', 'West Virginia': 'WV', 'Wisconsin': 'WI', 'Wyoming': 'WY', 'Puerto Rico': 'PR', 'Guam': 'GU',
    'U.S. Virgin Islands': 'VI', 'American Samoa': 'AS', 'Northern Mariana Islands': 'MP',
    'Alberta': 'AB', 'British Columbia': 'BC', 'Manitoba': 'MB', 'New Brunswick': 'NB', 'Newfoundland and Labrador': 'NL',
    'Nova Scotia': 'NS', 'Ontario': 'ON', 'Prince Edward Island': 'PE', 'Quebec': 'QC', 'Saskatchewan': 'SK',
    'Northwest Territories': 'NT', 'Nunavut': 'NU', 'Yukon': 'YT'}
COUNTRIES = [
    ['United States', 'United States of America', 'USA', 'US', 'U.S.', 'U.S.A.', 'America'],
    ['Canada', 'CA', 'CAN'],
    ['United Kingdom', 'UK', 'U.K.', 'GB', 'Great Britain', 'Britain', 'England'],
    ['Australia', 'AU', 'AUS'],
    ['Brazil', 'Brasil', 'BR']]


def place_names(value, kind):
    """Every name a list may give your state (region) or country under, yours first."""
    value = ' '.join(str(value or '').split())
    if not value:
        return []
    key = value.lower().replace('.', '')
    if kind == 'region':
        for name, code in REGIONS.items():
            if key in (name.lower().replace('.', ''), code.lower()):
                return list(dict.fromkeys([value, name, code]))
    if kind == 'country':
        for names in COUNTRIES:
            if key in (n.lower().replace('.', '') for n in names):
                return list(dict.fromkeys([value] + names))
    return [value]


def region_words():
    return sorted({n.lower().replace('.', '') for n in REGIONS} | {c.lower() for c in REGIONS.values()})


def list_of_regions(options):
    """True for a list that is plainly states or provinces, whatever its label says."""
    known = {n.lower() for n in REGIONS} | {c.lower() for c in REGIONS.values()}
    return sum(' '.join(str(o).lower().replace('.', '').split()) in known for o in options) >= 10


def list_of_countries(options):
    """True for a list that is plainly countries: long, with the United States or Canada among them."""
    lowered = {' '.join(str(o).lower().split()) for o in options}
    return len(options) > 40 and bool(lowered & {'united states', 'united states of america', 'canada', 'usa'})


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


LINE_TWO = r'\b(?:line ?2|address ?2|address2|second line|apt|apartment|suite|unit|flat)\b'


def what_text_field(field):
    """What a text box wants, as read by what_box(). A box for one more of the same ("2nd Phone") is not yours to repeat
    the first one in: it says so, and is left empty."""
    want = what_box(field)
    if want in ('', 'body', 'other email', 'address line 2') or not re.search(ONE_MORE, field['label'].lower()):
        return want
    return 'a second ' + want


def what_box(field):
    """What a text box wants: 'first', 'last', 'name', 'email', 'city', 'region', 'country', 'body', or what else it
    asks for that the letter never gave (a phone number, an address, ...), or '' when it cannot tell."""
    label = (field['label'] + ' ' + field['name']).lower()
    if re.search(AGENT_BOX, label):
        return ''
    if re.search(OTHER_EMAIL, label):
        return 'other email'
    if field['type'] == 'email':
        return 'email'
    if re.search(MIDDLE, label):
        return 'middle initial' if re.search(MIDDLE_INITIAL, label) else 'middle'
    for part in (field['label'], field['name']):
        bare = re.match(NAME_PART, part.lower())
        if bare:
            return bare.group(1)
    asks = formcheck.asks_for(field['label'] or field['name'])
    if asks == 'name' or re.search(NAME_WORDS, label):
        if re.search(FIRST, label):
            return 'first'
        if re.search(LAST, label):
            return 'last'
        if re.search(COMPANY, label):
            return 'company name'
        return 'name'
    if asks == 'street address' and re.search(LINE_TWO, label):
        return 'address line 2'  # never the street a second time
    if asks:
        return asks
    if field['tag'] == 'textarea' and re.search(A_LINK, label) and not re.search(FREE_TEXT, label):
        return 'web address'  # "LinkedIn URL" in a big box is still not the place for your request
    if field['tag'] == 'textarea':  # a big box that asks for nothing else: the request goes in it
        return 'body'
    return ''


def pick_option(options, wanted, values=()):
    """The index of the option that is `wanted` (a place, or a list of the names it goes by), compared as words on
    the text each option shows and on the value behind it, or None. A whole match anywhere wins over a partial one."""
    names = [wanted] if isinstance(wanted, str) else list(wanted or [])
    names = [n for n in (' '.join(str(n).lower().replace('.', '').split()) for n in names) if n]
    if not names:
        return None
    norm = lambda o: ' '.join(str(o).lower().replace('.', '').split())
    shown, behind = [norm(o) for o in options], [norm(v) for v in values]
    for name in names:
        for index, option in enumerate(shown):
            if option == name or index < len(behind) and behind[index] == name:
                return index
    for name in names:
        for index, option in enumerate(shown):
            if len(name) > 3 and option.startswith(name) or len(option) > 3 and name.startswith(option):
                return index
    return None


def month_in(option):
    """The month an option names (April, Apr, 04 - April), or 0."""
    return next((n + 1 for word in re.findall('[a-z]{3,}', option.lower()) for n, month in enumerate(person.MONTHS) if month.startswith(word)), 0)


def date_part(options):
    """'month', 'day' or 'year' for a list that holds nothing else, going by its choices, or ''."""
    numbers = {int(o) for o in (o.strip() for o in options) if re.fullmatch(r'\d{1,2}|(?:19|20)\d\d', o)}
    if len({month_in(o) for o in options} - {0}) == 12 or numbers == set(range(1, 13)):
        return 'month'
    if numbers == set(range(1, 32)):
        return 'day'
    return 'year' if len([n for n in numbers if n > 1900]) >= 20 else ''


def birth_parts(fields):
    """The fields that ask for one part of your date of birth, by index. A list counts when its label says so, when it
    stands beside one that does, or when its years go back 80 years or more: "Day" alone could be any date."""
    found, run = {}, []
    for field in list(fields) + [{'i': None, 'tag': '', 'type': '', 'label': '', 'name': '', 'options': []}]:
        label = (field['label'] + ' ' + field['name']).lower()
        said = [part for part, pattern in BIRTH_PARTS.items() if re.search(pattern, label)] if re.search(BIRTH, label) else []
        shape = date_part(field['options']) if field['tag'] == 'select' else ''
        if shape and shape not in [part for _, part, _ in run]:
            old = shape == 'year' and any(re.fullmatch(r'19\d\d', o.strip()) and int(o) <= int(clock.day(clock.now())[:4]) - 80 for o in field['options'])
            run.append((field['i'], shape, bool(re.search(BIRTH, label)) or old))
            continue
        if any(sure for _, _, sure in run):
            found.update({i: part for i, part, _ in run})
        run = []
        if field['tag'] in ('input', 'combo') and field['type'] not in ('checkbox', 'radio', 'file', 'date') and len(said) == 1:
            found[field['i']] = said[0]
    return found


def birth_option(options, part, birthday):
    """Which choice is your month, day or year."""
    mine = int(birthday.split('-')[('year', 'month', 'day').index(part)])
    for index, option in enumerate(options):
        if (int(option) if option.strip().isdigit() else month_in(option) if part == 'month' else -1) == mine:
            return index
    return None


def birth_words(part, birthday):
    """That part as a box may want it, the usual way first."""
    number = birthday.split('-')[('year', 'month', 'day').index(part)]
    name = person.MONTHS[int(number) - 1].title() if part == 'month' else ''
    return ([name, name[:3]] if name else []) + [number, str(int(number))]


def select_wants(field):
    """What a drop-down asks for: by its label, else by what its choices plainly are."""
    label = field['label'].lower()
    want = formcheck.asks_for(field['label'], 'Select') or ('request' if re.search(REQUEST_TYPE, label) else 'who' if re.search(WHO, label) else '')
    if not want and field['options']:
        want = 'region' if list_of_regions(field['options']) else 'country' if list_of_countries(field['options']) else ''
    return '' if want in ('region', 'country') and re.search(ONE_MORE, label) else want  # "2nd State" is not for the same one again


def own_answer(label):
    """What you, writing for yourself, answer a Yes / No question about who the request is for: 'yes', 'no' or ''."""
    label = label.lower()
    yours = re.sub(MY_BEHALF, 'yourself', label)
    agent, own = bool(re.search(ASKS_AGENT, yours)), bool(re.search(ASKS_SELF, yours))
    if agent == own or re.search(ASKS_MORE, label) or any(re.search(r'\b' + name.lower() + r'\b', label) for name in REGIONS):
        return ''
    return 'no' if agent else 'yes'


def own_option(field, want):
    """The choice in a drop-down that says you write for yourself, or None when it is not plain."""
    options = [re.sub(MY_BEHALF, 'myself', o.lower()) for o in field['options']]
    yes, no = ([n for n, o in enumerate(options) if re.search(pattern, o)] for pattern in (YES, NO))
    if len(yes) == len(no) == 1:
        said = own_answer(field['label'])
        if said:
            return yes[0] if said == 'yes' else no[0]
    agents = [bool(re.search(AGENT, o)) for o in options]
    if want != 'who' and (not any(agents) or any(re.search(DELETE, o) or re.search(OPT_OUT, o) for o in options)):
        return None
    for pattern in (SELF, CONSUMER):
        for n, option in enumerate(options):
            if re.search(pattern, option) and not agents[n]:
                return n
    return None


PICKED = r'^\W*(?:(?:please )?(?:select|choose|pick)\b|$)'  # what a list shows before you pick: this, or nothing
WHAT_ARE_YOU = r'^\W*(?:i am(?: an?| the)?|who are you|what are you|(?:your )?relationship\b(?: (?:to|with) (?:us|the company|our company))?)\W*$'
RESIDENT_OF = r'\bresident of\W*$|^\W*(?:place of )?residen(?:t|ce|cy)\W*$'


def opened_list(field):
    """The step for a list whose choices only show once it is open, or None: which request this is, where you live (only
    from a list of all states) or who you are. False when an answer was picked already."""
    label = field['label'].lower()
    typed = field['tag'] != 'combo'
    if typed and (what_text_field(field) or re.search(AGENT_BOX, label)) or re.search(ASKS_MORE.replace(r'|\bresid', ''), label):
        return None
    step = {'i': field['i'], 'pick': [], 'label': field['label'][:90], 'open': True}
    if re.search(REQUEST_TYPE, label):
        step['like'] = [[DELETE, NOT_DELETE], [OPT_OUT, r'cookie']]
    elif re.search(RESIDENT_OF, label):  # which state, not whether you live in theirs
        step['states'] = region_words()
    elif typed and re.search(ROLE, label) and not re.search(RESIDENT, label):
        step.update(pick=SELF_WORDS, exact=True)
        if re.search(WHAT_ARE_YOU, label):
            step['other'] = [AGENT, YOU_MAYBE]
    else:
        return None
    return step if re.search(PICKED, str(field.get('shows') or '').lower()) else False


def request_kind(question):
    """Which request a Yes / No question stands for: 'delete', 'opt out', 'correct', 'know', or '' when it is not plainly one."""
    text = question.lower()
    if re.search(NOT_PLAIN, text) or len(re.findall(r'\byes\b', text)) > 1 or any(re.search(r'\b' + name.lower() + r'\b', text) for name in REGIONS):
        return ''
    return next((kind for kind, pattern in REQUESTS.items() if re.search(pattern, text) and not re.search(ASKS_ELSE[kind], text)), '')


def request_answers(fields):
    """The step for each Yes / No question about what you ask for, by field: None to leave it as it is, a text for a note.
    An answer you picked stays. No is only said on a form that can also be told Yes to deleting or opting out."""
    asked = {}  # one entry per question: its kind, its wording and its fields
    for f in fields:
        if f['type'] == 'radio' and (re.search(YES, f['label'].lower()) or re.search(NO, f['label'].lower())):
            key, question = 'radio ' + (f['name'] or f['group']), f['group']
        elif f['tag'] == 'combo' or f.get('combo') or f['tag'] == 'select' and all(sum(bool(re.search(p, o.lower())) for o in f['options']) == 1 for p in (YES, NO)):
            key, question = f['i'], f['label']
        else:
            continue
        entry = asked.setdefault(key, {'kind': '', 'question': '', 'fields': []})
        entry['fields'].append(f)
        if not entry['kind']:
            entry['kind'], entry['question'] = request_kind(question), question
    if not any(entry['kind'] in ('delete', 'opt out') for entry in asked.values()):
        return {}
    out = {}
    for entry in asked.values():
        if not entry['kind']:
            continue
        said = 'yes' if entry['kind'] in ('delete', 'opt out') else 'no'
        for f in entry['fields']:
            radio = f['type'] == 'radio'
            shown = [o['label'] for o in entry['fields'] if o['filled'] and o.get('chosen')] if radio else [f['shows']] if f.get('shows') and f.get('chosen') else []
            shown = [o.lower() for o in shown if re.search(YES, o.lower()) or re.search(NO, o.lower())]
            if shown:
                out[f['i']] = SAYS_NO.format(entry['question'][:90]) if said == 'yes' and re.search(NO, shown[0]) else None
            elif radio:
                out[f['i']] = {'i': f['i'], 'check': True} if re.search(YES if said == 'yes' else NO, f['label'].lower()) else None
            elif f['tag'] == 'select':
                out[f['i']] = {'i': f['i'], 'option': next(n for n, o in enumerate(f['options']) if re.search(YES if said == 'yes' else NO, o.lower()))}
            else:
                out[f['i']] = {'i': f['i'], 'pick': [said.capitalize()], 'type': said.capitalize(), 'label': f['label'][:90], 'exact': True}
    return out


def form_emails(profile):
    """(the address a form gets for replies, your other addresses). Replies go to the mailbox the tool reads, so a
    "confirm your email" or "deleted" lands where the dashboard sees it; the addresses brokers know you by are named
    in the request text, so they still search for them. A form with boxes for more addresses goes by email_boxes()."""
    contact = str(profile.get('email') or '').strip().lower()
    lookup = [e.lower() for e in person.lookup_emails(profile)]
    contact = contact or (lookup[0] if lookup else '')
    return contact, [e for e in lookup if e != contact]


def known_email(profile):
    """The address brokers know you by, for a form with nowhere to name it but its email box."""
    lookup = person.lookup_emails(profile)
    return (lookup[0] if lookup else str(profile.get('email') or '')).strip().lower()


def email_boxes(fields, wants, contact, known, lookup, locked=()):
    """(what the email box gets, what the boxes for more addresses get). With boxes for more, the first is the address brokers know
    you by and the next ones your others, in your order: never that first one again, nor one that already stands in the email box."""
    if 'other email' not in wants.values():
        return contact if 'body' in wants.values() else known, []
    there = {e.lower() for e in locked} | {f.get('holds') for f in fields if f['filled'] and wants.get(f['i']) == 'email'} - {'', None}
    return known, [e for e in lookup if e not in there | {known}]


def emails_to_remove(fields, wants, profile):
    """What each box for an address to remove gets: your addresses in your order, none twice, and '' once they run out.
    Boxes added to the first one ("+ Add another email") carry its name with the next number."""
    numberless = lambda f: re.sub(r'\d+', '#', f['name'])
    asked = [f for f in fields if wants.get(f['i']) == 'email' and re.search(EMAIL_TO_REMOVE, f['label'].lower())]
    more = {numberless(f) for f in asked} - {f['name'] for f in asked}
    boxes = [f for f in fields if f in asked or wants.get(f['i']) == 'email' and numberless(f) in more]
    there = {f.get('holds') for f in boxes if f['filled']}
    mine = [e for e in [e.lower() for e in person.lookup_emails(profile)] or [known_email(profile)] if e not in there]
    return {f['i']: mine.pop(0) if mine else '' for f in boxes if not f['filled']}, bool(boxes)


def text_boxes(fields):
    """What each typed box wants, by its index."""
    return {f['i']: what_text_field(f) for f in fields if f['type'] not in ('checkbox', 'radio', 'file') and f['tag'] in ('input', 'textarea')}


def plan(fields, profile, body, locked=()):
    """Decide what goes where. Returns the steps for the page, and what is left for you: a list of short notes.
    Only the details you chose to use in forms are ever filled in; anything else is pointed out and left empty."""
    profile = person.used_in(profile, 'forms')
    fields = [dict(f, label=formcheck.without_note(f['label'])) for f in fields]
    first, middle, last = name_parts(profile['name'])
    wants = text_boxes(fields)
    # No box to name your other addresses in: the email box gets the one they know you by, so they can find you.
    address, others = email_boxes(fields, wants, form_emails(profile)[0], known_email(profile), [e.lower() for e in person.lookup_emails(profile)], locked)
    removing, separate = emails_to_remove(fields, wants, profile)
    if separate and 'other email' not in wants.values():
        address = form_emails(profile)[0]  # the other email box is for their answer
    values = {'first': first, 'last': last, 'name': profile['name'], 'email': address,
              'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), 'body': body, **more_values(profile)}
    names = {kind: place_names(profile.get(kind, ''), kind) for kind in ('city', 'region', 'country')}
    steps, left, radios_set, body_box, more_emails = [], [], set(), None, -1
    parts, birthday = birth_parts(fields), profile.get('birthday')
    answers = request_answers(fields)
    for field in fields:
        label, group, kind = field['label'], field['group'], field['type']
        part = parts.get(field['i'])
        if part:  # one piece of your date of birth
            index = birth_option(field['options'], part, birthday) if birthday and field['tag'] == 'select' else None
            if index is not None:
                steps.append({'i': field['i'], 'option': index})
            elif birthday and (field['tag'] == 'combo' or field.get('combo')):
                if not field['filled']:
                    steps.append({'i': field['i'], 'pick': birth_words(part, birthday), 'type': birth_words(part, birthday)[0], 'label': label[:90]})
            elif birthday and field['tag'] == 'input':
                if not field['filled']:
                    steps.append({'i': field['i'], 'value': birth_words(part, birthday)[-2]})
            elif not field['filled']:
                left.append('It asks for part of your date of birth: "' + label[:60] + '". Fill it in only if you are willing to.')
                steps.append({'i': field['i'], 'mark': True})
            continue
        if field['i'] in answers:  # Yes or No to one of the things you can ask for
            answer = answers[field['i']]
            if isinstance(answer, str):
                if answer not in left:
                    left.append(answer)
                answer = {'i': field['i'], 'mark': True}
            if answer:
                steps.append(answer)
            continue
        if kind in ('checkbox', 'radio'):
            text = (label + ' ' + group).lower()
            option = label.lower()
            if re.search(RESIDENT, text):
                said = NOT_FOR_YOU.format((group or label)[:90]) + 'leave this form and choose "r".'
                if said not in left:  # one note for a Yes / No pair
                    left.append(said)
                steps.append({'i': field['i'], 'mark': True})
            elif kind == 'checkbox' and re.search(ATTEST, option):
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
        if field['tag'] == 'combo' or field.get('combo'):
            said = own_answer(label)
            if said or field['tag'] == 'combo' and re.search(ROLE, label.lower()) and not re.search(ASKS_MORE, label.lower()):
                if not field['filled']:
                    words = [said.capitalize()] if said else SELF_WORDS
                    steps.append({'i': field['i'], 'pick': words, 'type': words[0], 'label': label[:90], 'exact': True, **({'longer': YES_BUT if said == 'yes' else NO_BUT} if said else {})})
                continue
            step = opened_list(field)
            if step is not None:
                if step and step.get('states'):
                    step['pick'] = names['region']
                if step:
                    steps.append(step)
                continue
            want = select_wants(field) if field['tag'] == 'combo' else what_text_field(field)
            if want in ('region', 'country') and names[want]:
                if not field['filled']:
                    steps.append({'i': field['i'], 'pick': names[want], 'type': values[want], 'label': label[:90]})
                continue
            if field['tag'] == 'combo':
                if field['required'] or want:
                    left.append('Pick one yourself: "' + label[:90] + '"')
                    steps.append({'i': field['i'], 'mark': True})
                continue
        if field['tag'] == 'select':
            want = select_wants(field)
            index = own_option(field, want)
            if index is not None:
                steps.append({'i': field['i'], 'option': index})
                continue
            if field['filled'] and want in ('region', 'country', 'city'):
                index = pick_option(field['options'], names[want], field.get('values', ()))
                if index is not None:
                    continue  # already showing your place
            if want in ('region', 'country', 'city'):
                index = pick_option(field['options'], names[want], field.get('values', ()))
            elif want == 'request':
                index = next((n for n, o in enumerate(field['options']) if re.search(DELETE, o.lower())), None)
                index = index if index is not None else next((n for n, o in enumerate(field['options']) if re.search(OPT_OUT, o.lower())), None)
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
        if field['i'] in removing:
            if removing[field['i']]:
                steps.append({'i': field['i'], 'value': removing[field['i']]})
            continue
        if what in ('middle', 'middle initial'):
            if not field['filled'] and middle:  # its own box: the middle name goes there, never into "last name"
                steps.append({'i': field['i'], 'value': middle[0] if what == 'middle initial' else middle})
            continue
        if what == 'other email':  # each such box gets the next of your other addresses, and none twice
            if more_emails < 0 or not re.search(AGAIN, label.lower()):
                more_emails += 1
            values[what] = others[more_emails] if more_emails < len(others) else ''
            if values[what] and field['filled'] and field.get('holds') == known_email(profile):  # your main address, from an earlier press or their own guess
                field = dict(field, filled=False)
        if what == 'body':  # the request goes in the first such box only
            if body_box is not None:
                continue
            body_box = field['i']
        if what == 'date of birth' and profile.get('birthday'):
            if not field['filled']:
                steps.append({'i': field['i'], 'value': birthday_for(field, profile), **({} if kind == 'date' else {'dates': [person.birthday_as(profile, how) for how in ('dmy', 'mdy', 'iso')]})})
        elif what in values and values[what]:
            if not field['filled']:
                steps.append({'i': field['i'], 'value': values[what]})
        elif field['required'] and not field['filled']:
            left.append('It insists on ' + (what or '"' + label[:60] + '"') + ', which your letter never gave them. Fill it in only if you are willing to.')
            steps.append({'i': field['i'], 'mark': True})
    return steps, left


# The same plan as plan() above, for the "Fill this form" bookmark, which runs in your own browser. R holds the
# patterns above, so both read a form the same way; tests compare the two on the same fields.
# A date of birth split into boxes or lists for the month, the day and the year.
BIRTH = r'birth|(?<![a-z])dob|(?<![a-z])bday'
BIRTH_PARTS = {'month': r'month(?!s)|(?<![a-z])mm(?![a-z])', 'day': r'(?<!birth)day(?!s)|(?<![a-z])dd(?![a-z])', 'year': r'year(?!s)|yyyy|(?<![a-z])yy(?![a-z])'}
PLAN_JS = r'''
const t = s => String(s || '').toLowerCase().split(/\s+/).filter(Boolean).join(' ');
const has = (p, s) => new RegExp(p).test(s);
const asks = (label, kind) => { const text = t(label); let what = '';
  for (const a of R.asks) { if (has(a[1], text)) { what = a[0]; break; } }
  if (kind === 'Select') return ['identity document', 'photo of you', 'region', 'country'].indexOf(what) >= 0 ? what : '';
  return what; };
const whatText = f => { const want = whatBox(f);
  return ['', 'body', 'other email', 'address line 2'].indexOf(want) >= 0 || !has(R.oneMore, f.label.toLowerCase()) ? want : 'a second ' + want; };
const whatBox = f => { const label = (f.label + ' ' + f.name).toLowerCase();
  if (has(R.agentBox, label)) return '';
  if (has(R.otherEmail, label)) return 'other email';
  if (f.type === 'email') return 'email';
  if (has(R.middle, label)) return has(R.middleInitial, label) ? 'middle initial' : 'middle';
  for (const part of [f.label, f.name]) { const bare = new RegExp(R.namePart).exec(String(part || '').toLowerCase()); if (bare) return bare[1]; }
  const a = asks(f.label || f.name);
  if (a === 'name' || has(R.nameWords, label)) {
    if (has(R.first, label)) return 'first';
    if (has(R.last, label)) return 'last';
    if (has(R.company, label)) return 'company name';
    return 'name'; }
  if (a === 'street address' && has(R.lineTwo, label)) return 'address line 2';
  if (a) return a;
  if (f.tag === 'textarea' && has(R.aLink, label) && !has(R.freeText, label)) return 'web address';
  if (f.tag === 'textarea') return 'body';
  return ''; };
const nd = s => t(String(s).replace(/\./g, ''));
const pick = (options, wanted, values) => { const names = (Array.isArray(wanted) ? wanted : [wanted]).map(nd).filter(Boolean);
  if (!names.length) return null;
  const shown = options.map(nd), behind = (values || []).map(nd);
  for (const w of names) for (let n = 0; n < shown.length; n++) if (shown[n] === w || (n < behind.length && behind[n] === w)) return n;
  for (const w of names) for (let n = 0; n < shown.length; n++) { const o = shown[n]; if ((w.length > 3 && o.indexOf(w) === 0) || (o.length > 3 && w.indexOf(o) === 0)) return n; }
  return null; };
const listOfRegions = options => options.filter(o => R.regions.indexOf(nd(o)) >= 0).length >= 10;
const listOfCountries = options => { const l = options.map(t); return options.length > 40 && ['united states', 'united states of america', 'canada', 'usa'].some(c => l.indexOf(c) >= 0); };
const selectWants = f => { const l = f.label.toLowerCase();
  let want = asks(f.label, 'Select') || (has(R.requestType, l) ? 'request' : has(R.who, l) ? 'who' : '');
  if (!want && f.options.length) want = listOfRegions(f.options) ? 'region' : listOfCountries(f.options) ? 'country' : '';
  return (want === 'region' || want === 'country') && has(R.oneMore, l) ? '' : want; };
const firstOption = (options, test) => { for (let n = 0; n < options.length; n++) if (test(options[n].toLowerCase())) return n; return null; };
const ownAnswer = label => { const l = label.toLowerCase(), yours = l.replace(new RegExp(R.myBehalf, 'g'), 'yourself'), agent = has(R.asksAgent, yours), own = has(R.asksSelf, yours);
  return agent === own || has(R.asksMore, l) || R.places.some(p => has('\\b' + p + '\\b', l)) ? '' : agent ? 'no' : 'yes'; };
const ownOption = (f, want) => { const options = f.options.map(o => o.toLowerCase().replace(new RegExp(R.myBehalf, 'g'), 'myself')), at = p => options.map((o, n) => has(p, o) ? n : -1).filter(n => n >= 0);
  const yes = at(R.yes), no = at(R.no), said = yes.length === 1 && no.length === 1 ? ownAnswer(f.label) : '';
  if (said) return said === 'yes' ? yes[0] : no[0];
  if (want !== 'who' && (!at(R.agent).length || at(R.del).length || at(R.optOut).length)) return null;
  for (const p of [R.self, R.consumer]) { const n = firstOption(options, o => has(p, o) && !has(R.agent, o)); if (n !== null) return n; }
  return null; };
const openedList = f => { const l = f.label.toLowerCase(), typed = f.tag !== 'combo';
  if (typed && (whatText(f) || has(R.agentBox, l)) || has(R.asksMoreThanPlace, l)) return null;
  const step = {i: f.i, pick: [], label: f.label.slice(0, 90), open: true};
  if (has(R.requestType, l)) step.like = [[R.del, R.notDelete], [R.optOut, 'cookie']];
  else if (has(R.residentOf, l)) step.states = R.regions;
  else if (typed && has(R.role, l) && !has(R.resident, l)) { step.pick = R.selfWords; step.exact = true; if (has(R.whatAreYou, l)) step.other = [R.agent, R.youMaybe]; }
  else return null;
  return has(R.picked, String(f.shows || '').toLowerCase()) ? step : false; };
const requestKind = question => { const l = question.toLowerCase();
  if (has(R.notPlain, l) || (l.match(/\byes\b/g) || []).length > 1 || R.places.some(p => has('\\b' + p + '\\b', l))) return '';
  return Object.keys(R.requests).filter(k => has(R.requests[k], l) && !has(R.asksElse[k], l))[0] || ''; };
const requestAnswers = fields => { const asked = new Map(), yn = o => has(R.yes, o.toLowerCase()) || has(R.no, o.toLowerCase()), wants = e => e.kind === 'delete' || e.kind === 'opt out', out = {};
  for (const f of fields) { let key, question;
    if (f.type === 'radio' && yn(f.label)) { key = 'radio ' + (f.name || f.group); question = f.group; }
    else if (f.tag === 'combo' || f.combo || f.tag === 'select' && [R.yes, R.no].every(p => f.options.filter(o => has(p, o.toLowerCase())).length === 1)) { key = f.i; question = f.label; }
    else continue;
    if (!asked.has(key)) asked.set(key, {kind: '', question: '', fields: []});
    const e = asked.get(key); e.fields.push(f);
    if (!e.kind) { e.kind = requestKind(question); e.question = question; } }
  const all = [...asked.values()];
  if (!all.some(wants)) return out;
  for (const e of all) { if (!e.kind) continue; const said = wants(e) ? 'Yes' : 'No', p = said === 'Yes' ? R.yes : R.no;
    for (const f of e.fields) { const radio = f.type === 'radio';
      const shown = (radio ? e.fields.filter(o => o.filled && o.chosen).map(o => o.label) : f.shows && f.chosen ? [f.shows] : []).filter(yn);
      if (shown.length) out[f.i] = said === 'Yes' && has(R.no, shown[0].toLowerCase()) ? R.saysNo.replace('{}', () => e.question.slice(0, 90)) : null;
      else if (radio) out[f.i] = has(p, f.label.toLowerCase()) ? {i: f.i, check: true} : null;
      else if (f.tag === 'select') out[f.i] = {i: f.i, option: firstOption(f.options, o => has(p, o))};
      else out[f.i] = {i: f.i, pick: [said], type: said, label: f.label.slice(0, 90), exact: true}; } }
  return out; };
const monthIn = o => { for (const w of o.toLowerCase().match(/[a-z]{3,}/g) || []) { const n = R.months.findIndex(m => m.indexOf(w) === 0); if (n >= 0) return n + 1; } return 0; };
const datePart = options => { const numbers = new Set(options.map(o => o.trim()).filter(o => /^(?:\d{1,2}|(?:19|20)\d\d)$/.test(o)).map(Number));
  const to = n => numbers.size === n && [...numbers].every(x => x >= 1 && x <= n);
  if (new Set(options.map(monthIn).filter(Boolean)).size === 12 || to(12)) return 'month';
  if (to(31)) return 'day';
  return [...numbers].filter(n => n > 1900).length >= 20 ? 'year' : ''; };
const birthParts = fields => { const found = {}; let run = [];
  for (const f of fields.concat([{i: null, tag: '', type: '', label: '', name: '', options: []}])) { const label = (f.label + ' ' + f.name).toLowerCase(), birth = has(R.birth, label);
    const said = birth ? Object.keys(R.birthParts).filter(p => has(R.birthParts[p], label)) : [], shape = f.tag === 'select' ? datePart(f.options) : '';
    if (shape && !run.some(r => r[1] === shape)) {
      run.push([f.i, shape, birth || (shape === 'year' && f.options.some(o => /^19\d\d$/.test(o.trim()) && Number(o) <= new Date().getFullYear() - 80))]); continue; }
    if (run.some(r => r[2])) run.forEach(r => { found[r[0]] = r[1]; });
    run = [];
    if ((f.tag === 'input' || f.tag === 'combo') && ['checkbox', 'radio', 'file', 'date'].indexOf(f.type) < 0 && said.length === 1) found[f.i] = said[0]; }
  return found; };
const birthNumber = (part, iso) => iso.split('-')[['year', 'month', 'day'].indexOf(part)];
const birthOption = (options, part, iso) => { const n = options.findIndex(o => (/^\s*\d+\s*$/.test(o) ? Number(o) : part === 'month' ? monthIn(o) : -1) === Number(birthNumber(part, iso))); return n < 0 ? null : n; };
const birthWords = (part, iso) => { const number = birthNumber(part, iso), m = part === 'month' ? R.months[Number(number) - 1] : '', name = m && m[0].toUpperCase() + m.slice(1);
  return (name ? [name, name.slice(0, 3)] : []).concat([number, String(Number(number))]); };
const withoutNote = l => { const left = String(l || '').replace(new RegExp(R.note, 'gi'), ' '); return /[a-z]/i.test(left) ? left : String(l || ''); };
const plan = (all, V0, middle, locked) => { const fields = all.map(f => Object.assign({}, f, {label: withoutNote(f.label)})); const steps = [], left = [], radios = {}; let bodyBox = null, moreEmails = -1;
  const wants = fields.filter(f => ['checkbox', 'radio', 'file'].indexOf(f.type) < 0 && (f.tag === 'input' || f.tag === 'textarea')).map(whatText);
  const more = wants.indexOf('other email') >= 0, there = (locked || []).concat(fields.filter(f => f.filled && f.holds && f.tag === 'input' && whatText(f) === 'email').map(f => f.holds));
  const V = Object.assign({}, V0, {email: !more && wants.indexOf('body') >= 0 ? V0.email : V0['known email'],
    'other emails': (V0['lookup emails'] || []).filter(e => there.concat([V0['known email']]).indexOf(e) < 0)});
  const numberless = f => String(f.name || '').replace(/\d+/g, '#'), boxed = fields.filter(f => ['checkbox', 'radio', 'file'].indexOf(f.type) < 0 && (f.tag === 'input' || f.tag === 'textarea') && whatText(f) === 'email');
  const toRemove = boxed.filter(f => has(R.emailToRemove, f.label.toLowerCase())), added = toRemove.map(numberless).filter(n => !toRemove.some(f => f.name === n));
  const removeBoxes = boxed.filter(f => toRemove.indexOf(f) >= 0 || added.indexOf(numberless(f)) >= 0), listed = removeBoxes.filter(f => f.filled).map(f => f.holds), removing = {};
  const mine = ((V0['lookup emails'] || []).length ? V0['lookup emails'] : [V0['known email']]).filter(e => listed.indexOf(e) < 0);
  removeBoxes.filter(f => !f.filled).forEach(f => { removing[f.i] = mine.shift() || ''; });
  if (removeBoxes.length && !more) V.email = V0.email;
  const answers = requestAnswers(fields);
  const parts = birthParts(fields), iso = V.birth && V.birth.iso;
  for (const f of fields) { const label = f.label, group = f.group, kind = f.type, part = parts[f.i];
    if (part) { const index = iso && f.tag === 'select' ? birthOption(f.options, part, iso) : null; // one piece of your date of birth
      if (index !== null) steps.push({i: f.i, option: index});
      else if (iso && (f.tag === 'combo' || f.combo)) { if (!f.filled) steps.push({i: f.i, pick: birthWords(part, iso), type: birthWords(part, iso)[0], label: label.slice(0, 90)}); }
      else if (iso && f.tag === 'input') { if (!f.filled) steps.push({i: f.i, value: birthNumber(part, iso)}); }
      else if (!f.filled) { left.push('It asks for part of your date of birth: "' + label.slice(0, 60) + '". Fill it in only if you are willing to.'); steps.push({i: f.i, mark: true}); }
      continue; }
    if (f.i in answers) { let answer = answers[f.i]; // Yes or No to one of the things you can ask for
      if (typeof answer === 'string') { if (left.indexOf(answer) < 0) left.push(answer); answer = {i: f.i, mark: true}; }
      if (answer) steps.push(answer);
      continue; }
    if (kind === 'checkbox' || kind === 'radio') { const text = (label + ' ' + group).toLowerCase(), option = label.toLowerCase();
      if (has(R.resident, text)) { const said = R.notForYou.replace('{}', (group || label).slice(0, 90)) + 'leave this form and press "Form not for my state" in the dashboard.';
        if (left.indexOf(said) < 0) left.push(said); steps.push({i: f.i, mark: true}); }
      else if (kind === 'checkbox' && has(R.attest, option)) { left.push('Read and tick it yourself if it is true: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      else if (has(R.del, option) && !has(R.notDelete, option)) { steps.push({i: f.i, check: true}); if (kind === 'radio') radios[group] = 1; }
      else if (kind === 'checkbox' && has(R.optOut, option)) steps.push({i: f.i, check: true});
      else if (kind === 'radio' && has(R.self, option) && !has(R.agent, option) && has(R.who, text)) { steps.push({i: f.i, check: true}); radios[group] = 1; }
      else if (f.required && !f.filled && !(kind === 'radio' && radios[group])) { left.push('A choice for you: "' + (group || label).slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    const N = V.names || {};
    if (f.tag === 'combo' || f.combo) {
      const said = ownAnswer(label), l = label.toLowerCase();
      if (said || f.tag === 'combo' && has(R.role, l) && !has(R.asksMore, l)) { const words = said ? [said === 'yes' ? 'Yes' : 'No'] : R.selfWords;
        if (!f.filled) steps.push({i: f.i, pick: words, type: words[0], label: label.slice(0, 90), exact: true, ...(said ? {longer: said === 'yes' ? R.yesBut : R.noBut} : {})}); continue; }
      const step = openedList(f);
      if (step !== null) { if (step) { if (step.states) step.pick = N.region || []; steps.push(step); } continue; }
      const want = f.tag === 'combo' ? selectWants(f) : whatText(f);
      if ((want === 'region' || want === 'country') && N[want] && N[want].length) { if (!f.filled) steps.push({i: f.i, pick: N[want], type: V[want], label: label.slice(0, 90)}); continue; }
      if (f.tag === 'combo') { if (f.required || want) { left.push('Pick one yourself: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); } continue; } }
    if (f.tag === 'select') {
      const want = selectWants(f);
      let index = ownOption(f, want);
      if (index !== null) { steps.push({i: f.i, option: index}); continue; }
      if (f.filled && (want === 'region' || want === 'country' || want === 'city') && pick(f.options, N[want], f.values) !== null) continue;
      if (want === 'region' || want === 'country' || want === 'city') index = pick(f.options, N[want], f.values);
      else if (want === 'request') { index = firstOption(f.options, o => has(R.del, o)); if (index === null) index = firstOption(f.options, o => has(R.optOut, o)); }
      if (index !== null) steps.push({i: f.i, option: index});
      else if (f.required || want) { left.push('Pick one yourself: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    if (kind === 'file') { left.push('It wants a file uploaded ("' + label.slice(0, 60) + '"). If that is your ID, leave this form and press "Wants ID" in the dashboard.'); steps.push({i: f.i, mark: true}); continue; }
    const what = whatText(f);
    if (f.i in removing) { if (removing[f.i]) steps.push({i: f.i, value: removing[f.i]}); continue; }
    if (what === 'middle' || what === 'middle initial') { if (!f.filled && middle) steps.push({i: f.i, value: what === 'middle initial' ? middle[0] : middle}); continue; }
    if (what === 'other email') { if (moreEmails < 0 || !has(R.again, label.toLowerCase())) moreEmails++; V[what] = (V['other emails'] || [])[moreEmails] || ''; }
    const again = what === 'other email' && V[what] && f.filled && f.holds === V0['known email']; // your main address, from an earlier press or their own guess
    if (what === 'body') { if (bodyBox !== null) continue; bodyBox = f.i; }
    if (what === 'date of birth' && V.birth && V.birth.iso) { const l = (f.label + ' ' + f.name).toLowerCase();
      if (!f.filled) steps.push({i: f.i, value: f.type === 'date' || has('yyyy-mm-dd', l) ? V.birth.iso : has('dd?[/.-]mm?', l) ? V.birth.dmy : has('mm?[/.-]dd?', l) ? V.birth.mdy : V[what], ...(f.type === 'date' ? {} : {dates: [V.birth.dmy, V.birth.mdy, V.birth.iso]})}); }
    else if (Object.prototype.hasOwnProperty.call(V, what) && V[what]) { if (!f.filled || again) steps.push({i: f.i, value: V[what]}); }
    else if (what === 'body') steps.push({i: f.i, mark: true});
    else if (f.required && !f.filled) { left.push('It insists on ' + (what || '"' + label.slice(0, 60) + '"') + ', which your letter never gave them. Fill it in only if you are willing to.'); steps.push({i: f.i, mark: true}); }
  }
  return [steps, left]; };
'''

# The bookmark's own part: work out which broker this page belongs to, fill it in, and show a small box saying what
# is left for you. Everything it shows is set as text, never as HTML, and it sends nothing anywhere.
PANEL_JS = r'''
const fill = async entry => { // read this page or box, put the details in, and say what is left
  let page; try { page = JSON.parse(collect()); } catch (e) { page = {}; }
  const fields = page.fields || [], values = Object.assign({}, D.values, entry && entry.email ? {email: entry.email, 'known email': entry.email, 'other emails': [], 'lookup emails': []} : {}, {body: entry ? entry.body : ''});
  const r = plan(fields, values, D.middle, page.locked);
  let n = fields.length ? await apply(r[0]) : 0;
  const missed = window.__fdbMissed || [], unsure = window.__fdbUnsure || [], others = window.__fdbOther || [], unticked = window.__fdbUnticked || [];
  // Some lists of states are only filled in, or only appear, once a country is chosen: look again for those.
  if (r[0].some(s => 'option' in s || s.pick)) {
    const isState = f => (f.tag === 'select' || f.tag === 'combo' ? selectWants(f) : whatText(f)) === 'region';
    const done = new Set(r[0].filter(s => !s.mark).map(s => window.__fdb[s.i])), late = fields.filter(f => isState(f) && !f.filled && !done.has(window.__fdb[f.i])).map(f => f.label.slice(0, 90));
    for (let look = 0; look < (late.length ? 6 : 1); look++) { await new Promise(w => setTimeout(w, 400));
      let now; try { now = JSON.parse(collect()).fields; } catch (e) { break; }
      const steps = plan(now, values, D.middle, page.locked)[0].filter(s => !s.mark && !('check' in s) && !done.has(window.__fdb[s.i]) && isState(now.filter(f => f.i === s.i)[0]));
      if (!steps.length) continue;
      n += await apply(steps); (window.__fdbMissed || []).forEach(label => missed.push(label));
      late.forEach(label => { const at = r[1].indexOf('Pick one yourself: "' + label + '"'); if (at >= 0) r[1].splice(at, 1); });
      break; } }
  missed.forEach(label => r[1].push('Pick one yourself: "' + label + '" (its list would not open for the helper)'));
  others.forEach(label => r[1].push('It chose "Other" for "' + label + '", as no choice there is plainly you. Change it if another one fits.'));
  unsure.forEach(label => r[1].push('Pick one yourself: "' + label + '" (none of its choices is plainly yours)'));
  unticked.forEach(label => r[1].push('Tick it yourself: "' + label + '" (it did not stay ticked)'));
  return {fields: fields.length, n: n, left: r[1], captcha: page.captcha || '', boxes: page.boxes || [], origin: self.origin}; };
// Inside a box on the page (the browser button only): no panel here, the page itself asks for this. A hidden box is left alone.
if (D.part) { self.__fdbPart = ref => innerWidth < 150 || innerHeight < 50 ? null : fill(D.forms.filter(e => e.ref === ref)[0] || null); return; }
const regDom = h => { const p = String(h).toLowerCase().replace(/^\.+|\.+$/g, '').split('.');
  return (p.length > 2 && p[p.length - 1].length === 2 && ['co', 'com', 'org', 'net', 'gov', 'ac'].indexOf(p[p.length - 2]) >= 0 ? p.slice(-3) : p.slice(-2)).join('.'); };
const bare = u => String(u || '').split(/[?#]/)[0].toLowerCase().replace(/\/+$/, '');
const here = bare(location.href), dom = regDom(location.hostname);
const score = e => (e.url && here.indexOf(bare(e.url)) === 0 ? 2 : 0) + (e.domains.indexOf(dom) >= 0 ? 1 : 0);
const scores = D.forms.map(score), best = Math.max.apply(null, [0].concat(scores));
const opened = D.opened && D.opened.ref && Date.now() / 1000 - D.opened.at < 10800 ? D.forms.filter(e => e.ref === D.opened.ref)[0] || null : null;
const matched = best > 0 && scores.filter(s => s === best).length === 1 ? D.forms[scores.indexOf(best)] : opened;
const old = document.getElementById('fdb-helper'); if (old) old.remove();
const host = document.createElement('div'); host.id = 'fdb-helper';
host.style.cssText = 'all:initial;position:fixed;top:12px;right:12px;z-index:2147483647';
const root = host.attachShadow({mode: 'open'}); document.documentElement.appendChild(host);
const el = (tag, css, text) => { const e = document.createElement(tag); if (css) e.style.cssText = css; if (text) e.textContent = text; return e; };
// Ask the button's own background to fill the boxes on this page it may enter, or first to ask you about one site.
const background = message => !D.button ? Promise.resolve({}) : Promise.race([
  chrome.runtime.sendMessage(message).catch(() => ({})), new Promise(r => setTimeout(() => r({}), message.allow ? 120000 : 20000))]).then(a => a || {});
// A box whose address sends the browser on to another site: allowing the first does not let the button into the second.
const moves = /^interfaces\.zapier\.com$/, tried = [];
// While it fills in, a card covers the page and your mouse and keys do not reach it: a move or a click closes the list it has
// just opened. Its own clicks are not yours (isTrusted), so they pass. It goes away by itself after 20 seconds, whatever happens.
const cover = () => {
  const sheet = el('div', 'position:fixed;inset:0;cursor:progress;display:flex;align-items:center;justify-content:center;font:16px/1.4 system-ui,Segoe UI,sans-serif');
  const card = el('div', 'visibility:hidden;color:#16181d;background:#fff;border:2px solid #1f5fd6;border-radius:12px;padding:18px 26px;text-align:center;box-shadow:0 8px 32px rgba(0,0,0,.35)');
  card.append(el('b', '', 'Filling in the form...'), el('div', 'color:#5d6472;font-size:14px;margin-top:4px', 'Your mouse works again in a few seconds.'));
  sheet.append(card); root.append(sheet);
  const kinds = ['mousemove', 'mouseover', 'mouseout', 'mouseenter', 'mouseleave', 'mousedown', 'mouseup', 'click', 'dblclick', 'contextmenu', 'wheel', 'touchstart', 'touchmove', 'touchend',
    'pointermove', 'pointerover', 'pointerout', 'pointerenter', 'pointerleave', 'pointerdown', 'pointerup', 'keydown', 'keypress', 'keyup'];
  const stop = e => { if (!e.isTrusted || e.ctrlKey || e.metaKey || e.altKey || /^F\d/.test(e.key || '')) return; e.stopImmediatePropagation(); if (e.cancelable) e.preventDefault(); };
  kinds.forEach(k => window.addEventListener(k, stop, {capture: true, passive: false}));
  const show = setTimeout(() => { card.style.visibility = 'visible'; sheet.style.background = 'rgba(15,23,42,.35)'; }, 250); // a form with only boxes to type in is done before that
  const off = () => { clearTimeout(show); clearTimeout(late); kinds.forEach(k => window.removeEventListener(k, stop, {capture: true})); sheet.remove(); };
  const late = setTimeout(off, 20000);
  return off; };
const run = async entry => {
  root.innerHTML = '';
  const uncover = cover();
  let page, parts;
  try { page = await fill(entry); parts = ((await background({boxes: entry ? entry.ref : ''})).parts || []).filter(Boolean); } finally { uncover(); }
  const all = [page].concat(parts), reached = parts.map(p => p.origin), waiting = [];
  all.forEach(p => p.boxes.forEach(b => { if (reached.indexOf(b.origin) < 0 && !waiting.some(w => w.origin === b.origin)) waiting.push(b); }));
  show(entry, {fields: all.reduce((s, p) => s + p.fields, 0), n: all.reduce((s, p) => s + p.n, 0), captcha: (all.filter(p => p.captcha)[0] || {}).captcha,
    left: all.reduce((l, p) => l.concat(p.left.filter(note => l.indexOf(note) < 0)), []), waiting: waiting});
};
const show = (entry, page) => {
  const n = page.n;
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
  const again = D.button ? 'browser button' : 'bookmark';
  if (!page.fields) say(page.waiting.length ? 'No form fields on the page itself. The form may be in the box below.' : 'No form fields here yet. Click through to their request form, then click the ' + again + ' again.');
  else {
    if (entry && entry.email) say('This form is for ' + entry.email + ' only.', 'font-weight:600');
    say('Filled in ' + n + ' field' + (n === 1 ? '' : 's') + ' (outlined green).', 'color:#147a3d;font-weight:600');
    if (!entry) say('Pick the broker above to fill in the request text.', 'color:#a15c00');
    page.left.forEach(note => say('• ' + note, 'color:#a15c00'));
    if (page.captcha) say('• ' + page.captcha + ' check (outlined orange): that one is yours.', 'color:#a15c00');
    say('Check it, press their submit button, then press "Submitted" in the dashboard.', 'color:#5d6472;margin-top:8px');
  }
  page.waiting.forEach(b => { // a box from another site: enter it only if you say so, or open it as a page of its own
    const part = el('div', 'margin:8px 0;padding:8px;border:1px solid #e0b060;border-radius:8px');
    part.append(el('div', 'color:#a15c00', 'Part of this page is a box from another site: ' + b.host));
    if (tried.indexOf(b.origin) >= 0) part.append(el('div', 'margin-top:4px', 'You allowed it, but the button still cannot reach the form in it. Open it with the link below.'));
    else if (D.button && b.url.indexOf('https:') === 0 && !moves.test(b.host)) {
      const go = el('button', 'margin:6px 0;padding:6px 10px;border:0;border-radius:6px;background:#1f5fd6;color:#fff;font:inherit;cursor:pointer', 'Fill in the box from ' + b.host);
      go.onclick = async e => { if (!e.isTrusted) return;
        go.disabled = true; go.textContent = 'Your browser asks if you allow it...';
        const answer = await background({allow: b.origin});
        if (answer.allowed) { tried.push(b.origin); return run(entry); }
        go.disabled = false; go.textContent = 'Fill in the box from ' + b.host;
        said.textContent = 'Not allowed, so it was left alone. You can still open it on its own, or fill it in by hand.'; };
      part.append(go);
    }
    const own = el('a', 'display:block;color:#1f5fd6', 'Open that box in a tab of its own'); own.href = b.url; own.target = '_blank'; own.rel = 'noopener';
    const said = el('div', 'color:#5d6472;font-size:12px', 'If it opens in its own tab, click the ' + again + ' again there.');
    part.append(own, said); box.append(part); });
  if (D.note) say(D.note, 'color:#5d6472;font-size:12px;margin-top:8px');
  root.append(box);
};
run(matched);
'''


def bookmark_patterns():
    """The patterns plan() reads a form with, for the bookmark's copy of it."""
    return {'picked': PICKED, 'residentOf': RESIDENT_OF, 'whatAreYou': WHAT_ARE_YOU, 'youMaybe': YOU_MAYBE, 'asksMoreThanPlace': ASKS_MORE.replace(r'|\bresid', ''), 'note': formcheck.NOTE_ON_IT, 'asks': [list(pair) for pair in formcheck.ASKS], 'del': DELETE, 'optOut': OPT_OUT, 'requestType': REQUEST_TYPE,
            'self': SELF, 'agent': AGENT, 'myBehalf': MY_BEHALF, 'consumer': CONSUMER, 'asksAgent': ASKS_AGENT, 'asksSelf': ASKS_SELF, 'asksMore': ASKS_MORE, 'yes': YES, 'no': NO, 'yesBut': YES_BUT, 'noBut': NO_BUT,
            'requests': REQUESTS, 'asksElse': ASKS_ELSE, 'notPlain': NOT_PLAIN, 'saysNo': SAYS_NO, 'selfWords': SELF_WORDS, 'role': ROLE, 'places': [name.lower() for name in REGIONS], 'who': WHO, 'freeText': FREE_TEXT, 'aLink': A_LINK, 'otherEmail': OTHER_EMAIL, 'emailToRemove': EMAIL_TO_REMOVE, 'oneMore': ONE_MORE, 'again': AGAIN, 'agentBox': AGENT_BOX, 'birth': BIRTH, 'birthParts': BIRTH_PARTS, 'months': person.MONTHS, 'attest': ATTEST, 'resident': RESIDENT, 'notForYou': NOT_FOR_YOU, 'notDelete': NOT_DELETE,
            'middle': MIDDLE, 'middleInitial': MIDDLE_INITIAL, 'lineTwo': LINE_TWO, 'nameWords': NAME_WORDS, 'first': FIRST, 'last': LAST, 'namePart': NAME_PART, 'company': COMPANY,
            'regions': region_words()}


def more_values(profile):
    """A street address, ZIP, phone number, advertising ID and date of birth, for the boxes that ask for them, if you saved them for forms."""
    return {'street address': profile.get('street', ''), 'postal code': profile.get('postcode', ''), 'phone number': profile.get('phone', ''),
            'advertising ID': profile.get('ad_id', ''),
            'date of birth': person.birthday_as(profile, 'local'),
            'birth': {how: person.birthday_as(profile, how) for how in ('iso', 'mdy', 'dmy')} if profile.get('birthday') else {}}


def birthday_for(field, profile):
    """Your date of birth the way this box wants it: a date picker takes 1980-04-23, and a box that shows its own
    pattern (MM/DD/YYYY, DD/MM/YYYY) gets that one; otherwise the way it is written where you live."""
    label = (field['label'] + ' ' + field['name']).lower()
    how = ('iso' if field['type'] == 'date' or re.search('yyyy-mm-dd', label) else 'dmy' if re.search('dd?[/.-]mm?', label)
           else 'mdy' if re.search('mm?[/.-]dd?', label) else 'local')
    return person.birthday_as(profile, how)


def bookmark_values(profile):
    profile = person.used_in(profile, 'forms')
    first, middle, last = name_parts(profile['name'])
    contact, others = form_emails(profile)
    return {'first': first, 'last': last, 'name': profile['name'], 'email': contact, 'other emails': others, 'lookup emails': [e.lower() for e in person.lookup_emails(profile)], 'known email': known_email(profile),
            'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), **more_values(profile),
            'names': {kind: place_names(profile.get(kind, ''), kind) for kind in ('city', 'region', 'country')}}, middle


def own_browser_queue(state):
    """The forms waiting for you, in the order to do them: the ones with a robot check first, as only you can do those."""
    waiting = [r for r in state['requests'].values() if records.form_waiting(r) and r['broker'] not in set(state.get('skip', []))]
    waiting.sort(key=lambda r: (not r.get('own_browser'), state['brokers'][r['broker']]['name'].lower()))
    return [{'ref': r['ref'], 'company': state['brokers'][r['broker']]['name'], 'url': formcheck.request_form(state, r),
             'domains': sorted(formcheck.their_domains(state['brokers'][r['broker']])), 'body': templates.form_message(state['profile'], r), 'own_browser': r.get('own_browser', ''),
             'email': rounds.address(r) if rounds.place(r) else '', 'place': rounds.place(r)}
            for r in waiting]


def form_opened(state, ref):
    """You opened this request's form from the dashboard: the browser button takes the page in front of you as its form,
    even where the form is on another company's site (a privacy-form service, a parent company)."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    state['form_opened'] = {'ref': request['ref'], 'at': int(clock.now())}
    return 'Opened the form of ' + state['brokers'][request['broker']]['name'] + '.'


def fill_data(state, note=''):
    """What filling a form in your own browser needs: your name, emails and place, and the request text for each form
    waiting, with the sites each belongs to."""
    values, middle = bookmark_values(state['profile'])
    forms = [{k: e[k] for k in ('ref', 'company', 'url', 'domains', 'body', 'email')} for e in own_browser_queue(state)]
    opened = state.get('form_opened') or {}
    return {'values': values, 'middle': middle, 'forms': forms, 'note': note, 'opened': opened if opened.get('ref') in {f['ref'] for f in forms} else {}}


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
