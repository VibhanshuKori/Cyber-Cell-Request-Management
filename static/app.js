'use strict';
/* ====================== helpers ====================== */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
/* ====================== light / dark theme ====================== */
const THEME_KEY = 'cdr_theme';
const themePref = () => { try { const v = localStorage.getItem(THEME_KEY); return ['light', 'dark', 'system'].includes(v) ? v : 'light'; } catch (e) { return 'light'; } };
const applyTheme = () => { const p = themePref(), dark = p === 'dark' || (p === 'system' && window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches); document.documentElement.dataset.theme = dark ? 'dark' : 'light'; };
const themeSelect = () => `<select class="themesel" id="themesel" title="Theme" aria-label="Theme">${[['light', 'Light'], ['dark', 'Dark'], ['system', 'System']].map(([v, l]) => `<option value="${v}"${themePref() === v ? ' selected' : ''}>${l}</option>`).join('')}</select>`;
const bindTheme = () => { const s = $('#themesel'); if (s) s.onchange = () => { try { localStorage.setItem(THEME_KEY, s.value); } catch (e) { } applyTheme(); }; };
applyTheme();
try { matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => themePref() === 'system' && applyTheme()); } catch (e) { }
const RT_ORDER = ['CDR', 'MIPDR', 'IMEI', 'IMEIIPDR', 'IMSI', 'IMSIIPDR', 'IPDR', 'CELLID', 'SDR', 'CAF', 'IMSISDR', 'IMSICAF'];
let FCOPY = '', CSRF = '', ME = null, APP = { rtypes: {}, office: '', district: '', timeout_min: 15, imap: false }, ACT = {}, ONINPUT = null, TSPS = null, PSS = null, timer = null, PASSIVE = false;

const localDate = (d = new Date()) => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return localDate(d); };
const fmtD = s => { if (!s) return ''; const [y, m, d] = s.slice(0, 10).split('-'); return `${d}-${m}-${y}`; };
const fmtDT = s => s ? `${fmtD(s)} ${s.slice(11, 16)}` : '';
const roleLabel = u => u.role === 'ps' ? (u.ps_name || 'Police Station') : u.role === 'division' ? (u.division_name ? u.division_name + ' (Division)' : 'Division') : u.role === 'cyber' ? 'Cyber Cell' : 'System Admin';
const isStaff = () => ME && (ME.role === 'admin' || ME.role === 'cyber');
const hashLink = (p, q = {}) => '#/' + p + (Object.keys(q).length ? '?' + new URLSearchParams(q) : '');
const qs = o => new URLSearchParams(Object.fromEntries(Object.entries(o).filter(([, v]) => v !== '' && v != null))).toString();

function toast(msg, err) {
  const d = document.createElement('div'); d.textContent = msg; if (err) d.className = 'err';
  $('#toast').appendChild(d); setTimeout(() => d.remove(), err ? 7000 : 3500);
}

async function api(path, opt = {}) {
  const o = { method: opt.method || 'GET', headers: { 'X-CSRF-Token': CSRF }, credentials: 'same-origin' };
  if (PASSIVE || opt.passive) o.headers['X-Passive'] = '1';   // background refresh: must not extend the session
  if (opt.body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(opt.body); }
  const r = await fetch(path, o);
  const data = (r.headers.get('content-type') || '').includes('json') ? await r.json() : null;
  if (!r.ok) {
    if (r.status === 401 && ME) { ME = null; stopIdle(); showLogin((data && data.error) || 'Session expired. Please login again.'); }
    if (data && data.error === 'password_change_required') showChangePw(true);
    throw new Error((data && data.error) || ('HTTP ' + r.status));
  }
  return data;
}
const post = (p, b = {}) => api(p, { method: 'POST', body: b });
const put = (p, b = {}) => api(p, { method: 'PUT', body: b });

function modal(title, html, { submit = 'Save', onSubmit, wide } = {}) {
  const root = $('#modal-root');
  root.innerHTML = `<div class="ov"><form class="md" ${wide ? 'style="width:min(1000px,100%)"' : ''}><div class="mh"><span>${esc(title)}</span><button type="button" data-x>&times;</button></div>
  <div class="mb">${html}<div class="err-text" id="merr"></div></div>
  <div class="mf"><button type="button" data-x>Close</button>${onSubmit ? `<button class="primary" type="submit">${esc(submit)}</button>` : ''}</div></form></div>`;
  const close = () => { root.innerHTML = ''; document.removeEventListener('keydown', esc_); };
  const esc_ = e => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', esc_);
  $$('[data-x]', root).forEach(b => b.onclick = close);
  const form = $('form', root);
  form.onsubmit = async e => {
    e.preventDefault(); if (!onSubmit) return;
    const btn = $('button.primary', form); btn.disabled = true;
    try { const r = await onSubmit(Object.fromEntries(new FormData(form)), form); if (r !== false) close(); }
    catch (er) { $('#merr', root).textContent = er.message; }
    btn.disabled = false;
  };
  return close;
}

function badgeFor(stage) {
  const c = { 'Pending approval': 'b-pending', 'Rejected': 'b-rej', 'Mail failed - resend': 'b-fail', 'Approved - mail pending': 'b-info', 'Awaiting TSP reply': 'b-info', 'Partly replied': 'b-pending', 'Reply received': 'b-ok', 'Reply sent to PS': 'b-ok', 'Force closed': 'b-info', 'Partly sent to PS': 'b-pending', SENT: 'b-ok', FAILED: 'b-fail', PENDING: 'b-pending' }[stage] || '';
  return `<span class="badge ${c}">${esc(stage)}</span>`;
}
const rtLabel = t => (APP.rtypes[t] || {}).label || t;
/* duration is shown ONCE (with the case details) when all rows share it; per row only when they really differ */
const hasDur = x => (APP.rtypes[x.rtype] || {}).dates !== 'none';
const perKey = x => [x.from_date, x.from_time, x.to_date, x.to_time].join('|');
const perTxt = x => fmtD(x.from_date) + (x.from_time ? ' ' + x.from_time : '') + ' to ' + fmtD(x.to_date) + (x.to_time ? ' ' + x.to_time : '');
function uniPeriod(rows) { const d = rows.filter(x => hasDur(x) && x.from_date); if (!d.length) return ''; return new Set(d.map(perKey)).size === 1 ? perTxt(d[0]) : null; }
function opts(list, sel, blank) { return (blank != null ? `<option value="">${esc(blank)}</option>` : '') + list.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(sel) ? 'selected' : ''}>${esc(l)}</option>`).join(''); }
async function loadTsps() { if (isStaff()) TSPS = await api('/api/tsps'); return TSPS; }
async function loadPs() { PSS = await api('/api/police-stations'); return PSS; }
function dl(url) { const a = document.createElement('a'); a.href = url; a.click(); }
function download(name, text, type = 'text/csv') { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
const csvCell = v => { v = String(v ?? ''); if (/^[=+\-@\t\r]/.test(v)) v = "'" + v; return '"' + v.replace(/"/g, '""') + '"'; };

/* ---- printing: every printed document (requisition letter, notesheet) is rendered from an admin-editable template, A4 portrait ---- */
function printHtml(h) {
  const r = $('#printroot'); r.innerHTML = h; document.body.classList.add('printing');
  const done = () => { document.body.classList.remove('printing'); r.innerHTML = ''; window.removeEventListener('afterprint', done); };
  window.addEventListener('afterprint', done); setTimeout(() => window.print(), 60);
}
function docModal(title, h) { modal(title, `<div class="docview">${h}</div>`, { submit: 'Print (A4)', wide: true, onSubmit: () => { printHtml(h); return false; } }); }
async function showCertificate(id) { const r = await api(`/api/requests/${id}/certificate`); docModal('Certificate u/s 63(4)(c) BSA - ' + r.req_no, r.html); }
async function showRequisition(id) { const r = await api(`/api/requests/${id}/requisition`); docModal('Requisition letter - ' + r.req_no, r.html); }

/* ---- edit & send an e-mail (also after it has been sent) ---- */
async function amendModal(eid, after) {
  const [e] = await Promise.all([api('/api/emails/' + eid), loadTsps()]), today = localDate(), sent = e.status === 'SENT';
  const tsps = TSPS.filter(t => t.active || t.id === e.tsp_id), tspMail = id => ((TSPS.find(t => t.id == id) || {}).email || '').replace(/[,\n]+/g, '; ');
  const dtRows = e.rows.filter(x => APP.rtypes[x.rtype].dates === 'datetime'), durRows = e.rows.filter(x => hasDur(x)), up = uniPeriod(durRows);
  const first = durRows[0] || {}, pv = k => up !== null ? (first[k] || '') : '';
  const rowsHtml = e.rows.map(x => { const dt = APP.rtypes[x.rtype].dates;
    return `<tr data-id="${x.id}"><td>${esc(rtLabel(x.rtype))}</td><td><input data-k="value" value="${esc(x.value)}" style="width:100%"></td>
    ${dt === 'datetime' ? ['from_date', 'from_time', 'to_date', 'to_time'].map(k => `<td><input type="${k.endsWith('date') ? 'date' : 'time'}" ${k.endsWith('date') ? '' : 'step="1"'} data-k="${k}" value="${esc(x[k])}" ${k.endsWith('date') ? `max="${today}"` : ''}></td>`).join('') : (dtRows.length ? '<td colspan="4" class="muted small">' + (dt === 'none' ? 'no duration' : 'duration set above') + '</td>' : '')}
    <td><input data-k="circle" value="${esc(x.circle)}" style="width:100%"></td><td><input data-k="remarks" value="${esc(x.remarks)}" style="width:100%"></td></tr>`; }).join('');
  modal((sent ? 'Edit & send again - ' : 'Edit & send - ') + e.tsp_name, `<div class="muted small" style="margin-bottom:8px">${sent ? 'This e-mail was already sent. It stays in the history; the corrected notice is sent as a NEW e-mail marked "AMENDED" (and a copy is saved in the mail server like every other mail).' : 'This e-mail has not been sent yet; it will be corrected and sent.'} Changes to numbers / duration update the request and are written to the activity log.</div>
  <div class="grid amgrid"><div><label>Send to TSP</label><select name="tsp_id" id="am_tsp" style="width:100%">${tsps.map(t => `<option value="${t.id}" ${t.id === e.tsp_id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></div>
  <div><label>To (separate with ; )</label><input name="to" id="am_to" value="${esc(e.addr_locked ? e.to_addr : e.default_to)}"></div><div><label>CC</label><input name="cc" value="${esc(e.addr_locked ? e.cc_addr : e.default_cc)}"></div></div>
  ${durRows.length ? `<div class="row perbar" style="margin:10px 0 0"><b>Duration</b><span class="muted small">(set once - applies to all rows${up === null ? '; the rows currently have different periods' : ''})</span>
    <div><label>From date</label><input type="date" id="am_fd" max="${today}" value="${esc(pv('from_date'))}"></div>${dtRows.length ? `<div><label>From time</label><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" id="am_ft" value="${esc(pv('from_time'))}"></div>` : ''}
    <div><label>To date</label><input type="date" id="am_td" max="${today}" value="${esc(pv('to_date'))}"></div>${dtRows.length ? `<div><label>To time</label><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" id="am_tt" value="${esc(pv('to_time'))}"></div>` : ''}</div>` : ''}
  <label style="margin-top:8px">Note shown in the amended mail (what was corrected)</label><textarea name="note" style="min-height:50px">${esc(e.note)}</textarea>
  <div class="tw" style="margin-top:8px"><table class="amendrows"><tr><th>Type</th><th>Number / ID</th>${dtRows.length ? '<th>From date</th><th>From time</th><th>To date</th><th>To time</th>' : ''}<th>Circle</th><th>Remarks</th></tr>${rowsHtml}</table></div>`,
  { submit: sent ? 'Send amended e-mail' : 'Save & send', wide: true, onSubmit: async (f, form) => {
    const rows = $$('tr[data-id]', form).map(tr => ({ id: +tr.dataset.id, ...Object.fromEntries($$('input[data-k]', tr).filter(i => i.value !== i.defaultValue).map(i => [i.dataset.k, i.value])) })).filter(r => Object.keys(r).length > 1);
    const per = {}; [['am_fd', 'from_date'], ['am_ft', 'from_time'], ['am_td', 'to_date'], ['am_tt', 'to_time']].forEach(([i, k]) => { const el = $('#' + i, form); if (el && (el.value !== el.defaultValue || up === null) && el.value) per[k] = el.value; });
    if (per.from_date && per.to_date && per.from_date > per.to_date) throw new Error("'From' date is after 'To' date");
    const r = await post(`/api/emails/${eid}/amend-send`, { rows, period: per, tsp_id: +f.tsp_id, to: f.to, cc: f.cc, note: f.note });
    toast(`${r.tsp}: ${r.status}${r.error ? ' - ' + r.error : ''}`, r.status !== 'SENT'); if (after) after(); } });
  $('#am_tsp').onchange = ev => { $('#am_to').value = tspMail(ev.target.value) || ''; };
}

/* ---- session idle timeout: warn 60 s before, then log out; keep-alive ping only while the user is really active ---- */
let IDLE = { last: Date.now(), ping: Date.now(), warned: false, iv: null, act: null };
function stopIdle() {
  if (IDLE.iv) clearInterval(IDLE.iv); IDLE.iv = null;
  if (IDLE.act) ['mousemove', 'keydown', 'click', 'touchstart', 'scroll'].forEach(e => window.removeEventListener(e, IDLE.act)); IDLE.act = null;
  const w = $('#idlewarn'); if (w) w.remove();
}
function startIdle() {
  stopIdle();
  const tmo = Math.max(1, APP.timeout_min || 15) * 60000;
  IDLE.last = IDLE.ping = Date.now(); IDLE.warned = false;
  IDLE.act = () => { IDLE.last = Date.now(); };
  ['mousemove', 'keydown', 'click', 'touchstart', 'scroll'].forEach(e => window.addEventListener(e, IDLE.act, { passive: true }));
  IDLE.iv = setInterval(async () => {
    if (!ME) return stopIdle();
    const idle = Date.now() - IDLE.last;
    if (idle >= tmo) { stopIdle(); try { await post('/api/logout'); } catch (e) { } ME = null; showLogin(`You were logged out after ${tmo / 60000} minute(s) of inactivity.`); return; }
    if (idle >= tmo - 60000) {
      if (!$('#idlewarn')) { const w = document.createElement('div'); w.id = 'idlewarn'; w.innerHTML = 'Your session will expire in about a minute because of inactivity. <button class="primary">Stay signed in</button>';
        $('button', w).onclick = () => { IDLE.last = Date.now(); IDLE.ping = Date.now(); w.remove(); api('/api/ping').catch(() => { }); }; document.body.appendChild(w); }
    } else {
      const w = $('#idlewarn'); if (w) w.remove();
      if (idle < 30000 && Date.now() - IDLE.ping > 60000) { IDLE.ping = Date.now(); api('/api/ping').catch(() => { }); }
    }
  }, 5000);
}

/* ====================== auth screens ====================== */
function showLogin(msg) {
  document.title = 'Login - CDR Request Management';
  $('#modal-root').innerHTML = '';
  $('#app').innerHTML = `<form class="login" id="lf"><h1>CDR / IPDR Request Management</h1><div class="muted small" style="margin-bottom:14px">Authorised users only. All activity is logged with your IP address.</div>
  <label>Username</label><input name="username" autocomplete="username" autofocus required>
  <label>Password</label><input name="password" type="password" autocomplete="current-password" required>
  <div class="err-text" id="le">${esc(msg || '')}</div><button class="primary" style="width:100%">Login</button><div class="themerow muted small">Theme ${themeSelect()}</div></form>`;
  bindTheme();
  $('#lf').onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    try { const r = await post('/api/login', f); if (r.otp_required) return showOtp(r); CSRF = r.csrf; await boot(); }
    catch (er) { $('#le').textContent = er.message; }
  };
}
function showOtp(r) {
  document.title = 'Verify OTP - CDR Request Management';
  $('#app').innerHTML = `<form class="login" id="of"><h1>Enter OTP</h1><div class="muted small" style="margin-bottom:14px">A 6-digit one-time password was sent to <b>${esc(r.email)}</b>. It is valid for ${esc(r.minutes)} minute(s).</div>
  <label>OTP</label><input name="code" id="otpc" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" autofocus required style="letter-spacing:6px;font-size:18px;text-align:center">
  <div class="err-text" id="oe"></div><button class="primary" style="width:100%">Verify &amp; login</button>
  <div class="row" style="margin-top:10px;justify-content:space-between"><button type="button" id="orsd">Resend OTP</button><button type="button" id="oback">Back to login</button></div></form>`;
  $('#oback').onclick = () => showLogin();
  $('#orsd').onclick = async () => { try { const x = await post('/api/login/otp/resend'); $('#oe').style.color = 'var(--ok,#067647)'; $('#oe').textContent = 'A new OTP was sent to ' + x.email; } catch (er) { $('#oe').style.color = ''; $('#oe').textContent = er.message; } };
  $('#of').onsubmit = async e => {
    e.preventDefault(); $('#oe').style.color = '';
    try { const x = await post('/api/login/otp', { code: $('#otpc').value }); CSRF = x.csrf; await boot(); }
    catch (er) { $('#oe').textContent = er.message; if (/login again|expired/i.test(er.message)) setTimeout(() => showLogin(er.message), 1200); }
  };
}
function showChangePw(forced) {
  $('#app').innerHTML = `<form class="login" id="cf"><h1>Change password</h1><div class="muted small" style="margin-bottom:12px">${forced ? 'You must set a new password before continuing.' : ''}</div>
  <label>Current password</label><input name="old" type="password" required>
  <label>New password (min 8, letters + digits)</label><input name="new" type="password" required>
  <label>Confirm new password</label><input name="again" type="password" required>
  <div class="err-text" id="le"></div><button class="primary" style="width:100%">Update password</button></form>`;
  $('#cf').onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    if (f.new !== f.again) return $('#le').textContent = 'Passwords do not match';
    try { await post('/api/change-password', { old: f.old, new: f.new }); toast('Password updated'); await boot(); }
    catch (er) { $('#le').textContent = er.message; }
  };
}

async function boot() {
  try {
    const r = await api('/api/me'); ME = r.user; CSRF = r.csrf; APP = r.app;
    if (ME.must_change) return showChangePw(true);
    TSPS = null; PSS = null; shell(); startIdle(); route();
  } catch (e) { showLogin(); }
}

/* ====================== shell & router ====================== */
function shell() {
  document.title = 'CDR Request Management';
  function sideHidden() { try { return localStorage.getItem('cdr_side_hidden') === '1'; } catch (e) { return false; } }
  const nav = [['dashboard', 'Dashboard'], ['new', 'New Request'], ['requests', 'Requests'], ['status', 'Status Check']];
  if (isStaff()) nav.push(['G', 'Cyber Cell'], ['approvals', 'Approvals'], ['emails', 'Email History'], ['replyfiles', 'TSP Reply Files'], ['notesheet', 'Notesheet'], ['reports', 'Reports & Export'], ['lookup', 'TSP Lookup'], ['G', 'Dak (Inward / Outward)'], ['daknew/IN', 'New Inward Dak'], ['daknew/OUT', 'New Outward Dak'], ['dak', 'Dak Register'], ['daksources', 'Dak Sources / Offices'], ['dakactions', 'Dak Actions'], ['daktypes', 'Dak Types'], ['G', 'Cyber FIR'], ['cfirnew', 'New Cyber FIR'], ['cfir', 'Cyber FIR Register'], ['cfirtypes', 'FIR Types'], ['G', 'Accused Profile'], ['ap', 'Accused Profiles'], ['apcasenew', 'New Case'], ['apcases', 'Cases'], ['apnew', 'New Person'], ['apheads', 'Information Heads'], ['G', 'Social Media (Sec. 94 BNSS)'], ['smnew', 'New SM Notice'], ['sm', 'SM Notices'], ['smnotesheet', 'SM Notesheet']);
  if (ME.role === 'admin') nav.push(['G', 'Administration'], ['activity', 'Activity Log'], ['admin/users', 'Users'], ['admin/divisions', 'Divisions'], ['admin/ps', 'Police Stations'], ['admin/tsps', 'TSPs'], ['admin/platforms', 'SM Platforms'], ['admin/templates', 'Print Templates'], ['admin/settings', 'Mail & Settings'], ['admin/lookup', 'Lookup Data & API']);
  $('#app').innerHTML = `<div class="shell${sideHidden() ? ' side-hidden' : ''}"><div class="top"><button id="sidetg" class="sidetg" title="Hide / show menu" aria-label="Hide or show menu">&#9776;</button><h1>${esc(APP.office || 'Cyber Cell')}${APP.district ? ' &middot; ' + esc(APP.district) : ''} &mdash; CDR / IPDR / SDR / CAF Requests</h1><span class="sp"></span>
  <div class="who">${esc(ME.full_name)}<br><span style="opacity:.75">${esc(roleLabel(ME))}</span></div>
  ${themeSelect()}<button id="pw">Password</button><button id="lo">Logout</button></div>
  <nav>${nav.map(([p, l]) => p === 'G' ? `<div class="grp">${l}</div>` : `<a href="#/${p}" data-p="${p}">${l}${p === 'approvals' ? '<span class="cnt" id="pcnt" hidden></span>' : ''}</a>`).join('')}</nav><main id="main"></main></div>`;
  bindTheme();
  $('#sidetg').onclick = () => { const sh = $('.shell'); sh.classList.toggle('side-hidden'); try { localStorage.setItem('cdr_side_hidden', sh.classList.contains('side-hidden') ? '1' : '0'); } catch (e) { } };
  $('#lo').onclick = async () => { stopIdle(); await post('/api/logout'); ME = null; showLogin(); };
  $('#pw').onclick = () => showChangePw(false);
  const m = $('#main');
  /* Page headings (h1 / h2 at the top of every page) are shown in Title Case; words that already carry capitals (TSP, IPDR, IN/2026/0001) are left alone */
  const MINOR = new Set(['a', 'an', 'and', 'as', 'at', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'vs', 'via']);
  const titleCase = () => {
    $$('#main h1, #main h2').forEach(h => {
      let first = true; const w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const t = n.nodeValue.replace(/(?<![A-Za-z0-9'\u2019])[a-z][A-Za-z'\u2019]*/g, (x, off) => { const lead = first && off === 0; return MINOR.has(x) && !lead ? x : x[0].toUpperCase() + x.slice(1); });
        if (t.trim()) first = false;
        if (t !== n.nodeValue) n.nodeValue = t;
      }
    });
  };
  new MutationObserver(titleCase).observe(m, { childList: true, subtree: true, characterData: true }); titleCase();
m.addEventListener('click', e => { const b = e.target.closest('[data-act]'); if (b && ACT[b.dataset.act]) { e.preventDefault(); ACT[b.dataset.act](b, e); } });
  m.addEventListener('input', e => ONINPUT && ONINPUT(e));
  m.addEventListener('change', e => ONINPUT && ONINPUT(e));
}
window.addEventListener('hashchange', () => ME && route());

function parseHash() {
  const [p, q] = (location.hash.slice(1) || '/dashboard').split('?');
  return { parts: p.split('/').filter(Boolean), q: Object.fromEntries(new URLSearchParams(q || '')) };
}
async function route(passive) {
  if (!ME) return;
  clearInterval(timer); ACT = {}; ONINPUT = null; PASSIVE = !!passive;
  const { parts, q } = parseHash(), key = parts.join('/') || 'dashboard';
  $$('nav a').forEach(a => a.classList.toggle('on', a.dataset.p === key || (key.startsWith('request/') && a.dataset.p === 'requests') || (key.startsWith('edit/') && a.dataset.p === 'requests') || (key.startsWith('copy/') && a.dataset.p === 'new') || ((key.startsWith('sm/') || key.startsWith('smedit/')) && a.dataset.p === 'sm') || (key.startsWith('smcopy/') && a.dataset.p === 'smnew') || ((key.startsWith('dak/') || key.startsWith('dakedit/')) && a.dataset.p === 'dak') || ((key.startsWith('cfir/') || key.startsWith('cfiredit/')) && a.dataset.p === 'cfir')));
  const m = $('#main'); if (!passive) m.innerHTML = '<div class="muted">Loading...</div>';
  const pages = { dashboard: pgDashboard, cfirtypes: pgCfirTypes, ap: pgApList, apcases: pgApCases, apcasenew: () => pgApCaseForm(null), apnew: () => pgApPersonForm(null), apheads: pgApHeads, new: () => pgForm(null), requests: pgRequests, status: pgStatus, approvals: pgApprovals, emails: pgEmails, replyfiles: pgReplyFiles, notesheet: pgNotesheet, reports: pgReports, lookup: pgLookup, activity: pgActivity, 'admin/users': pgUsers, 'admin/ps': pgPs, 'admin/divisions': pgDivisions, 'admin/tsps': pgTsps, 'admin/platforms': pgPlatforms, sm: pgSmList, dak: pgDakList, cfir: pgCfirList, cfirnew: () => pgCfirForm(null), daktypes: pgDakTypes, daksources: pgDakSources, dakactions: pgDakActions, smnotesheet: pgSmNotesheet, smnew: () => pgSmForm(null), 'admin/templates': pgTemplates, 'admin/settings': pgSettings, 'admin/lookup': pgLookupAdmin };
  try {
    if (parts[0] === 'request' && parts[1]) await pgRequest(+parts[1], q);
    else if (parts[0] === 'apcase' && parts[1]) await pgApCaseView(+parts[1]);
    else if (parts[0] === 'apcaseedit' && parts[1]) await pgApCaseForm(+parts[1]);
    else if (parts[0] === 'ap' && parts[1]) await pgApView(+parts[1]);
    else if (parts[0] === 'apedit' && parts[1]) await pgApPersonForm(+parts[1]);
    else if (parts[0] === 'aptree' && parts[1]) await pgApTree(+parts[1]);
    else if (parts[0] === 'sm' && parts[1]) await pgSmView(+parts[1]);
    else if (parts[0] === 'cfir' && parts[1]) await pgCfirView(+parts[1]);
    else if (parts[0] === 'cfiredit' && parts[1]) await pgCfirForm(+parts[1]);
    else if (parts[0] === 'dak' && parts[1]) await pgDakView(+parts[1]);
    else if (parts[0] === 'daknew' && parts[1]) await pgDakForm(parts[1] === 'OUT' ? 'OUT' : 'IN');
    else if (parts[0] === 'dakedit' && parts[1]) await pgDakForm(null, +parts[1]);
    else if (parts[0] === 'smedit' && parts[1]) await pgSmForm(+parts[1]);
    else if (parts[0] === 'smcopy' && parts[1]) await pgSmForm(null, +parts[1]);
    else if (parts[0] === 'edit' && parts[1]) await pgForm(+parts[1]);
    else if (parts[0] === 'copy' && parts[1]) await pgForm(null, +parts[1]);
    else if (pages[key]) await pages[key](q);
    else m.innerHTML = '<div class="card">Page not found.</div>';
  } catch (e) { if (ME) m.innerHTML = `<div class="card"><b>Error:</b> ${esc(e.message)}</div>`; }
  PASSIVE = false;
  if (isStaff() && !passive) api('/api/dashboard?' + qs({ from: localDate(), to: localDate() })).then(d => { const c = $('#pcnt'); if (c) { c.hidden = !d.kpi.pending_all; c.textContent = d.kpi.pending_all; } }).catch(() => { });
}



/* ====================== Dak (inward / outward) register ====================== */
const DAK_DIR = { IN: 'Inward', OUT: 'Outward' };
const dakBadge = d => `<span class="badge ${d === 'IN' ? 'b-info' : 'b-pending'}">${DAK_DIR[d] || d}</span>`;
const dakStatus = r => r.action_taken ? `<span class="badge b-ok">${esc(r.action_taken)}</span>` : '<span class="badge b-fail">Pending</span>';

async function pgDakTypes() {
  const list = await api('/api/dak-types');
  $('#main').innerHTML = `<h2>Dak types</h2><div class="row"><button class="primary" data-act="add">+ Add dak type</button><span class="muted small">Dak types are used while entering inward / outward dak. A type that is already used can only be made Inactive.</span></div>
  <div class="tw"><table><tr><th>Dak type</th><th>Status</th><th>Entries</th><th></th></tr>
  ${list.map(t => `<tr><td>${esc(t.name)}</td><td>${t.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td><a href="${hashLink('dak', { type_id: t.id })}">${t.used}</a></td>
  <td class="nowrap"><button data-act="edit" data-id="${t.id}">Edit</button> <button data-act="delete" data-id="${t.id}" data-n="${esc(t.name)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">No dak type yet - add one.</td></tr>'}</table></div>`;
  const form = t => `<label>Dak type name *</label><input name="name" maxlength="80" value="${esc(t.name || '')}" required>
    ${t.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], t.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add dak type', form({}), { onSubmit: async f => { await post('/api/dak-types', f); route(); } });
  ACT.edit = b => { const t = list.find(x => x.id == b.dataset.id); modal('Edit dak type', form(t), { onSubmit: async f => { await put('/api/dak-types/' + t.id, { name: f.name, active: f.active === '1' }); route(); } }); };
  ACT.delete = async b => { if (!confirm(`Delete dak type "${b.dataset.n}"?\n\nOnly a type that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/dak-types/' + b.dataset.id, { method: 'DELETE' }); toast('Dak type deleted'); route(); } catch (e) { toast(e.message, true); } };
}

async function pgDakSources() {
  const list = await api('/api/dak-sources');
  $('#main').innerHTML = `<h2>Dak sources / offices</h2><div class="row"><button class="primary" data-act="add">+ Add source / office</button><span class="muted small">Offices, courts, departments etc. from which dak is received or to which it is sent. A source that is already used can only be made Inactive.</span></div>
  <div class="tw"><table><tr><th>Source / office</th><th>Status</th><th>Entries</th><th></th></tr>
  ${list.map(t => `<tr><td>${esc(t.name)}</td><td>${t.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td><a href="${hashLink('dak', { source_id: t.id })}">${t.used}</a></td>
  <td class="nowrap"><button data-act="edit" data-id="${t.id}">Edit</button> <button data-act="delete" data-id="${t.id}" data-n="${esc(t.name)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">No source yet - add one.</td></tr>'}</table></div>`;
  const form = t => `<label>Source / office name *</label><input name="name" maxlength="200" value="${esc(t.name || '')}" required>
    ${t.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], t.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add source / office', form({}), { onSubmit: async f => { await post('/api/dak-sources', f); route(); } });
  ACT.edit = b => { const t = list.find(x => x.id == b.dataset.id); modal('Edit source / office', form(t), { onSubmit: async f => { await put('/api/dak-sources/' + t.id, { name: f.name, active: f.active === '1' }); route(); } }); };
  ACT.delete = async b => { if (!confirm(`Delete source "${b.dataset.n}"?\n\nOnly a source that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/dak-sources/' + b.dataset.id, { method: 'DELETE' }); toast('Source deleted'); route(); } catch (e) { toast(e.message, true); } };
}

async function pgDakActions() {
  const list = await api('/api/dak-actions');
  $('#main').innerHTML = `<h2>Dak actions</h2><div class="row"><button class="primary" data-act="add">+ Add action</button><span class="muted small">The list shown in "Action taken" of a dak. "Pending" is the default and cannot be changed. A used action can only be made Inactive.</span></div>
  <div class="tw"><table><tr><th>Action</th><th>Status</th><th>Entries</th><th></th></tr>
  ${list.map(t => `<tr><td>${esc(t.name)}${t.is_pending ? ' <span class="muted small">(default)</span>' : ''}</td><td>${t.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td><a href="${hashLink('dak', { action_id: t.id })}">${t.used}</a></td>
  <td class="nowrap">${t.is_pending ? '' : `<button data-act="edit" data-id="${t.id}">Edit</button> <button data-act="delete" data-id="${t.id}" data-n="${esc(t.name)}">Delete</button>`}</td></tr>`).join('')}</table></div>`;
  const form = t => `<label>Action name *</label><input name="name" maxlength="80" value="${esc(t.name || '')}" required>
    ${t.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], t.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add action', form({}), { onSubmit: async f => { await post('/api/dak-actions', f); route(); } });
  ACT.edit = b => { const t = list.find(x => x.id == b.dataset.id); modal('Edit action', form(t), { onSubmit: async f => { await put('/api/dak-actions/' + t.id, { name: f.name, active: f.active === '1' }); route(); } }); };
  ACT.delete = async b => { if (!confirm(`Delete action "${b.dataset.n}"?\n\nOnly an action that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/dak-actions/' + b.dataset.id, { method: 'DELETE' }); toast('Action deleted'); route(); } catch (e) { toast(e.message, true); } };
}

async function pgDakList(q) {
  const [res, lk] = await Promise.all([api('/api/dak?' + qs({ direction: q.direction, status: q.status, type_id: q.type_id, source_id: q.source_id, ps_id: q.ps_id, action_id: q.action_id, from: q.from, to: q.to, q: q.q })), api('/api/dak/lookups')]);
  const alltypes = (await api('/api/dak-types')).map(t => [t.id, t.name]), flt = { direction: q.direction, status: q.status, type_id: q.type_id, source_id: q.source_id, ps_id: q.ps_id, action_id: q.action_id, from: q.from, to: q.to, q: q.q };
  $('#main').innerHTML = `<h2>Dak register <span class="muted small">(inward / outward)</span></h2><div class="card noprint"><form class="row" id="df" style="align-items:flex-end">
    <div><label>Dak</label><select name="direction">${opts([['IN', 'Inward'], ['OUT', 'Outward']], q.direction, 'All')}</select></div>
    <div><label>Status</label><select name="status">${opts([['PENDING', 'Pending'], ['DONE', 'Action taken']], q.status, 'All')}</select></div>
    <div><label>Action</label><select name="action_id">${opts(lk.actions.map(x => [x.id, x.name]), q.action_id, 'All')}</select></div>
    <div><label>Dak type</label><select name="type_id">${opts(alltypes, q.type_id, 'All')}</select></div>
    <div><label>Source / office</label><select name="source_id">${opts((await api('/api/dak-sources')).map(t => [t.id, t.name]), q.source_id, 'All')}</select></div>
    <div><label>Thana</label><select name="ps_id">${opts(lk.thanas.map(t => [t.id, t.name]), q.ps_id, 'All')}</select></div>
    <div><label>From date</label><input type="date" name="from" value="${esc(q.from || '')}"></div><div><label>To date</label><input type="date" name="to" value="${esc(q.to || '')}"></div>
    <div class="grow"><label>Search (number, office, description, related to, mobile, thana, action)</label><input name="q" value="${esc(q.q || '')}" style="width:100%"></div>
    <button class="primary">Search</button><a href="#/dak"><button type="button">Reset</button></a></form>
    <div class="row" style="margin-top:8px"><a href="#/daknew/IN"><button type="button" class="primary">+ New inward dak</button></a><a href="#/daknew/OUT"><button type="button" class="primary">+ New outward dak</button></a>
    <a href="/api/dak/export?${qs({ ...flt, format: 'xlsx' })}"><button type="button">Export Excel</button></a><a href="/api/dak/export?${qs({ ...flt, format: 'csv' })}"><button type="button">Export CSV</button></a>
    <span class="muted small">${res.total} entr${res.total == 1 ? 'y' : 'ies'} &middot; <b>${res.pending}</b> pending action${res.items.length < res.total ? ' &middot; showing latest 1000' : ''}</span></div></div>
  <div class="tw"><table><tr><th>Reg. no.</th><th>Dak no. / date</th><th>From / To</th><th>Type</th><th>Description</th><th>Related to / Mobile / Thana</th><th>Action</th></tr>
  ${res.items.map(r => `<tr class="click" data-act="open" data-id="${r.id}"><td class="nowrap"><b>${esc(r.reg_no)}</b><div>${dakBadge(r.direction)}</div><div class="muted small">${fmtD(r.entry_date)}</div></td>
  <td>${r.direction === 'IN' ? esc(r.dak_no) + `<div class="muted small">${fmtD(r.dak_date)}</div>` : r.reply_reg ? `<span class="muted small">Reply to</span> ${esc(r.reply_reg)}` : '<span class="muted">-</span>'}</td><td>${esc(r.source)}</td><td>${esc(r.type_name)}</td><td class="small">${esc(r.subject.length > 140 ? r.subject.slice(0, 140) + '...' : r.subject)}</td>
  <td class="small">${esc(r.related_to) || ''}${r.mobile ? `<div>${esc(r.mobile)}</div>` : ''}${r.thana ? `<div class="muted">${esc(r.thana)}</div>` : ''}</td>
  <td>${dakStatus(r)}${r.action_taken ? `<div class="muted small">${fmtD(r.action_date)}</div>` : ''}${r.action_remarks ? `<div class="small">${esc(r.action_remarks.length > 80 ? r.action_remarks.slice(0, 80) + '...' : r.action_remarks)}</div>` : ''}</td></tr>`).join('') || '<tr><td colspan="7" class="muted">No dak entries found.</td></tr>'}</table></div>`;
  $('#df').onsubmit = e => { e.preventDefault(); location.hash = hashLink('dak', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  ACT.open = b => { location.hash = '#/dak/' + b.dataset.id; };
}

async function pgDakForm(dir, id) {
  const lk = await api('/api/dak/lookups'); let r = { direction: dir, dak_no: '', dak_date: localDate(), entry_date: localDate(), source_id: '', type_id: '', subject: '', related_to: '', mobile: '', ps_id: '', thana: '', reply_to_id: '', reply_reg: '' };
  if (id) { r = await api('/api/dak/' + id); dir = r.direction; }
  const today = localDate(), types = lk.types.map(t => [t.id, t.name]);
  if (id && !types.some(t => t[0] == r.type_id)) types.push([r.type_id, r.type_name + ' (inactive)']);
  const srcs = lk.sources.map(x => [x.id, x.name]), thanas = lk.thanas.map(x => [x.id, x.name]);
  if (id && r.source_id && !srcs.some(x => x[0] == r.source_id)) srcs.push([r.source_id, r.source + ' (inactive)']);
  if (id && r.ps_id && !thanas.some(x => x[0] == r.ps_id)) thanas.push([r.ps_id, r.thana + ' (inactive)']);
  const inw = dir === 'IN';
  $('#main').innerHTML = `<h2>${id ? 'Edit ' + esc(r.reg_no) : inw ? 'New inward dak' : 'New outward dak'} ${dakBadge(dir)}</h2><div class="card"><div class="grid fgrid dakgrid">
    <div><label>${inw ? 'Inward' : 'Outward'} register number (auto)</label><input value="${esc(r.reg_no || (lk.next_reg && lk.next_reg[dir]) || '')}" disabled>${id ? '' : '<div class="muted small">Final number is assigned when saved.</div>'}</div>
    ${inw ? `<div><label>Dak / letter number (as on the letter) *</label><input id="k_no" maxlength="120" value="${esc(r.dak_no)}"></div>
    <div><label>Date of the dak / letter *</label><input type="date" id="k_dd" max="${today}" value="${esc(r.dak_date)}"></div>` : `<div><label>In reply to inward dak <span class="muted small">(optional &mdash; type the inward request number)</span></label><input id="k_in" list="k_inl" autocomplete="off" placeholder="e.g. IN/${today.slice(0, 4)}/0001" value="${esc(r.reply_reg || '')}"><datalist id="k_inl">${(lk.inwards || []).filter(x => !x.replied_by || x.reg_no === r.reply_reg).map(x => `<option value="${esc(x.reg_no)}">${esc((x.source || '') + ' - ' + (x.dak_no || ''))}</option>`).join('')}</datalist><div class="muted small" id="k_inh">On save, that inward dak is marked "Reply Sent" with the dispatch date.</div></div>`}
    <div><label>${inw ? 'Date received *' : 'Date dispatched *'}</label><input type="date" id="k_ed" max="${today}" value="${esc(r.entry_date)}"></div>
    <div><label>${inw ? 'Received from (office / source) *' : 'Sent to (office / person) *'}</label><div class="row" style="flex-wrap:nowrap"><select id="k_src" style="flex:1">${opts(srcs, r.source_id, '-- select source --')}</select><button type="button" data-act="addsrc" title="Add a new source / office to the master">+ New</button></div></div>
    <div><label>Dak type *</label><select id="k_type">${opts(types, r.type_id, '-- select type --')}</select></div>
    <div class="rel2"><label>Related to (person / matter details <span class="muted small">- multiple lines allowed</span>)</label><textarea id="k_rel" rows="2" maxlength="1000" style="width:100%" placeholder="One person / matter per line">${esc(r.related_to || '')}</textarea></div>
    <div><label>Mobile number(s) <span class="muted small">(separate by comma; +91 is added)</span></label><input id="k_mob" value="${esc(r.mobile || '')}" placeholder="e.g. 9876543210, 9811122233"></div>
    <div><label>Thana / police station</label><select id="k_th">${opts(thanas, r.ps_id, '-- none --')}</select>${id && !r.ps_id && r.thana ? `<div class="muted small">Earlier entry had: ${esc(r.thana)} &mdash; select the matching police station.</div>` : ''}</div>
    <div style="grid-column:1/-1"><label>Description / subject *</label><textarea id="k_sub" rows="4" maxlength="2000" style="width:100%">${esc(r.subject)}</textarea></div></div>
    <div class="muted small" style="margin-top:6px">The action taken can be added later from the dak's page.</div>
    <div class="row" style="margin-top:10px"><button class="primary" data-act="save">${id ? 'Save changes' : 'Save dak'}</button><a href="#/${id ? 'dak/' + id : 'dak'}"><button type="button">Cancel</button></a></div></div>`;
  if (!inw) {
    const byReg = {}; (lk.inwards || []).forEach(x => { byReg[x.reg_no.toUpperCase()] = x; });
    $('#k_in').oninput = () => {
      const x = byReg[$('#k_in').value.trim().toUpperCase()], h = $('#k_inh');
      if (!x) { h.textContent = 'On save, that inward dak is marked "Reply Sent" with the dispatch date.'; return; }
      h.textContent = 'Linked: ' + x.reg_no + ' dated ' + fmtD(x.dak_date) + ' - details filled in below.';
      if (x.source_id && [...$('#k_src').options].some(o => o.value == x.source_id)) $('#k_src').value = x.source_id;
      if (x.type_id && [...$('#k_type').options].some(o => o.value == x.type_id)) $('#k_type').value = x.type_id;
      $('#k_rel').value = x.related_to || ''; $('#k_mob').value = x.mobile || '';
      if (x.ps_id && [...$('#k_th').options].some(o => o.value == x.ps_id)) $('#k_th').value = x.ps_id;
      $('#k_sub').value = 'Reply to ' + x.reg_no + (x.dak_no ? ' (' + x.dak_no + ')' : '') + (x.subject ? ': ' + x.subject : '');
      $('#k_ed').min = x.dak_date;
    };
  }
  if (!inw) {   // the details no longer match the linked inward dak once Sent to / Dak type is changed: unlink it
    const unlink = () => { if ($('#k_in').value) { $('#k_in').value = ''; $('#k_sub').value = ''; $('#k_inh').textContent = 'Inward dak link removed because Sent to / Dak type was changed.'; } };
    $('#k_src').addEventListener('change', unlink); $('#k_type').addEventListener('change', unlink);
  }
  ACT.addsrc = () => modal('Add source / office', '<label>Source / office name *</label><input name="name" maxlength="200" required>', { onSubmit: async f => { const x = await post('/api/dak-sources', f); const sel = $('#k_src'); sel.insertAdjacentHTML('beforeend', `<option value="${x.id}">${esc(f.name.trim())}</option>`); sel.value = x.id; if (!inw && $('#k_in').value) { $('#k_in').value = ''; $('#k_sub').value = ''; $('#k_inh').textContent = 'Inward dak link removed because Sent to / Dak type was changed.'; } } });
  ACT.save = async b => {
    b.disabled = true;
    const body = { direction: dir, ...(inw ? { dak_no: $('#k_no').value, dak_date: $('#k_dd').value } : { reply_to_id: ((lk.inwards || []).find(x => x.reg_no.toUpperCase() === $('#k_in').value.trim().toUpperCase()) || {}).id || '' }), entry_date: $('#k_ed').value, source_id: $('#k_src').value, type_id: $('#k_type').value, related_to: $('#k_rel').value, mobile: $('#k_mob').value, ps_id: $('#k_th').value, subject: $('#k_sub').value };
    try { const x = id ? (await put('/api/dak/' + id, body), { id }) : await post('/api/dak', body); toast(id ? 'Dak updated' : 'Saved as ' + x.reg_no); location.hash = '#/dak/' + x.id; }
    catch (e) { toast(e.message, true); b.disabled = false; }
  };
}

async function pgDakView(id) {
  const [r, lk] = await Promise.all([api('/api/dak/' + id), api('/api/dak/lookups')]), acts = lk.actions, today = localDate(), inw = r.direction === 'IN';
  if (!acts.some(x => x.id == r.action_id)) acts.push({ id: r.action_id, name: (r.action_taken || 'Pending') + ' (inactive)', is_pending: 0 });
  const row = (l, v) => `<div>${l}</div><div>${v || '<span class="muted">-</span>'}</div>`;
  $('#main').innerHTML = `<div class="row noprint"><a href="#/dak"><button>&laquo; Dak register</button></a><a href="#/dakedit/${id}"><button>Edit details</button></a></div>
  <div class="card"><h2 style="margin-top:0">${esc(r.reg_no)} ${dakBadge(r.direction)} ${dakStatus(r)}</h2>
  <div class="kv" style="grid-template-columns:200px 1fr">${inw ? row('Dak / letter number', esc(r.dak_no)) + row('Date of dak', fmtD(r.dak_date)) : row('In reply to inward dak', r.reply_to_id ? `<a href="#/dak/${r.reply_to_id}">${esc(r.reply_reg)}</a>` : '')}${row(inw ? 'Date received' : 'Date dispatched', fmtD(r.entry_date))}
  ${row(inw ? 'Received from' : 'Sent to', esc(r.source))}${row('Dak type', esc(r.type_name))}${row('Description', `<span style="white-space:pre-line">${esc(r.subject)}</span>`)}${row('Related to', `<span style="white-space:pre-line">${esc(r.related_to)}</span>`)}${inw && (r.replies || []).length ? row('Reply sent vide', r.replies.map(x => `<a href="#/dak/${x.id}">${esc(x.reg_no)}</a> (${fmtD(x.entry_date)})`).join(', ')) : ''}
  ${row('Mobile number(s)', esc(r.mobile))}${row('Thana', esc(r.thana))}${row('Entered by', `${esc(r.created_name || '')} on ${fmtDT(r.created_at)}`)}</div></div>
  <div class="card"><b style="font-size:15px">Action taken</b> ${r.action_taken ? `<span class="muted small">&mdash; ${esc(r.action_taken)} on ${fmtD(r.action_date)}${r.action_name ? ' by ' + esc(r.action_name) : ''}</span>` : '<span class="muted small">&mdash; Pending</span>'}
    <div class="grid fgrid" style="margin-top:6px"><div><label>Action taken *</label><div class="row" style="flex-wrap:nowrap"><select id="k_acs" style="flex:1">${opts(acts.map(x => [x.id, x.name]), r.action_id)}</select><button type="button" data-act="addact" title="Add a new action to the list">+ New</button></div></div>
    <div id="k_acdw"><label>Action date</label><input type="date" id="k_acd" min="${esc(r.dak_date)}" max="${today}" value="${esc(r.action_date || today)}"></div>
    <div style="grid-column:1/-1"><label>Action remarks</label><textarea id="k_act" rows="3" maxlength="3000" style="width:100%">${esc(r.action_remarks || '')}</textarea></div></div>
    <div class="row" style="margin-top:8px"><button class="primary" data-act="saveact">Save action</button><span class="muted small">"Pending" is the default; choosing any other action marks this dak as actioned.</span></div></div>`;
  const pend = new Set(acts.filter(x => x.is_pending).map(x => String(x.id))), syncAct = () => { $('#k_acdw').style.display = pend.has($('#k_acs').value) ? 'none' : ''; };
  $('#k_acs').onchange = syncAct; syncAct();
  ACT.addact = () => modal('Add action', '<label>Action name *</label><input name="name" maxlength="80" required>', { onSubmit: async f => { const x = await post('/api/dak-actions', f); $('#k_acs').insertAdjacentHTML('beforeend', `<option value="${x.id}">${esc(f.name.trim())}</option>`); $('#k_acs').value = x.id; syncAct(); } });
  ACT.saveact = async b => { b.disabled = true; try { await put(`/api/dak/${id}/action`, { action_id: $('#k_acs').value, action_remarks: $('#k_act').value, action_date: $('#k_acd').value }); toast('Action saved'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
}


/* ====================== Cyber FIR register ====================== */
const CFIR_ST = { PENDING: 'Pending', CHARGESHEETED: 'Chargesheeted', CLOSURE: 'Closure' };
const cfirBadge = s => `<span class="badge ${s === 'PENDING' ? 'b-fail' : s === 'CHARGESHEETED' ? 'b-ok' : 'b-info'}">${CFIR_ST[s] || s}</span>`;
const nl = v => (v || '').split('\n').filter(Boolean);

async function pgCfirTypes() {
  const list = await api('/api/cfir-types');
  $('#main').innerHTML = `<h2>Cyber FIR types</h2><div class="row"><button class="primary" data-act="add">+ Add FIR type</button><span class="muted small">FIR types are chosen while entering a cyber FIR (new ones can also be added from the FIR form). A type that is already used can only be made Inactive.</span></div>
  <div class="tw"><table><tr><th>FIR type</th><th>Status</th><th>FIRs</th><th></th></tr>
  ${list.map(t => `<tr><td>${esc(t.name)}</td><td>${t.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td><a href="${hashLink('cfir', { type_id: t.id })}">${t.used}</a></td>
  <td class="nowrap"><button data-act="edit" data-id="${t.id}">Edit</button> <button data-act="delete" data-id="${t.id}" data-n="${esc(t.name)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">No FIR type yet - add one.</td></tr>'}</table></div>`;
  const form = t => `<label>FIR type name *</label><input name="name" maxlength="80" value="${esc(t.name || '')}" required>
    ${t.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], t.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add FIR type', form({}), { onSubmit: async f => { await post('/api/cfir-types', f); route(); } });
  ACT.edit = b => { const t = list.find(x => x.id == b.dataset.id); modal('Edit FIR type', form(t), { onSubmit: async f => { await put('/api/cfir-types/' + t.id, { name: f.name, active: f.active === '1' }); route(); } }); };
  ACT.delete = async b => { if (!confirm(`Delete FIR type "${b.dataset.n}"?\n\nOnly a type that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/cfir-types/' + b.dataset.id, { method: 'DELETE' }); toast('FIR type deleted'); route(); } catch (e) { toast(e.message, true); } };
}

async function pgCfirList(q) {
  const f = { ps_id: q.ps_id, type_id: q.type_id, status: q.status, from: q.from, to: q.to, q: q.q };
  const [res, lk] = await Promise.all([api('/api/cfir?' + qs(f)), api('/api/cfir/lookups')]), c = res.counts || {};
  $('#main').innerHTML = `<h2>Cyber FIR register</h2><div class="card noprint"><form class="row" id="cf" style="align-items:flex-end">
    <div><label>Police station</label><select name="ps_id">${opts(lk.thanas.map(t => [t.id, t.name]), q.ps_id, 'All')}</select></div>
    <div><label>FIR type</label><select name="type_id">${opts(lk.types.map(t => [t.id, t.name]), q.type_id, 'All')}</select></div>
    <div><label>FIR status</label><select name="status">${opts(Object.entries(CFIR_ST), q.status, 'All')}</select></div>
    <div><label>FIR date from</label><input type="date" name="from" value="${esc(q.from || '')}"></div><div><label>FIR date to</label><input type="date" name="to" value="${esc(q.to || '')}"></div>
    <div class="grow"><label>Search (FIR no., sections, E-Zero / NCRP no., complainant, mobile)</label><input name="q" value="${esc(q.q || '')}" style="width:100%"></div>
    <button class="primary">Search</button><a href="#/cfir"><button type="button">Reset</button></a></form>
    <div class="row" style="margin-top:8px"><a href="#/cfirnew"><button type="button" class="primary">+ New cyber FIR</button></a>
    <a href="/api/cfir/export?${qs({ ...f, format: 'xlsx' })}"><button type="button">Export Excel</button></a><a href="/api/cfir/export?${qs({ ...f, format: 'csv' })}"><button type="button">Export CSV</button></a>
    <span class="muted small">${res.total} FIR${res.total == 1 ? '' : 's'} &middot; Pending <b>${c.PENDING || 0}</b> &middot; Chargesheeted <b>${c.CHARGESHEETED || 0}</b> &middot; Closure <b>${c.CLOSURE || 0}</b>${res.items.length < res.total ? ' &middot; showing latest 1000' : ''}</span></div></div>
  <div class="tw"><table><tr><th>Police station</th><th>FIR no. / date</th><th>FIR type</th><th>Sections of law</th><th>E-Zero FIR no.</th><th>NCRP acknowledgement no.</th><th>Complainant / mobile</th><th>FIR status</th></tr>
  ${res.items.map(r => `<tr class="click" data-act="open" data-id="${r.id}"><td>${esc(r.ps_name)}</td><td class="nowrap"><b>${esc(r.fir_no)}</b><div class="muted small">${fmtD(r.fir_date)}</div></td><td class="small">${esc(r.type_name || '')}</td><td class="small">${esc(r.sections)}</td>
  <td class="small">${nl(r.ezero).map(esc).join('<br>')}</td><td class="small">${nl(r.ncrp).map(esc).join('<br>')}</td><td>${esc(r.complainant)}<div class="muted small">${esc(r.mobile || '')}</div></td>
  <td>${cfirBadge(r.status)}${r.status_date ? `<div class="muted small">${fmtD(r.status_date)}</div>` : ''}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">No cyber FIR found.</td></tr>'}</table></div>`;
  $('#cf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('cfir', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  ACT.open = b => { location.hash = '#/cfir/' + b.dataset.id; };
}

async function pgCfirForm(id) {
  const lk = await api('/api/cfir/lookups'); let r = { ps_id: '', fir_date: '', fir_no: '', sections: '', ezero: '', ncrp: '', remarks: '', type_id: '', complainant: '', mobile: '', status: 'PENDING', status_date: '' };
  if (id) r = await api('/api/cfir/' + id);
  const today = localDate(), th = lk.thanas.map(t => [t.id, t.name]), ty = lk.types.map(t => [t.id, t.name]);
  if (id && r.type_id && !ty.some(t => t[0] == r.type_id)) ty.push([r.type_id, r.type_name + ' (inactive)']);
  if (id && !th.some(t => t[0] == r.ps_id)) th.push([r.ps_id, r.ps_name + ' (inactive)']);
  $('#main').innerHTML = `<h2>${id ? 'Edit cyber FIR ' + esc(r.fir_no) : 'New cyber FIR'}</h2><div class="card"><div class="grid fgrid">
    <div><label>Police station *</label><select id="c_ps">${opts(th, r.ps_id, '-- select police station --')}</select></div>
    <div><label>FIR date *</label><input type="date" id="c_fd" max="${today}" value="${esc(r.fir_date)}"></div>
    <div><label>FIR number *</label><input id="c_no" maxlength="60" value="${esc(r.fir_no)}" placeholder="e.g. 341/2026"></div>
    <div><label>FIR type *</label><div class="row" style="flex-wrap:nowrap"><select id="c_ty" style="flex:1">${opts(ty, r.type_id, '-- select type --')}</select><button type="button" data-act="addty" title="Add a new FIR type to the list">+ New</button></div></div>
    <div><label>Sections of law *</label><input id="c_sec" maxlength="300" value="${esc(r.sections)}" placeholder="e.g. 318(4), 319(2) BNS, 66-D IT Act"></div>
    <div><label>Complainant name</label><input id="c_cn" maxlength="150" value="${esc(r.complainant)}"></div>
    <div><label>Mobile number <span class="muted small">(+91 is added)</span></label><input id="c_mob" value="${esc(r.mobile || '')}" placeholder="10 digit mobile"></div>
    <div><label>E-Zero FIR number(s) <span class="muted small">(one per line)</span></label><textarea id="c_ez" rows="3" style="width:100%">${esc(nl(r.ezero).join('\n'))}</textarea></div>
    <div><label>NCRP acknowledgement number(s) <span class="muted small">(one per line)</span></label><textarea id="c_nc" rows="3" style="width:100%">${esc(nl(r.ncrp).join('\n'))}</textarea></div>
    <div style="grid-column:1/-1"><label>Remarks</label><textarea id="c_rm" rows="2" maxlength="2000" style="width:100%">${esc(r.remarks || '')}</textarea></div>
    <div><label>FIR status *</label><select id="c_st">${opts(Object.entries(CFIR_ST), r.status)}</select></div>
    <div id="c_sdw"><label id="c_sdl">Chargesheet / closure date *</label><input type="date" id="c_sd" max="${today}" value="${esc(r.status_date || '')}"></div></div>
    <div class="row" style="margin-top:10px"><button class="primary" data-act="save">${id ? 'Save changes' : 'Save FIR'}</button><a href="#/${id ? 'cfir/' + id : 'cfir'}"><button type="button">Cancel</button></a></div></div>`;
  const sync = () => { const st = $('#c_st').value; $('#c_sdw').style.display = st === 'PENDING' ? 'none' : ''; $('#c_sdl').textContent = (st === 'CLOSURE' ? 'Closure date' : 'Chargesheet date') + ' *'; };
  $('#c_st').onchange = sync; sync();
  ACT.addty = () => modal('Add FIR type', '<label>FIR type name *</label><input name="name" maxlength="80" required>', { onSubmit: async f => { const x = await post('/api/cfir-types', f); $('#c_ty').insertAdjacentHTML('beforeend', `<option value="${x.id}">${esc(f.name.trim())}</option>`); $('#c_ty').value = x.id; } });
  ACT.save = async b => {
    b.disabled = true;
    const body = { ps_id: $('#c_ps').value, type_id: $('#c_ty').value, fir_date: $('#c_fd').value, fir_no: $('#c_no').value, sections: $('#c_sec').value, ezero: $('#c_ez').value, ncrp: $('#c_nc').value, complainant: $('#c_cn').value, mobile: $('#c_mob').value, status: $('#c_st').value, status_date: $('#c_sd').value, remarks: $('#c_rm').value };
    try { const x = id ? (await put('/api/cfir/' + id, body), { id }) : await post('/api/cfir', body); toast(id ? 'FIR updated' : 'FIR saved'); location.hash = '#/cfir/' + x.id; }
    catch (e) { toast(e.message, true); b.disabled = false; }
  };
}

async function pgCfirView(id) {
  const r = await api('/api/cfir/' + id), today = localDate();
  const row = (l, v) => `<div>${l}</div><div>${v || '<span class="muted">-</span>'}</div>`;
  $('#main').innerHTML = `<div class="row noprint"><a href="#/cfir"><button>&laquo; Cyber FIR register</button></a><a href="#/cfiredit/${id}"><button>Edit details</button></a></div>
  <div class="card"><h2 style="margin-top:0">FIR ${esc(r.fir_no)} ${cfirBadge(r.status)}</h2><div class="kv" style="grid-template-columns:230px 1fr">
  ${row('Police station', esc(r.ps_name))}${row('FIR date', fmtD(r.fir_date))}${row('FIR number', esc(r.fir_no))}${row('FIR type', esc(r.type_name))}${row('Sections of law', esc(r.sections))}
  ${row('E-Zero FIR number(s)', nl(r.ezero).map(esc).join('<br>'))}${row('NCRP acknowledgement number(s)', nl(r.ncrp).map(esc).join('<br>'))}
  ${row('Complainant name', esc(r.complainant))}${row('Mobile number', esc(r.mobile))}${row('FIR status', cfirBadge(r.status))}${r.status !== 'PENDING' ? row(r.status === 'CLOSURE' ? 'Closure date' : 'Chargesheet date', fmtD(r.status_date)) : ''}
  ${row('Remarks', `<span style="white-space:pre-line">${esc(r.remarks)}</span>`)}${row('Entered by', `${esc(r.created_name || '')} on ${fmtDT(r.created_at)}`)}</div></div>
  <div class="card"><b style="font-size:15px">Update FIR status</b><div class="row" style="margin-top:6px;align-items:flex-end"><div><label>FIR status</label><select id="c_st">${opts(Object.entries(CFIR_ST), r.status)}</select></div>
  <div id="c_sdw"><label id="c_sdl">Chargesheet / closure date</label><input type="date" id="c_sd" min="${esc(r.fir_date)}" max="${today}" value="${esc(r.status_date || today)}"></div>
  <button class="primary" data-act="savest">Update status</button></div></div>`;
  const sync = () => { const st = $('#c_st').value; $('#c_sdw').style.display = st === 'PENDING' ? 'none' : ''; $('#c_sdl').textContent = (st === 'CLOSURE' ? 'Closure date' : 'Chargesheet date') + ' *'; };
  $('#c_st').onchange = sync; sync();
  ACT.savest = async b => { b.disabled = true; try { await put(`/api/cfir/${id}/status`, { status: $('#c_st').value, status_date: $('#c_sd').value }); toast('FIR status updated'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
}

/* ====================== accused profile (cases, persons, head-wise information, family tree) ====================== */
let AP_META = null;
const apMeta = async () => AP_META || (AP_META = await api('/api/ap/meta'));
const AP_CATS = { ACCUSED: 'Accused', SUSPECT: 'Suspect', ASSOCIATE: 'Family / associate' };
const apBadge = c => `<span class="badge ${c === 'ACCUSED' ? 'b-rej' : c === 'SUSPECT' ? 'b-pending' : 'b-info'}">${esc(AP_CATS[c] || c)}</span>`;
const apPhoto = (id, cls = 'apth') => id ? `<img class="${cls}" src="/api/ap/photos/${id}" alt="photo" loading="lazy">` : `<span class="${cls} apnoph">&#128100;</span>`;
const apBy = i => `${esc(i.by_name || '')}<div class="muted small">${esc(roleLabel({ role: i.by_role, ps_name: i.by_ps }))} &middot; ${fmtDT(i.created_at)}</div>`;
const mapLink = (lat, lng) => lat == null ? '' : `<a href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=17/${lat}/${lng}" target="_blank" rel="noopener noreferrer">${lat}, ${lng} (open map)</a>`;

async function pgApHeads() {
  const list = await api('/api/ap/heads'); AP_META = null;
  $('#main').innerHTML = `<h2>Accused profile - information heads</h2><div class="row"><button class="primary" data-act="add">+ Add head</button><span class="muted small">Heads are the categories in which information is fed for an accused (Mobile, Bank account, Gold loan ...). Add a new head whenever needed; it appears at once in every profile. A head that already has entries can only be made Inactive.</span></div>
  <div class="tw"><table><tr><th>Head</th><th>Label of 1st field</th><th>Label of main value</th><th>Section in profile</th><th>Cross-match</th><th>Date</th><th>Status</th><th>Entries</th><th></th></tr>
  ${list.map(h => `<tr><td><b>${esc(h.label)}</b> ${h.builtin ? '<span class="badge">Standard</span>' : ''}</td><td>${esc(h.lab)}</td><td>${esc(h.val)}</td><td>${esc(h.grp)}</td><td>${h.match ? 'Yes' : '-'}</td><td>${h.date ? 'Yes' : '-'}</td><td>${h.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td>${h.used}</td>
  <td class="nowrap"><button data-act="edit" data-k="${h.key}">Edit</button>${h.builtin ? '' : ` <button data-act="del" data-k="${h.key}" data-n="${esc(h.label)}">Delete</button>`}</td></tr>`).join('')}</table></div>`;
  const groups = [...new Set(list.map(h => h.grp))];
  const form = h => `<label>Head name *</label><input name="label" maxlength="80" value="${esc(h.label || '')}" required placeholder="e.g. Gold Loan Accounts">
    <label style="margin-top:8px">Label of first field (optional)</label><input name="lab" maxlength="80" value="${esc(h.lab || '')}" placeholder="e.g. Lender / bank name">
    <label style="margin-top:8px">Label of main value *</label><input name="val" maxlength="80" value="${esc(h.val || 'Details')}" placeholder="e.g. Loan number">
    <label style="margin-top:8px">Section of the profile</label><input name="grp" list="aphg" maxlength="60" value="${esc(h.grp || 'Other')}"><datalist id="aphg">${groups.map(g => `<option value="${esc(g)}">`).join('')}</datalist>
    ${h.builtin ? '' : `<label class="row" style="gap:6px;margin-top:8px"><input type="checkbox" name="match" value="1" ${h.match ? 'checked' : ''}> Warn when the same value is recorded for another person</label>
    <label class="row" style="gap:6px"><input type="checkbox" name="has_date" value="1" ${h.date ? 'checked' : ''}> Ask for a date with each entry</label>`}
    ${h.key ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], h.active ? '1' : '0')}</select>` : ''}`;
  const body = f => ({ label: f.label, lab: f.lab, val: f.val, grp: f.grp, match: !!f.match, has_date: !!f.has_date, active: f.active !== '0' });
  ACT.add = () => modal('Add information head', form({}), { onSubmit: async f => { await post('/api/ap/heads', body(f)); toast('Head added'); route(); } });
  ACT.edit = b => { const h = list.find(x => x.key === b.dataset.k); modal('Edit head', form(h), { onSubmit: async f => { await put('/api/ap/heads/' + h.key, body(f)); route(); } }); };
  ACT.del = async b => { if (!confirm(`Delete head "${b.dataset.n}"?\n\nOnly a head without entries can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/ap/heads/' + b.dataset.k, { method: 'DELETE' }); toast('Head deleted'); route(); } catch (e) { toast(e.message, true); } };
}

/* ---- cases ---- */
async function pgApCases(q) {
  const m = await apMeta(), r = await api('/api/ap/cases?' + qs({ q: q.q, ps_id: q.ps_id }));
  $('#main').innerHTML = `<h2>Accused profile - cases</h2>
  <form class="card row" id="apf" style="align-items:flex-end"><div><label>Search</label><input name="q" value="${esc(q.q || '')}" placeholder="FIR no., case no., accused name, section, crime type"></div>
  <div><label>Police station</label><select name="ps_id">${opts(m.thanas.map(t => [t.id, t.name]), q.ps_id, 'All')}</select></div><button class="primary">Filter</button><a href="#/apcases"><button type="button">Reset</button></a>
  <span class="right"><a href="#/apcasenew"><button type="button" class="primary">+ New case</button></a></span></form>
  <div class="tw"><table><tr><th>Case no.</th><th>FIR no. / date</th><th>Police station</th><th>Sections of law</th><th>Crime type</th><th>Accused / suspects</th></tr>
  ${r.items.map(c => `<tr class="click" data-href="#/apcase/${c.id}"><td><a href="#/apcase/${c.id}">${esc(c.case_no)}</a></td><td>${esc(c.fir_no)}<div class="muted small">${fmtD(c.fir_date)}</div></td><td>${esc(c.ps_name)}</td><td class="small">${esc(c.sections)}</td><td>${esc(c.crime_type)}</td><td>${c.n_persons}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">No case found. Use "+ New case" to create one.</td></tr>'}</table></div>`;
  $('#apf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('apcases', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  $$('tr.click').forEach(t => t.onclick = e => { if (!e.target.closest('a')) location.hash = t.dataset.href; });
}
async function pgApCaseForm(id) {
  const m = await apMeta(), today = localDate();
  const r = id ? await api('/api/ap/cases/' + id) : { ps_id: '', fir_no: '', fir_date: '', sections: '', crime_type: '', offence_date: '', scene_address: '', scene_details: '', scene_lat: '', scene_lng: '', brief: '' };
  $('#main').innerHTML = `<h2>${id ? 'Edit case ' + esc(r.case_no) : 'New case'}</h2><div class="card"><div class="grid fgrid dakgrid">
    <div><label>Police station *</label><select id="a_ps">${opts(m.thanas.map(t => [t.id, t.name]), r.ps_id, '-- select --')}</select></div>
    <div><label>FIR date *</label><input type="date" id="a_fd" max="${today}" value="${esc(r.fir_date)}"></div>
    <div><label>FIR number *</label><input id="a_no" maxlength="60" value="${esc(r.fir_no)}"></div>
    <div><label>Sections of law *</label><input id="a_sec" maxlength="300" value="${esc(r.sections)}" placeholder="e.g. 318(4), 319(2) BNS"></div>
    <div><label>Type of crime</label><input id="a_ct" list="a_ctl" maxlength="150" value="${esc(r.crime_type)}"><datalist id="a_ctl">${[...new Set(m.crime_types)].map(x => `<option value="${esc(x)}">`).join('')}</datalist></div>
    <div><label>Date of offence</label><input type="date" id="a_od" max="${today}" value="${esc(r.offence_date)}"></div>
    <div style="grid-column:1/-1"><label>Crime scene - address / place</label><input id="a_sa" maxlength="500" value="${esc(r.scene_address)}"></div>
    <div><label>Crime scene - latitude</label><input id="a_la" inputmode="decimal" placeholder="e.g. 22.719568" value="${esc(r.scene_lat ?? '')}"></div>
    <div><label>Crime scene - longitude</label><input id="a_ln" inputmode="decimal" placeholder="e.g. 75.857727" value="${esc(r.scene_lng ?? '')}"></div>
    <div style="grid-column:1/-1"><label>Crime scene details</label><textarea id="a_sd" rows="3" maxlength="3000">${esc(r.scene_details)}</textarea></div>
    <div style="grid-column:1/-1"><label>Brief facts of the case</label><textarea id="a_br" rows="4" maxlength="4000">${esc(r.brief)}</textarea></div></div>
    <div class="row" style="margin-top:12px"><button class="primary" data-act="save">${id ? 'Save changes' : 'Create case'}</button><a href="#/${id ? 'apcase/' + id : 'apcases'}"><button type="button">Cancel</button></a></div></div>`;
  ACT.save = async b => { b.disabled = true; try {
    const body = { ps_id: $('#a_ps').value, fir_date: $('#a_fd').value, fir_no: $('#a_no').value, sections: $('#a_sec').value, crime_type: $('#a_ct').value, offence_date: $('#a_od').value, scene_address: $('#a_sa').value, scene_lat: $('#a_la').value, scene_lng: $('#a_ln').value, scene_details: $('#a_sd').value, brief: $('#a_br').value };
    const x = id ? (await put('/api/ap/cases/' + id, body), { id }) : await post('/api/ap/cases', body);
    toast(id ? 'Case updated' : 'Case ' + x.case_no + ' created - now add the accused / suspects'); location.hash = '#/apcase/' + x.id; } catch (e) { toast(e.message, true); b.disabled = false; } };
}
function apPersonFields(p = {}, quick = false) {
  return `<div class="grid"><div><label>Name *</label><input name="name" maxlength="150" value="${esc(p.name || '')}" required></div>
  <div><label>Alias / nick name</label><input name="alias" maxlength="200" value="${esc(p.alias || '')}"></div>
  <div><label>Father / husband name</label><input name="father_name" maxlength="150" value="${esc(p.father_name || '')}"></div>
  <div><label>Gender</label><select name="gender">${opts([['M', 'Male'], ['F', 'Female'], ['O', 'Other']], p.gender, '-')}</select></div>
  <div><label>Age</label><input name="age" inputmode="numeric" maxlength="3" value="${esc(p.age ?? '')}"></div>
  ${quick ? '<div><label>Mobile number</label><input name="mobile" inputmode="tel" maxlength="20"></div>' : `<div><label>Date of birth</label><input type="date" name="dob" max="${localDate()}" value="${esc(p.dob || '')}"></div>`}
  <div><label>Occupation</label><input name="occupation" maxlength="150" value="${esc(p.occupation || '')}"></div>
  ${quick ? '' : `<div><label>Gang / group name</label><input name="gang_name" maxlength="150" value="${esc(p.gang_name || '')}"></div>`}</div>
  <label style="margin-top:8px">Address</label><textarea name="address" rows="2" maxlength="800">${esc(p.address || '')}</textarea>
  ${quick ? '' : `<h4 style="margin:14px 0 6px">Physical description &amp; habits</h4><div class="grid">
  <div><label>Physical complexion / build</label><input name="build" list="ap_bd" maxlength="100" value="${esc(p.build || '')}"><datalist id="ap_bd">${['Slim', 'Medium', 'Heavy', 'Athletic', 'Stout'].map(x => `<option value="${x}">`).join('')}</datalist></div>
  <div><label>Skin colour</label><input name="skin_color" list="ap_sk" maxlength="100" value="${esc(p.skin_color || '')}"><datalist id="ap_sk">${['Fair', 'Wheatish', 'Brown', 'Dark', 'Very fair'].map(x => `<option value="${x}">`).join('')}</datalist></div>
  <div><label>Height (cm)</label><input name="height_cm" inputmode="decimal" maxlength="6" value="${esc(p.height_cm || '')}" placeholder="e.g. 170"></div>
  <div><label>Weight (kg)</label><input name="weight_kg" inputmode="decimal" maxlength="6" value="${esc(p.weight_kg || '')}" placeholder="e.g. 68"></div>
  <div><label>Hair style</label><input name="hair_style" maxlength="150" value="${esc(p.hair_style || '')}" placeholder="e.g. Short, black, curly / bald"></div>
  <div><label>Eye colour</label><input name="eye_color" list="ap_ey" maxlength="100" value="${esc(p.eye_color || '')}"><datalist id="ap_ey">${['Black', 'Dark brown', 'Brown', 'Hazel', 'Green', 'Grey', 'Blue'].map(x => `<option value="${x}">`).join('')}</datalist></div></div>
  <label style="margin-top:8px">Habits (drinking, gambling, tobacco, hangouts ...)</label><textarea name="habits" rows="2" maxlength="300">${esc(p.habits || '')}</textarea>
  <label style="margin-top:8px">Identification marks (tattoo, scar, mole ...)</label><textarea name="marks" rows="2" maxlength="300">${esc(p.marks || '')}</textarea>`}
  ${quick ? '' : `<label style="margin-top:8px">Remarks</label><textarea name="remarks" rows="2" maxlength="2000">${esc(p.remarks || '')}</textarea>`}`;
}
async function pgApCaseView(id) {
  const c = await api('/api/ap/cases/' + id);
  const row = (l, v) => `<div>${l}</div><div>${v || '<span class="muted">-</span>'}</div>`;
  $('#main').innerHTML = `<div class="row noprint"><a href="#/apcases"><button>&laquo; Cases</button></a><a href="#/apcaseedit/${id}"><button>Edit case details</button></a><button class="primary" data-act="addacc">+ Add accused / suspect</button></div>
  <div class="card"><h2 style="margin-top:0">Case ${esc(c.case_no)} &mdash; FIR ${esc(c.fir_no)}</h2><div class="kv" style="grid-template-columns:230px 1fr">
  ${row('Police station', esc(c.ps_name))}${row('FIR date', fmtD(c.fir_date))}${row('FIR number', esc(c.fir_no))}${row('Sections of law', esc(c.sections))}${row('Type of crime', esc(c.crime_type))}${row('Date of offence', fmtD(c.offence_date))}
  ${row('Crime scene - address', esc(c.scene_address))}${row('Crime scene - lat / long', mapLink(c.scene_lat, c.scene_lng))}${row('Crime scene details', `<span style="white-space:pre-line">${esc(c.scene_details)}</span>`)}
  ${row('Brief facts', `<span style="white-space:pre-line">${esc(c.brief)}</span>`)}${row('Entered by', `${esc(c.created_name || '')} on ${fmtDT(c.created_at)}`)}</div></div>
  <h3>Accused / suspects in this case (${c.persons.length})</h3><div class="apgrid">
  ${c.persons.map(p => `<div class="card apcard"><a href="#/ap/${p.id}">${apPhoto(p.photo_id, 'apth big')}</a><div><b><a href="#/ap/${p.id}">${esc(p.name)}</a></b> ${apBadge(p.role)}<div class="muted small">${esc(p.alias ? 'Alias: ' + p.alias : '')}</div><div class="muted small">${esc(p.father_name ? 'S/o ' + p.father_name : '')}</div>
  <div class="row" style="margin-top:6px"><a href="#/ap/${p.id}"><button>Open profile</button></a><button data-act="unlink" data-p="${p.id}" data-n="${esc(p.name)}">Remove from case</button></div></div></div>`).join('') || '<div class="muted">No accused / suspect added yet.</div>'}</div>`;
  ACT.addacc = async () => {
    const found = (await api('/api/ap/persons?q=')).items;
    modal('Add accused / suspect to case ' + c.case_no, `<div class="row"><label><input type="radio" name="mode" value="old"> Existing person</label><label><input type="radio" name="mode" value="new" checked> New person</label>
    <div><label>Role</label><select name="role">${opts([['ACCUSED', 'Accused'], ['SUSPECT', 'Suspect']], 'ACCUSED')}</select></div></div>
    <div id="m_old" style="display:none"><label>Search existing person (type name / mobile)</label><input id="m_q" list="m_ql" autocomplete="off"><datalist id="m_ql"></datalist><div class="muted small" id="m_h"></div></div>
    <div id="m_new" style="margin-top:8px">${apPersonFields({}, true)}</div>`, { submit: 'Add', onSubmit: async (f) => {
      const body = { role: f.role };
      if (f.mode === 'old') { const v = ($('#m_q').value.match(/#(\d+)\s*$/) || [])[1]; if (!v) throw new Error('Select a person from the list'); body.person_id = +v; } else body.new = f;
      const x = await post(`/api/ap/cases/${id}/persons`, body); toast('Added'); location.hash = '#/ap/' + x.person_id; } });
    const sync = () => { const old = $('input[name=mode]:checked').value === 'old'; $('#m_old').style.display = old ? '' : 'none'; $('#m_new').style.display = old ? 'none' : ''; $$('#m_new [name=name]').forEach(i => i.required = !old); };
    $$('input[name=mode]').forEach(r => r.onchange = sync); sync();
    let t; $('#m_q').oninput = () => { clearTimeout(t); t = setTimeout(async () => { const v = $('#m_q').value.trim(); if (v.length < 2 || /#\d+$/.test(v)) return; const r = (await api('/api/ap/persons?q=' + encodeURIComponent(v))).items; $('#m_ql').innerHTML = r.map(p => `<option value="${esc(p.name)} #${p.id}">${esc((p.alias ? p.alias + ' | ' : '') + (p.mobiles || '') + ' | ' + (AP_CATS[p.category] || ''))}</option>`).join(''); $('#m_h').textContent = r.length + ' match(es)'; }, 250); };
  };
  ACT.unlink = async b => { if (!confirm(`Remove ${b.dataset.n} from this case?\n\nThe person's profile and all information stay saved.`)) return; try { await api(`/api/ap/cases/${id}/persons/${b.dataset.p}`, { method: 'DELETE' }); route(); } catch (e) { toast(e.message, true); } };
}

/* ---- persons ---- */
async function pgApList(q) {
  const r = await api('/api/ap/persons?' + qs({ q: q.q, category: q.category }));
  $('#main').innerHTML = `<h2>Accused profiles</h2>
  <form class="card row" id="apf" style="align-items:flex-end"><div style="min-width:320px"><label>Search (name, alias, mobile, IMEI, Aadhaar, PAN, account, VPA, vehicle, social id ...)</label><input name="q" style="width:100%" value="${esc(q.q || '')}"></div>
  <div><label>Category</label><select name="category">${opts(Object.entries(AP_CATS), q.category, 'Accused + suspects')}</select></div><button class="primary">Search</button><a href="#/ap"><button type="button">Reset</button></a>
  <span class="right"><a href="#/apnew"><button type="button">+ New person</button></a> <a href="#/apcasenew"><button type="button" class="primary">+ New case</button></a></span></form>
  <div class="tw"><table><tr><th></th><th>Name</th><th>Father / husband</th><th>Mobile(s)</th><th>Gang</th><th>Cases</th><th>Info entries</th></tr>
  ${r.items.map(p => `<tr class="click" data-href="#/ap/${p.id}"><td style="width:54px">${apPhoto(p.photo_id)}</td><td><a href="#/ap/${p.id}"><b>${esc(p.name)}</b></a> ${apBadge(p.category)}<div class="muted small">${esc(p.alias ? 'Alias: ' + p.alias : '')}</div></td>
  <td>${esc(p.father_name)}</td><td class="small">${esc(p.mobiles || '')}</td><td>${esc(p.gang_name)}</td><td>${p.n_cases}</td><td>${p.n_items}</td></tr>`).join('') || '<tr><td colspan="7" class="muted">No profile found. Create a case and add the accused, or use "+ New person".</td></tr>'}</table></div>`;
  $('#apf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('ap', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  $$('tr.click').forEach(t => t.onclick = e => { if (!e.target.closest('a')) location.hash = t.dataset.href; });
}
async function pgApPersonForm(id) {
  const p = id ? await api('/api/ap/persons/' + id) : { category: 'ACCUSED' };
  $('#main').innerHTML = `<h2>${id ? 'Edit ' + esc(p.name) : 'New person profile'}</h2><form class="card" id="pf"><div class="grid"><div><label>Category *</label><select name="category">${opts(Object.entries(AP_CATS), p.category)}</select></div></div><div style="margin-top:8px">${apPersonFields(p)}</div>
  <div class="row" style="margin-top:12px"><button class="primary">${id ? 'Save changes' : 'Create profile'}</button><a href="#/${id ? 'ap/' + id : 'ap'}"><button type="button">Cancel</button></a></div></form>`;
  $('#pf').onsubmit = async e => { e.preventDefault(); const b = $('#pf button.primary'); b.disabled = true; try { const f = Object.fromEntries(new FormData(e.target)); const x = id ? (await put('/api/ap/persons/' + id, f), { id }) : await post('/api/ap/persons', f); toast('Saved'); location.hash = '#/ap/' + x.id; } catch (er) { toast(er.message, true); b.disabled = false; } };
}

/* ---- the compiled profile ---- */
async function pgApView(id) {
  const m = await apMeta(), p = await api('/api/ap/persons/' + id), H = Object.fromEntries(m.heads.map(h => [h.key, h]));
  const byHead = {}; p.items.forEach(i => (byHead[i.head] = byHead[i.head] || []).push(i));
  const gm = new Map(); m.heads.filter(h => h.active || (byHead[h.key] || []).length).forEach(h => { if (!gm.has(h.grp)) gm.set(h.grp, []); gm.get(h.grp).push(h.key); });
  const groups = [...gm.entries()];
  const row = (l, v) => `<div>${l}</div><div>${v || '<span class="muted">-</span>'}</div>`;
  const itemTable = h => { const L = byHead[h] || [], d = H[h]; return `<div class="apsec aphead ${L.length ? '' : 'noprint'}"><div class="row aph"><b>${esc(d.label)}</b> <span class="muted small">(${L.length})</span><span class="right noprint">${d.active ? `<button data-act="additem" data-h="${h}">+ Add</button>` : '<span class="muted small">inactive</span>'}</span></div>
    ${L.length ? L.map(i => `<div class="apitem"><div><b>${esc(i.value)}</b>${i.label ? ` <span class="muted">(${esc(i.label)})</span>` : ''}${i.item_date ? ` <span class="muted small">&middot; ${fmtD(i.item_date)}</span>` : ''}</div>
      ${i.details ? `<div class="small" style="white-space:pre-line">${esc(i.details)}</div>` : ''}${i.case_no ? `<div class="muted small">Case ${esc(i.case_no)}</div>` : ''}
      <div class="muted small">Source: ${esc(i.source)} &middot; ${esc(i.by_name || '')} (${esc(roleLabel({ role: i.by_role, ps_name: i.by_ps }))}), ${fmtDT(i.created_at)}</div>
      <div class="noprint apact"><button data-act="edititem" data-id="${i.id}">Edit</button> <button class="danger" data-act="delitem" data-id="${i.id}">Delete</button></div></div>`).join('') : '<div class="muted small noprint">Nothing recorded yet.</div>'}</div>`; };
  const rels = p.relations;
  const relRows = rl => rl.map(r => `<tr><td style="width:54px"><a href="#/ap/${r.person.id}">${apPhoto(r.person.photo_id)}</a></td><td><a href="#/ap/${r.person.id}"><b>${esc(r.person.name)}</b></a> ${apBadge(r.person.category)}<div class="muted small">${esc(r.person.alias ? 'Alias: ' + r.person.alias : '')}${r.person.father_name ? ' S/o ' + esc(r.person.father_name) : ''}</div></td><td><span class="badge b-info">${esc(r.label)}</span>${r.remarks ? `<div class="muted small">${esc(r.remarks)}</div>` : ''}</td>
    <td class="small">${esc(r.person.mobiles.join(', '))}</td><td class="small">${esc(r.person.imeis.join(', '))}</td><td class="small">${esc(r.person.address)}</td><td class="noprint nowrap"><button class="danger" data-act="delrel" data-id="${r.id}">Remove</button></td></tr>`).join('');
  const relTable = (title, rl) => `<div class="apsec ${rl.length ? '' : 'noprint'}"><div class="row aph"><b>${title}</b> <span class="muted small">(${rl.length})</span></div>${rl.length ? `<div class="tw"><table class="apt"><tr><th></th><th>Name</th><th>Relation</th><th>Mobile</th><th>IMEI</th><th>Address</th><th class="noprint"></th></tr>${relRows(rl)}</table></div>` : '<div class="muted small noprint">Nothing recorded yet.</div>'}</div>`;
  $('#main').innerHTML = `<div class="row noprint"><a href="#/ap"><button>&laquo; Profiles</button></a><a href="#/apedit/${id}"><button>Edit basic details</button></a><button class="primary" data-act="additem" data-h="">+ Add information</button><button data-act="addphoto">+ Photograph</button>
  <button data-act="addrel">+ Family / friend / gang member</button><a href="#/aptree/${id}"><button>Family tree</button></a><button data-act="apprint" title="Prints on A4, portrait">Print profile (A4)</button></div>
  <div id="apprint"><div class="card apmain">${apPhoto(p.photos[0] && p.photos[0].id, 'apth huge')}<div style="flex:1"><h2 style="margin-top:0">${esc(p.name)} ${apBadge(p.category)}</h2><div class="kv" style="grid-template-columns:170px 1fr">
  ${row('Alias / nick name', esc(p.alias))}${row('Father / husband name', esc(p.father_name))}${row('Gender', esc({ M: 'Male', F: 'Female', O: 'Other' }[p.gender] || ''))}${row('Age / date of birth', esc([p.age ? p.age + ' yrs' : '', p.dob ? fmtD(p.dob) : ''].filter(Boolean).join(' / ')))}
  ${row('Occupation', esc(p.occupation))}${row('Physical complexion / build', esc(p.build))}${row('Skin colour', esc(p.skin_color))}${row('Height / weight', esc([p.height_cm ? p.height_cm + ' cm' : '', p.weight_kg ? p.weight_kg + ' kg' : ''].filter(Boolean).join(' / ')))}${row('Hair style', esc(p.hair_style))}${row('Eye colour', esc(p.eye_color))}${row('Habits', esc(p.habits))}${row('Identification marks', esc(p.marks))}${row('Address', `<span style="white-space:pre-line">${esc(p.address)}</span>`)}${row('Gang / group', esc(p.gang_name))}${row('Remarks', `<span style="white-space:pre-line">${esc(p.remarks)}</span>`)}
  ${row('Profile created by', `${esc(p.created_name)} on ${fmtDT(p.created_at)}`)}</div></div></div>
  ${p.matches.length ? `<div class="card" style="border-color:var(--warn)"><b style="color:var(--warn)">&#9888; Same identifier found in other profile(s)</b><div class="tw"><table class="apt"><tr><th>Identifier</th><th>Value</th><th>Also recorded for</th></tr>${p.matches.map(x => `<tr><td>${esc(H[x.head].label)}</td><td><b>${esc(x.value)}</b></td><td><a href="#/ap/${x.person.id}">${esc(x.person.name)}</a> ${apBadge(x.person.category)}</td></tr>`).join('')}</table></div></div>` : ''}
  <div class="card noprint"><div class="row aph"><b>Information added to this profile</b> <span class="muted small">(${p.items.length} entries &middot; any Cyber Cell / admin user can open this profile and add more with its source)</span></div>
  ${p.items.length ? `<div class="tw"><table class="apt"><tr><th>When</th><th>Added by</th><th>Head</th><th>Information</th><th>Source</th></tr>${[...p.items].sort((x, y) => (y.created_at || '').localeCompare(x.created_at || '') || y.id - x.id).slice(0, 8).map(i => `<tr><td class="nowrap">${fmtDT(i.created_at)}</td><td>${esc(i.by_name || '')}<div class="muted small">${esc(roleLabel({ role: i.by_role, ps_name: i.by_ps }))}</div></td><td>${esc(H[i.head] ? H[i.head].label : i.head)}</td><td><b>${esc(i.value)}</b>${i.label ? ` <span class="muted small">(${esc(i.label)})</span>` : ''}</td><td>${esc(i.source)}</td></tr>`).join('')}</table></div>${p.items.length > 8 ? '<div class="muted small">Latest 8 shown - all entries are listed head-wise below.</div>' : ''}` : '<div class="muted small">Nothing added yet.</div>'}</div>
  <div class="card"><div class="row aph"><b>Cases</b> <span class="muted small">(${p.cases.length})</span></div>${p.cases.length ? `<div class="tw"><table class="apt"><tr><th>Case no.</th><th>FIR no. / date</th><th>Police station</th><th>Sections of law</th><th>Role</th><th>Crime scene</th></tr>
  ${p.cases.map(c => `<tr><td><a href="#/apcase/${c.id}">${esc(c.case_no)}</a></td><td>${esc(c.fir_no)}<div class="muted small">${fmtD(c.fir_date)}</div></td><td>${esc(c.ps_name)}</td><td class="small">${esc(c.sections)}</td><td>${apBadge(c.role)}</td><td class="small">${esc(c.scene_address)}<div>${mapLink(c.scene_lat, c.scene_lng)}</div></td></tr>`).join('')}</table></div>` : '<div class="muted small">Not linked to any case. Open a case and use "+ Add accused / suspect".</div>'}</div>
  <div class="card apsec ${p.photos.length ? '' : 'noprint'}"><div class="row aph"><b>Photographs</b> <span class="muted small">(${p.photos.length})</span></div><div class="apgal">${p.photos.map(f => `<figure data-act="viewphoto" data-id="${f.id}">${apPhoto(f.id, 'apimg')}<figcaption class="small">${esc(f.caption)}<div class="muted">${esc(f.by_name || '')} &middot; ${fmtD(f.created_at)}</div></figcaption></figure>`).join('') || '<span class="muted small">No photograph.</span>'}</div></div>
  <div class="card"><h3 style="margin:0 0 8px">Information (head-wise)</h3><div class="aphgrid">${groups.flatMap(([t, hs]) => hs).map(itemTable).join('')}</div></div>
  <div class="card${rels.length ? '' : ' noprint'}"><h3 style="margin:0 0 6px">Family, friends, gang &amp; associates</h3>${relTable('Family members', rels.filter(r => r.family))}${relTable('Friends, gang members &amp; associates', rels.filter(r => !r.family))}</div></div>`;
  const sources = m.sources;
  const itemForm = (head, i = {}) => { const d = H[head]; return `${d.lab ? `<label>${esc(d.lab)}</label><input name="label" maxlength="150" value="${esc(i.label || '')}"${head === 'SOCIAL' || head === 'ECOM' ? ' list="ap_pl"' : ''}>` : ''}
    <label style="margin-top:6px">${esc(d.val)} *</label><input name="value" maxlength="500" value="${esc(i.value || '')}" required>
    <label style="margin-top:6px">Details</label><textarea name="details" rows="2" maxlength="2000">${esc(i.details || '')}</textarea>
    ${d.date ? `<label style="margin-top:6px">Date</label><input type="date" name="item_date" value="${esc(i.item_date || '')}">` : ''}
    <label style="margin-top:6px">Source of information *</label><input name="source" list="ap_src" required maxlength="150" value="${esc(i.source || '')}" placeholder="e.g. Interrogation, Informer, Bank reply"><datalist id="ap_src">${sources.map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <datalist id="ap_pl">${['Facebook', 'Instagram', 'WhatsApp', 'Telegram', 'X (Twitter)', 'YouTube', 'Snapchat', 'Amazon', 'Flipkart', 'Meesho', 'Myntra', 'OLX', 'Swiggy', 'Zomato'].map(x => `<option value="${x}">`).join('')}</datalist>
    ${p.cases.length ? `<label style="margin-top:6px">Related case (optional)</label><select name="case_id">${opts(p.cases.map(c => [c.id, c.case_no + ' - FIR ' + c.fir_no]), i.case_id, '-')}</select>` : ''}`; };
  ACT.additem = b => { const h0 = b.dataset.h;
    modal('Add information' + (h0 ? ' - ' + H[h0].label : ''), `${h0 ? `<input type="hidden" name="head" value="${h0}">` : `<label>Head *</label><select name="head" id="ai_h">${opts(m.heads.filter(h => h.active).map(h => [h.key, h.label]), 'MOBILE')}</select>`}<div id="ai_f">${itemForm(h0 || 'MOBILE')}</div><label class="row" style="gap:6px;margin-top:10px"><input type="checkbox" name="more" value="1"> Save and add another entry in this head</label>`,
      { submit: 'Save', onSubmit: async (f, form) => { const more = f.more; delete f.more; const x = await post(`/api/ap/persons/${id}/items`, f); toast(x.also_with.length ? 'Saved. Note: the same value is also recorded for ' + x.also_with.join(', ') : 'Saved');
        if (more) { ['label', 'value', 'details', 'item_date'].forEach(n => { const e = form.elements[n]; if (e) e.value = ''; }); const v = form.elements.value; if (v) v.focus(); route(); return false; } route(); } });
    const sel = $('#ai_h'); if (sel) sel.onchange = () => { $('#ai_f').innerHTML = itemForm(sel.value); }; };
  ACT.edititem = b => { const i = p.items.find(x => x.id == b.dataset.id); modal('Edit - ' + H[i.head].label, itemForm(i.head, i), { submit: 'Save changes', onSubmit: async f => { await put('/api/ap/items/' + i.id, f); toast('Updated'); route(); } }); };
  ACT.delitem = async b => { const i = p.items.find(x => x.id == b.dataset.id); if (!confirm(`Delete this entry?\n\n${H[i.head].label}: ${i.value}\n\nIt was entered by ${i.by_name}. Only the person who entered it or the System Admin can delete it.`)) return; try { await api('/api/ap/items/' + i.id, { method: 'DELETE' }); toast('Deleted'); route(); } catch (e) { toast(e.message, true); } };
  ACT.delrel = async b => { if (!confirm('Remove this relation? (The other person\'s profile stays saved.)')) return; try { await api('/api/ap/relations/' + b.dataset.id, { method: 'DELETE' }); route(); } catch (e) { toast(e.message, true); } };
  ACT.addrel = () => apRelModal(id, p.name, route);
  ACT.addphoto = () => apPhotoModal(id);
  ACT.viewphoto = b => { const f = p.photos.find(x => x.id == b.dataset.id);
    modal(f.caption || 'Photograph', `<div style="text-align:center"><img src="/api/ap/photos/${f.id}" style="max-width:100%;max-height:70vh"></div><div class="muted small" style="margin-top:6px">${esc(f.source ? 'Source: ' + f.source + ' | ' : '')}Added by ${esc(f.by_name || '')} on ${fmtDT(f.created_at)}</div>
    <div class="row" style="margin-top:8px"><button type="button" data-act="mainph" data-id="${f.id}">Use as main photograph</button><button type="button" class="danger" data-act="delph" data-id="${f.id}">Delete photograph</button></div>`); };
  ACT.mainph = async b => { try { await put('/api/ap/photos/' + b.dataset.id, { main: true }); $('#modal-root').innerHTML = ''; route(); } catch (e) { toast(e.message, true); } };
  ACT.delph = async b => { if (!confirm('Delete this photograph?')) return; try { await api('/api/ap/photos/' + b.dataset.id, { method: 'DELETE' }); $('#modal-root').innerHTML = ''; route(); } catch (e) { toast(e.message, true); } };
  ACT.apprint = () => printHtml(`<div class="apprint"><h2 style="text-align:center">Accused profile - ${esc(p.name)}</h2><div class="small" style="text-align:center">${esc(APP.office || '')} &mdash; printed ${fmtDT(new Date().toISOString())} by ${esc(ME.full_name || ME.username)}</div>${$('#apprint').innerHTML}</div>`);
}
function apPhotoModal(pid) {
  modal('Add photograph', `<label>Photograph (JPG / PNG / WEBP)</label><input type="file" id="ph_f" accept="image/*"><div id="ph_p" style="margin:8px 0"></div>
    <label>Caption</label><input name="caption" maxlength="200" placeholder="e.g. Photo at the time of arrest"><label style="margin-top:6px">Source</label><input name="source" maxlength="150" placeholder="e.g. Field enquiry, Aadhaar, social media">`,
    { submit: 'Upload', onSubmit: async f => { const file = $('#ph_f').files[0]; if (!file) throw new Error('Choose a photograph'); const data = await apShrink(file);
      await post(`/api/ap/persons/${pid}/photos`, { data, caption: f.caption, source: f.source }); toast('Photograph added'); route(); } });
  $('#ph_f').onchange = async () => { const f = $('#ph_f').files[0]; if (f) try { $('#ph_p').innerHTML = `<img src="${await apShrink(f)}" style="max-width:100%;max-height:220px">`; } catch (e) { $('#ph_p').textContent = e.message; } };
}
function apShrink(file) {       // large camera photos are scaled down in the browser (max 1280 px, JPEG) before they are saved
  return new Promise((res, rej) => {
    if (!/^image\//.test(file.type)) return rej(new Error('The file is not an image'));
    const rd = new FileReader(); rd.onerror = () => rej(new Error('The image could not be read'));
    rd.onload = () => { const im = new Image(); im.onerror = () => rej(new Error('The image could not be read'));
      im.onload = () => { const k = Math.min(1, 1280 / Math.max(im.width, im.height)), c = document.createElement('canvas'); c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
        const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.drawImage(im, 0, 0, c.width, c.height); res(c.toDataURL('image/jpeg', 0.85)); };
      im.src = rd.result; };
    rd.readAsDataURL(file);
  });
}
async function apRelModal(pid, pname, after) {
  const m = await apMeta();
  modal('Add family member / friend / gang member of ' + pname, `<div class="grid"><div><label>Relation *</label><select name="relation">${opts(m.relations.map(r => [r.key, (r.family ? 'Family - ' : 'Network - ') + r.label]), 'FATHER')}</select></div>
    <div><label>Remarks</label><input name="remarks" maxlength="300" placeholder="e.g. step brother, maternal uncle"></div></div>
    <div class="row" style="margin-top:8px"><label><input type="radio" name="mode" value="new" checked> New person</label><label><input type="radio" name="mode" value="old"> Already in the system</label></div>
    <div id="m_old" style="display:none"><label>Search existing person (type name / mobile)</label><input id="m_q" list="m_ql" autocomplete="off"><datalist id="m_ql"></datalist><div class="muted small" id="m_h"></div></div>
    <div id="m_new" style="margin-top:8px">${apPersonFields({}, true)}</div>`, { submit: 'Add', onSubmit: async f => {
      const body = { relation: f.relation, remarks: f.remarks };
      if (f.mode === 'old') { const v = ($('#m_q').value.match(/#(\d+)\s*$/) || [])[1]; if (!v) throw new Error('Select a person from the list'); body.related_id = +v; } else body.new = { name: f.name, alias: f.alias, father_name: f.father_name, gender: f.gender, age: f.age, occupation: f.occupation, mobile: f.mobile, address: f.address };
      await post(`/api/ap/persons/${pid}/relations`, body); toast('Added'); if (after) after(); } });
  const sync = () => { const old = $('input[name=mode]:checked').value === 'old'; $('#m_old').style.display = old ? '' : 'none'; $('#m_new').style.display = old ? 'none' : ''; $$('#m_new [name=name]').forEach(i => i.required = !old); };
  $$('input[name=mode]').forEach(r => r.onchange = sync); sync();
  let t; $('#m_q').oninput = () => { clearTimeout(t); t = setTimeout(async () => { const v = $('#m_q').value.trim(); if (v.length < 2 || /#\d+$/.test(v)) return; const r = (await api('/api/ap/persons?q=' + encodeURIComponent(v))).items.filter(x => x.id !== pid); $('#m_ql').innerHTML = r.map(p => `<option value="${esc(p.name)} #${p.id}">${esc((p.alias ? p.alias + ' | ' : '') + (p.mobiles || '') + ' | ' + (AP_CATS[p.category] || ''))}</option>`).join(''); $('#m_h').textContent = r.length + ' match(es)'; }, 250); };
}

/* ---- family tree ---- */
async function pgApTree(id) {
  const assoc = (location.hash.match(/assoc=1/) || [])[0] ? 1 : 0;
  const t = await api(`/api/ap/persons/${id}/tree?assoc=${assoc}`), root = t.nodes.find(n => n.id === id);
  $('#main').innerHTML = `<div class="row noprint"><a href="#/ap/${id}"><button>&laquo; Back to profile</button></a><label class="row" style="gap:6px"><input type="checkbox" id="t_assoc" ${assoc ? 'checked' : ''}> Show friends / gang members / associates</label><button data-act="addrel">+ Add family member</button><button data-act="tprint" title="Prints on A4, portrait">Print tree (A4)</button></div>
  <div class="card"><h2 style="margin-top:0">Family tree - ${esc(root.name)}</h2><div class="muted small noprint">Click a person to open the profile. Use the + on a person to add his family members / friends. Solid lines = family, dashed = friend / gang / associate.</div><div class="ftwrap" id="ftree"></div></div>`;
  const W = 168, Hh = 86, GX = 28, GY = 90, PAD = 30;
  const rel = {}; t.edges.forEach(e => { if (e.a === id) rel[e.b] = e.label; });         // relation of every direct contact to the person
  const byLevel = {}; t.nodes.forEach(n => (byLevel[n.level] = byLevel[n.level] || []).push(n));
  const levels = Object.keys(byLevel).map(Number).sort((a, b) => a - b), pos = {}, order = {};
  const parents = {}; t.edges.filter(e => e.up).forEach(e => { const [par, ch] = e.up < 0 ? [e.b, e.a] : [e.a, e.b]; (parents[ch] = parents[ch] || []).push(par); });
  levels.forEach((lv, li) => {
    const ns = byLevel[lv], uf = {}; const find = x => uf[x] === undefined || uf[x] === x ? (uf[x] = x) : (uf[x] = find(uf[x]));
    ns.forEach(n => find(n.id)); t.edges.filter(e => !e.up).forEach(e => { if (uf[e.a] !== undefined && uf[e.b] !== undefined && ns.some(n => n.id === e.a) && ns.some(n => n.id === e.b)) uf[find(e.a)] = find(e.b); });
    const cl = {}; ns.forEach(n => (cl[find(n.id)] = cl[find(n.id)] || []).push(n));
    const key = c => { const xs = c.flatMap(n => (parents[n.id] || []).map(p => pos[p] ? pos[p].x : null).filter(v => v != null)); return xs.length ? xs.reduce((a, b) => a + b) / xs.length : (c.some(n => n.id === id) ? 1e6 : 1e6 + 1); };
    const cls = Object.values(cl).map(c => { c.sort((a, b) => (a.id === id ? -1 : b.id === id ? 1 : (a.gender === 'M' ? 0 : 1) - (b.gender === 'M' ? 0 : 1) || a.name.localeCompare(b.name))); return c; }).sort((a, b) => key(a) - key(b));
    const flat = cls.flat(); flat.forEach((n, i) => { pos[n.id] = { x: i * (W + GX), y: li * (Hh + GY) }; });
  });
  const maxW = Math.max(...levels.map(l => byLevel[l].length)) * (W + GX) - GX;
  levels.forEach(l => { const ns = byLevel[l], w = ns.length * (W + GX) - GX, off = (maxW - w) / 2; ns.forEach(n => { pos[n.id].x += off + PAD; pos[n.id].y += PAD; }); });
  const svgW = maxW + PAD * 2, svgH = levels.length * (Hh + GY) - GY + PAD * 2 + 20;
  const gen = l => ({ '-2': 'Grandparents', '-1': 'Parents', '0': 'Same generation', '1': 'Children', '2': 'Grandchildren' }[l] || (l < 0 ? 'Elders' : 'Younger'));
  let edgesSvg = '', k = 0;
  t.edges.forEach(e => {
    const A = pos[e.a], B = pos[e.b]; if (!A || !B) return;
    const cls = e.family ? (e.up ? 'ft-pc' : e.relation === 'SPOUSE' ? 'ft-sp' : 'ft-sib') : 'ft-net';
    if (e.up) { const [P, C] = e.up < 0 ? [B, A] : [A, B], x1 = P.x + W / 2, y1 = P.y + Hh, x2 = C.x + W / 2, y2 = C.y, my = (y1 + y2) / 2;
      edgesSvg += `<path class="${cls}" d="M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}"/>`; }
    else if (Math.abs(A.y - B.y) < 1) { const [L, R] = A.x < B.x ? [A, B] : [B, A], adj = R.x - L.x <= W + GX + 1;
      if (adj) edgesSvg += `<path class="${cls}" d="M${L.x + W},${L.y + Hh / 2} L${R.x},${R.y + Hh / 2}"/><text class="ft-lbl" x="${(L.x + W + R.x) / 2}" y="${L.y + Hh / 2 - 4}" text-anchor="middle">${esc(e.label)}</text>`;
      else { const top = e.family || true ? L.y - 14 - 9 * (++k % 4) : 0, x1 = L.x + W / 2, x2 = R.x + W / 2; edgesSvg += `<path class="${cls}" d="M${x1},${L.y} C${x1},${top} ${x2},${top} ${x2},${R.y}"/><text class="ft-lbl" x="${(x1 + x2) / 2}" y="${top + 6}" text-anchor="middle">${esc(e.label)}</text>`; } }
  });
  const nodesSvg = t.nodes.map(n => { const P = pos[n.id], cat = n.category.toLowerCase(), nm = n.name.length > 20 ? n.name.slice(0, 19) + '…' : n.name, mob = (n.mobiles || [])[0] || '';
    return `<g class="ft-node ${cat}${n.id === id ? ' root' : ''}" transform="translate(${P.x},${P.y})"><a href="#/ap/${n.id}"><rect width="${W}" height="${Hh}" rx="9"/>
    ${n.photo_id ? `<image href="/api/ap/photos/${n.photo_id}" x="8" y="${Hh / 2 - 24}" width="48" height="48" preserveAspectRatio="xMidYMid slice" clip-path="inset(0 round 24px)"/>` : `<circle cx="32" cy="${Hh / 2}" r="24" class="ft-av"/><text x="32" y="${Hh / 2 + 7}" text-anchor="middle" class="ft-ini">${esc(n.name.trim().charAt(0).toUpperCase())}</text>`}
    <text x="64" y="26" class="ft-nm">${esc(nm)}</text><text x="64" y="44" class="ft-rl">${esc(n.id === id ? 'Self' + (n.category === 'ACCUSED' ? ' (accused)' : '') : rel[n.id] || (n.alias ? 'Alias: ' + n.alias : ''))}</text>
    <text x="64" y="62" class="ft-mb">${esc(mob)}</text></a><g class="ft-add noprint" data-add="${n.id}" data-n="${esc(n.name)}" transform="translate(${W - 11},${Hh - 11})"><circle r="9"/><text y="4" text-anchor="middle">+</text></g></g>`; }).join('');
  const bands = levels.map(l => `<text class="ft-gen" x="4" y="${pos[byLevel[l][0].id].y - 8}">${gen(l)}</text>`).join('');
  $('#ftree').innerHTML = `<svg viewBox="0 0 ${svgW} ${svgH}" width="${svgW}" height="${svgH}" class="ftree" role="img" aria-label="Family tree">${bands}${edgesSvg}${nodesSvg}</svg>`;
  $$('.ft-add', $('#ftree')).forEach(g => g.onclick = ev => { ev.preventDefault(); ev.stopPropagation(); apRelModal(+g.dataset.add, g.dataset.n, route); });
  $('#t_assoc').onchange = ev => { location.hash = `#/aptree/${id}${ev.target.checked ? '?assoc=1' : ''}`; };
  ACT.addrel = () => apRelModal(id, root.name, route);
  ACT.tprint = () => printHtml(`<div class="apprint"><h2 style="text-align:center">Family tree - ${esc(root.name)}</h2><div class="small" style="text-align:center">${esc(APP.office || '')}</div>${$('#ftree').innerHTML.replace(/<g class="ft-add[\s\S]*?<\/g>/g, '')}</div>`);
}

/* ====================== dashboard ====================== */
function dayChart(data, from, to) {
  const days = []; for (let d = new Date(from); localDate(d) <= to && days.length < 120; d.setDate(d.getDate() + 1)) days.push(localDate(d));
  const map = Object.fromEntries(data.map(x => [x.d, x.n])), max = Math.max(1, ...days.map(d => map[d] || 0));
  const W = 700, H = 170, pad = 24, bw = (W - pad) / days.length;
  const bars = days.map((d, i) => { const n = map[d] || 0, h = Math.round((H - 40) * n / max), x = pad + i * bw;
    return `<a href="${hashLink('requests', { from: d, to: d })}"><title>${fmtD(d)}: ${n} request(s)</title><rect class="b" x="${x + 1}" y="${H - 20 - h}" width="${Math.max(2, bw - 3)}" height="${Math.max(h, n ? 2 : 0)}" rx="2"/>${n ? `<text x="${x + bw / 2}" y="${H - 23 - h}" text-anchor="middle">${n}</text>` : ''}${i % Math.ceil(days.length / 12) === 0 ? `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${d.slice(8)}/${d.slice(5, 7)}</text>` : ''}</a>`; }).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Requests per day">${bars}</svg>`;
}
function hbars(items, mk) {
  if (!items.length) return '<div class="muted">No data for this period.</div>';
  const max = Math.max(...items.map(i => i.n));
  return `<div class="bars">${items.map(i => `<a href="${mk ? mk(i) : '#'}"><span class="lbl" title="${esc(i.name)}">${esc(i.name)}</span><span class="bar"><i style="width:${Math.max(3, 100 * i.n / max)}%"></i></span><b class="right">${i.n}</b></a>`).join('')}</div>`;
}
async function pgDashboard(q) {
  const from = q.from || addDays(-29), to = q.to || localDate();
  const d = await api('/api/dashboard?' + qs({ from, to })), k = d.kpi, r = { from, to };
  const kp = (n, l, href, cls = '') => `<a class="kpi ${cls}" href="${href}"><b>${n}</b><span>${l}</span></a>`;
  $('#main').innerHTML = `<h2>Dashboard</h2><div class="card"><div class="row noprint">
    <div><label>From</label><input type="date" id="df" value="${from}"></div><div><label>To</label><input type="date" id="dt" value="${to}"></div>
    <button data-act="go">Apply</button><button data-act="r7">7 days</button><button data-act="r30">30 days</button><button data-act="r90">90 days</button><span class="muted small">Click any card, bar or row to drill down. Auto-refreshes every minute.</span></div></div>
  <div class="kpis">${kp(k.total, 'Requests raised', hashLink('requests', r))}${kp(k.pending_all, 'Awaiting approval (all time)', hashLink(isStaff() ? 'approvals' : 'requests', isStaff() ? {} : { status: 'PENDING' }), k.pending_all ? 'warn' : '')}
  ${kp(k.approved, 'Approved', hashLink('requests', { ...r, status: 'APPROVED' }), 'good')}${kp(k.rejected, 'Rejected', hashLink('requests', { ...r, status: 'REJECTED' }), k.rejected ? 'alert' : '')}
  ${kp(k.rows, 'Numbers / IDs requested', hashLink('requests', r))}
  ${kp(k.awaiting_reply, 'Awaiting TSP reply', hashLink('requests', { stage: 'Awaiting TSP reply' }))}${kp(k.reply_received, 'Reply received - to send to PS', hashLink('requests', { stage: 'Reply received' }))}${kp(k.reply_sent_ps, 'Reply sent to PS', hashLink('requests', { stage: 'Reply sent to PS' }))}${kp(k.force_closed || 0, 'Force closed', hashLink('requests', { stage: 'Force closed' }))}${kp(k.mail_problem, 'Mail pending / failed', hashLink('requests', { stage: k.mail_problem ? 'Mail failed - resend' : '' }), k.mail_problem ? 'alert' : '')}</div>
  <div class="card"><h3 style="margin-top:0">Requests per day</h3>${dayChart(d.by_day, from, to)}</div>
  <div class="split"><div class="card"><h3 style="margin-top:0">By police station</h3>${hbars(d.by_ps, i => hashLink('requests', { ...r, ps_id: i.id }))}</div>
  <div class="card"><h3 style="margin-top:0">Emails sent by TSP</h3>${hbars(d.by_tsp, i => isStaff() ? hashLink('emails', { ...r, tsp_id: i.id, status: 'SENT' }) : '#/dashboard')}</div>
  <div class="card"><h3 style="margin-top:0">Items by request type</h3>${hbars(d.by_type.map(x => ({ ...x, name: rtLabel(x.name) })))}</div></div>
  <div class="card"><h3 style="margin-top:0">Latest requests</h3><div class="tw"><table><tr><th>Request</th><th>Crime/Complaint</th><th>Police station</th><th>Raised</th><th>Stage</th></tr>
  ${d.recent.map(x => `<tr class="click" data-act="open" data-id="${x.id}"><td>${esc(x.req_no)}</td><td>${esc(x.crime_no)}</td><td>${esc(x.ps_name)}</td><td>${fmtDT(x.created_at)}</td><td>${badgeFor(x.stage)}</td></tr>`).join('') || '<tr><td colspan=5 class="muted">No requests yet.</td></tr>'}</table></div></div>`;
  const go = (f, t) => location.hash = hashLink('dashboard', { from: f, to: t });
  ACT.go = () => go($('#df').value, $('#dt').value); ACT.r7 = () => go(addDays(-6), localDate()); ACT.r30 = () => go(addDays(-29), localDate()); ACT.r90 = () => go(addDays(-89), localDate());
  ACT.open = b => location.hash = '#/request/' + b.dataset.id;
  timer = setInterval(() => { if (!$('#modal-root').innerHTML && location.hash.startsWith('#/dashboard')) route(true); }, 60000);
}

/* ====================== request form ====================== */
let FP = 'MOBILE_CDR', FR = [], FPER = { from_date: '', to_date: '' }, FLEG = null;
const KIND_LABEL = { mobile: 'Mobile', imei: 'IMEI', imsi: 'IMSI', ip: 'IP address', cellid: 'Cell ID' };
const KIND_PH = { mobile: '10-digit mobile', imei: '15-digit IMEI', imsi: '15-digit IMSI', ip: 'IPv4 / IPv6', cellid: 'e.g. 404-10-1234-5678' };
const presets = () => FLEG ? APP.presets.concat([FLEG]) : APP.presets;
const curPreset = () => presets().find(p => p.code === FP) || APP.presets[0];
const fMode = () => { const m = curPreset().types.map(t => APP.rtypes[t].dates); return m.includes('datetime') ? 'datetime' : m.includes('date') ? 'date' : 'none'; };
const fKind = () => APP.rtypes[curPreset().types[0]].target;
const emptyRow = () => ({ value: '', from_date: '', from_time: '', to_date: '', to_time: '', circle: '', tsp: '', remarks: '' });
let TSPN = [];
const isTspText = x => !!tspFind(TSPN, x);
const tspName = id => (TSPN.find(t => t.id == id) || {}).name || '';
function normRows() { const m = fMode(); FR.forEach(r => { if (m !== 'datetime') r.from_date = r.to_date = r.from_time = r.to_time = ''; }); if (m !== 'date') FPER = { from_date: '', to_date: '' }; }

/* ---- paste from Excel / clipboard ---- */
/* A pasted sheet WITH a header row (e.g. "IMEI/Mobile | From Date | To Date | State | Operator | Complaint/FIR No ..." or
   "Mobile No | Operator | Operator Code | Circle | Circle Code"): only the number, State/Circle and Operator/TSP columns are taken,
   whatever their position; dates, codes, FIR no. and the rest are ignored. Returns null when the first line is not such a header. */
function clipHeader(text) {
  const lines = String(text || '').replace(/\r/g, '').split('\n').filter(l => l.trim()); if (lines.length < 1) return null;
  const h = lines[0].split('\t').map(x => x.trim().toLowerCase()); if (h.length < 2) return null;
  const find = re => h.findIndex(x => re.test(x) && !/\bcode\b/.test(x));
  const mi = find(/imei|mobile|msisdn|number|cell\s*id|\bip\b/), ci = find(/state|circle|licen[cs]e/), ti = find(/operator|tsp|provider|company/);
  if (mi < 0 || (ci < 0 && ti < 0)) return null;
  const need = Math.max(mi, ci, ti) + 1; if (lines.slice(1).some(l => l.split('\t').length < need)) return null;   // a short row: the plain Number | Circle | TSP reading below handles the sheet
  const cell = (c, k) => k >= 0 && c[k] != null ? String(c[k]).trim() : '';
  return { rows: lines.slice(1).map(l => l.split('\t')).map(c => ({ value: cell(c, mi), circle: cell(c, ci), tsp: cell(c, ti) })).filter(r => r.value) };
}
function parseDateAny(s) {
  s = String(s || '').trim(); let m, y, mo, d;
  if ((m = s.match(/^(\d{4})[-\/.](\d{1,2})[-\/.](\d{1,2})/))) { y = +m[1]; mo = +m[2]; d = +m[3]; }
  else if ((m = s.match(/^(\d{1,2})[-\/.](\d{1,2})[-\/.](\d{2,4})/))) { d = +m[1]; mo = +m[2]; y = +m[3]; if (y < 100) y += 2000; }
  else return null;
  const dt = new Date(y, mo - 1, d); if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return null;
  return `${y}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}
function parseTimeAny(s) {
  const m = String(s || '').trim().match(/(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?$/i); if (!m) return null;
  let h = +m[1]; const mi = +m[2], sec = +(m[3] || 0), ap = (m[4] || '').toUpperCase();
  if (ap === 'PM' && h < 12) h += 12; if (ap === 'AM' && h === 12) h = 0;
  return h > 23 || mi > 59 || sec > 59 ? null : `${String(h).padStart(2, '0')}:${String(mi).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}
/* 24-hour time boxes (class t24): accept 1430 / 14:30 / 14:30:05 (or 2:30 PM) and always show hh:mm:ss */
function norm24(v) {
  v = String(v || '').trim(); if (!v) return '';
  const d = v.match(/^(\d{1,2})(\d{2})(\d{2})?$/); if (d && !/[:]/.test(v) && v.length >= 3) v = d[1] + ':' + d[2] + ':' + (d[3] || '00');
  return parseTimeAny(v);
}
document.addEventListener('change', e => { const t = e.target; if (t && t.classList && t.classList.contains('t24')) { const n = norm24(t.value); if (n === null) { t.value = ''; toast('Time must be 24-hour hh:mm:ss (e.g. 14:30:00)', true); } else t.value = n; } }, true);
/* One line per row. datetime types: value | from date | from time | to date | to time [| circle | remarks]
   (or value | from date-time | to date-time). Other types: value [| circle | remarks]. Dates are read as dd-mm-yyyy / dd/mm/yyyy / yyyy-mm-dd. */
function parseClip(text, mode, today) {
  const rows = [], errs = [];
  const hd = clipHeader(text);
  if (hd) { hd.rows.forEach(x => { const r = emptyRow(); r.value = x.value; r.circle = x.circle; r.tsp = x.tsp; rows.push(r); }); return { rows, errs }; }   // header sheet: number + circle + TSP only (set the period with 'Apply to all rows')
  String(text || '').replace(/\r/g, '').split('\n').forEach((line, i) => {
    if (!line.trim()) return;
    let c = line.includes('\t') ? line.split('\t') : line.split(/\s*[;,]\s*|\s{2,}/); c = c.map(x => x.trim());
    const r = emptyRow(), n = i + 1;
    if (mode !== 'datetime') { if (i === 0 && !/\d/.test(c[0])) return; r.value = c[0];
      const rest = c.slice(1), ti = rest.findIndex((x, k) => k < 3 && isTspText(x));        // a TSP / operator name may stand in any column after the number
      if (ti >= 0) { r.tsp = rest[ti]; const o = rest.filter((_, k) => k !== ti); r.circle = o[0] || ''; r.remarks = o[1] || ''; }
      else { r.circle = rest[0] || ''; r.tsp = rest[1] || ''; r.remarks = rest[2] || ''; }   // Number | Circle | TSP | Remarks (same order as the table)
      if (r.value) rows.push(r); return; }
    if (i === 0 && (c.length >= 2 ? !parseDateAny(c[1]) : !/\d/.test(c[0]))) return;   // header row copied along
    r.value = c[0];
    if (c.length === 1) { rows.push(r); return; }                    // only the IP / Cell ID: set the period with 'Apply to all rows'
    let fd, ft, td, tt;
    if (c.length >= 5) { [fd, ft, td, tt] = [c[1], c[2], c[3], c[4]]; r.circle = c[5] || ''; r.tsp = c[6] || ''; r.remarks = c[7] || ''; }
    else if (c.length >= 3) { fd = ft = c[1]; td = tt = c[2]; }
    else { errs.push(`Row ${n}: expected IP, from date, from time, to date, to time`); return; }
    r.from_date = parseDateAny(fd); r.to_date = parseDateAny(td); r.from_time = parseTimeAny(ft); r.to_time = parseTimeAny(tt);
    const bad = [!r.from_date && 'from date', !r.from_time && 'from time', !r.to_date && 'to date', !r.to_time && 'to time'].filter(Boolean);
    if (!r.value) bad.unshift('IP / number');
    if (bad.length) { errs.push(`Row ${n}: invalid ${bad.join(', ')}`); return; }
    if (r.from_date > today || r.to_date > today) { errs.push(`Row ${n}: date is in the future`); return; }
    if ((r.from_date + r.from_time) > (r.to_date + r.to_time)) { errs.push(`Row ${n}: 'from' is after 'to'`); return; }
    rows.push(r);
  });
  return { rows, errs };
}

function frTable() {
  const m = fMode(), k = fKind(), today = localDate();
  const body = FR.map((r, i) => `<tr data-i="${i}"><td>${i + 1}</td><td><input data-f="value" value="${esc(r.value)}" placeholder="${KIND_PH[k] || ''}"></td>
    ${m === 'datetime' ? `<td><input type="date" data-f="from_date" max="${today}" value="${r.from_date}"></td><td><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" data-f="from_time" value="${r.from_time}"></td><td><input type="date" data-f="to_date" max="${today}" value="${r.to_date}"></td><td><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" data-f="to_time" value="${r.to_time}"></td>` : ''}
    <td><input data-f="circle" value="${esc(r.circle)}" placeholder="optional"></td><td><input data-f="tsp" list="tsplist" value="${esc(r.tsp)}" placeholder="optional"></td><td><input data-f="remarks" value="${esc(r.remarks)}"></td>
    <td><button type="button" class="danger" data-act="delrow" data-i="${i}" title="Remove row">&times;</button></td></tr>`).join('');
  return `<datalist id="tsplist"><option value="ALL">${TSPN.map(t => `<option value="${esc(t.name)}">`).join('')}</datalist><div class="tw"><table class="formrows" ${m === 'datetime' ? 'style="min-width:1040px"' : ''}><thead><tr><th>#</th><th style="width:210px">${esc(KIND_LABEL[k])}</th>${m === 'datetime' ? '<th>From date</th><th>From time</th><th>To date</th><th>To time</th>' : ''}<th>Circle</th><th>TSP (optional)</th><th>Remarks</th><th></th></tr></thead><tbody>${body}</tbody></table></div>`;
}
function perBox() {
  const m = fMode(), today = localDate();
  if (m === 'date') return `<div class="row perbar"><b>Duration</b><span class="muted small">(one period for every number below)</span>
    <div><label>From date *</label><input type="date" data-per="from_date" max="${today}" value="${FPER.from_date}"></div><div><label>To date *</label><input type="date" data-per="to_date" max="${today}" value="${FPER.to_date}"></div></div>`;
  if (m === 'datetime') return `<div class="row perbar"><b title="Optional shortcut: fills the same period into every row">Same period for all rows</b>
    <div><label>From date</label><input type="date" data-all="from_date" max="${today}"></div><div><label>From time</label><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" data-all="from_time"></div><div><label>To date</label><input type="date" data-all="to_date" max="${today}"></div><div><label>To time</label><input type="text" class="t24" inputmode="numeric" maxlength="8" placeholder="hh:mm:ss" pattern="[0-2][0-9]:[0-5][0-9]:[0-5][0-9]" data-all="to_time"></div>
    <button type="button" data-act="applyall">Apply to all rows</button></div>`;
  return '<div class="muted small" style="margin-bottom:8px">No duration is required for this request type.</div>';
}
async function pgForm(id, copyId) {
  await loadPs(); TSPN = await api('/api/tsp-names');
  if (id && !isStaff()) { $('#main').innerHTML = '<div class="card">Only Cyber Cell / Admin can edit a request. Please contact the Cyber Cell.</div>'; return; }
  let req = { crime_no: '', case_type: 'FIR', sections: '', io_name: '', ps_id: ME.ps_id || (PSS.length === 1 ? PSS[0].id : ''), ps_letter_no: '', ps_letter_date: localDate(), remarks: '' };
  FCOPY = ''; FP = 'MOBILE_CDR'; FR = [emptyRow()]; FPER = { from_date: '', to_date: '' }; FLEG = null;
  if (id) {
    const r = await api('/api/requests/' + id);
    if (r.status !== 'PENDING') { $('#main').innerHTML = '<div class="card">Only pending requests can be edited.</div>'; return; }
    req = r; const key = r.types_list.join(','), hit = APP.presets.find(p => p.types.join(',') === key);
    if (hit) FP = hit.code; else { FLEG = { code: 'LEGACY', label: r.types_list.map(rtLabel).join(' + ') + ' (existing request)', types: r.types_list.slice() }; FP = 'LEGACY'; }
    FR = r.input_rows.map(x => ({ value: x.value, from_date: x.from_date, from_time: x.from_time, to_date: x.to_date, to_time: x.to_time, circle: x.circle, tsp: x.tsp_all ? 'ALL' : tspName(x.tsp_id), remarks: x.remarks }));
    if (fMode() === 'date' && FR.length) FPER = { from_date: FR[0].from_date, to_date: FR[0].to_date };
    normRows();
  } else if (copyId) {       // submit an earlier request again as a NEW request: same case / type / numbers, fresh period
    const r = await api('/api/requests/' + copyId), key = r.types_list.join(','), hit = APP.presets.find(p => p.types.join(',') === key);
    req = { crime_no: r.crime_no, case_type: r.case_type, sections: r.sections || '', io_name: r.io_name || '', ps_id: r.ps_id || ME.ps_id || '', ps_letter_no: '', ps_letter_date: localDate(), remarks: r.remarks || '' };
    if (hit) FP = hit.code; else toast('The earlier request type is no longer available as a preset - please choose the request type again', true);
    FR = r.input_rows.map(x => ({ value: x.value, from_date: '', from_time: '', to_date: '', to_time: '', circle: x.circle, tsp: x.tsp_all ? 'ALL' : tspName(x.tsp_id), remarks: x.remarks }));
    if (!FR.length) FR = [emptyRow()];
    FCOPY = r.req_no; normRows();
  }
  const today = localDate();
  const psField = ME.role === 'ps' ? `<input value="${esc(ME.ps_name)}" disabled>` : `<select id="f_ps">${opts(PSS.filter(p => p.active || p.id == req.ps_id).map(p => [p.id, p.name]), req.ps_id, '-- select --')}</select>`;
  $('#main').innerHTML = `<h2>${id ? 'Edit request ' + esc(req.req_no) : 'New request'}</h2>${FCOPY ? `<div class="card" style="border-color:var(--accent,#2563eb)"><b>Submitting ${esc(FCOPY)} again as a new request.</b> <span class="muted small">Case details, request type and numbers are copied. Enter the new date / time period below (a new PS letter number is generated automatically; the letter date is set to today). The earlier request is not changed.</span></div>` : ''}
  <div class="card"><div class="grid fgrid">
    <div><label>Type</label><select id="f_ct">${opts([['FIR', 'FIR'], ['Complaint', 'Complaint'], ['MARG', 'MARG'], ['Other', 'Other']], req.case_type)}</select></div>
    <div><label>FIR No. / Crime No. *</label><input id="f_crime" value="${esc(req.crime_no)}"></div>
    <div id="f_secw"><label>Sections of law (FIR)</label><input id="f_sec" maxlength="200" placeholder="e.g. 303(2), 318(4) BNS" value="${esc(req.sections || '')}"></div>
    <div><label>Police station *</label>${psField}</div>
    <div><label>PS letter number (automatic)</label><input id="f_ln" value="${esc(req.ps_letter_no || '')}" placeholder="Generated when submitted" disabled></div>
    <div><label>PS letter date * (not a future date)</label><input type="date" id="f_ld" max="${today}" value="${req.ps_letter_date}"></div>
    <div><label>Investigating Officer (optional)</label><input id="f_io" maxlength="120" placeholder="Name (and rank)" value="${esc(req.io_name || '')}"></div>
    ${isStaff() ? `<div><label>Show this request's data to Division / Police station user?</label><select id="f_show"><option value="1" ${req.hide_ps ? '' : 'selected'}>Yes - visible to the police station / division</option><option value="0" ${req.hide_ps ? 'selected' : ''}>No - only Cyber Cell / Admin</option></select></div>` : ''}
    <div><label>Remarks</label><input id="f_rem" value="${esc(req.remarks)}"></div></div></div>
  <div class="card"><b style="font-size:15px">Request type</b> <span class="muted small">&mdash; select once; it applies to every number below.</span>
    <div class="chips">${presets().map(p => `<label class="chk"><input type="radio" name="fpreset" value="${p.code}" ${p.code === FP ? 'checked' : ''}> <b>${esc(p.label)}</b></label>`).join('')}</div></div>
  <div class="card"><div class="row" style="align-items:center;margin-bottom:4px"><b style="font-size:15px" class="grow">Numbers / IDs</b>
    <button type="button" data-act="add">+ Add row</button><button type="button" data-act="clip" id="clipbtn">Paste from Excel...</button></div><div class="muted small" id="fhelp" style="margin-bottom:10px"></div>
    <div id="perwrap">${perBox()}</div><div id="frwrap">${frTable()}</div></div>
  <div class="row"><button class="primary" data-act="save">${id ? 'Save changes' : 'Submit request'}</button><a href="${id ? '#/request/' + id : '#/requests'}"><button type="button">Cancel</button></a></div>`;
  const help = () => { $('#fhelp').textContent = { date: 'The duration is entered once above. Tip: paste a column of numbers straight from Excel into the first cell.', datetime: 'Each row has its own date and time. Use "Paste from Excel" to insert the ID with from date, from time, to date, to time for every row at once - or paste only the IDs and then set the period above with "Apply to all rows".', none: 'No dates are required. Tip: paste a column of numbers straight from Excel into the first cell.' }[fMode()]; $('#clipbtn').textContent = fMode() === 'datetime' ? 'Paste from Excel (with dates)...' : 'Paste numbers from Excel...'; };
  const secShow = () => { $('#f_secw').style.visibility = $('#f_ct').value === 'FIR' ? 'visible' : 'hidden'; }; $('#f_ct').onchange = secShow; secShow();
  const redraw = () => { $('#perwrap').innerHTML = perBox(); $('#frwrap').innerHTML = frTable(); help(); }; help();
  const putRows = (rows, at) => { if (FR.length === 1 && !FR[0].value && at === undefined) FR = []; else if (at !== undefined && !FR[at].value && !FR[at].from_date) FR.splice(at, 1); FR.splice(at === undefined ? FR.length : at, 0, ...rows); if (!FR.length) FR.push(emptyRow()); };
  ONINPUT = e => { const t = e.target;
    if (t.name === 'fpreset') { FP = t.value; normRows(); redraw(); return; }
    if (t.dataset.per) { FPER[t.dataset.per] = t.value; return; }
    const tr = t.closest('tr[data-i]'); if (!tr || !t.dataset.f) return; FR[+tr.dataset.i][t.dataset.f] = t.value; };
  $('#frwrap').addEventListener('paste', e => {          // paste several lines from Excel into a cell -> becomes several rows
    const t = e.target; if (!t.matches || !t.matches('input[data-f=value]')) return;
    const txt = (e.clipboardData || window.clipboardData).getData('text'); if (!/[\n\t]/.test(txt.trim())) return;
    e.preventDefault(); const at = +t.closest('tr').dataset.i, r = parseClip(txt, fMode(), today);
    if (r.errs.length) return toast(r.errs.slice(0, 4).join('; ') + (r.errs.length > 4 ? ` (+${r.errs.length - 4} more)` : ''), true);
    if (!r.rows.length) return; putRows(r.rows, at); normRows(); redraw(); toast(`${r.rows.length} row(s) inserted from clipboard`); });
  ACT.add = () => { const l = FR[FR.length - 1] || emptyRow(); FR.push({ ...emptyRow(), from_date: l.from_date, to_date: l.to_date, from_time: l.from_time, to_time: l.to_time, circle: l.circle, tsp: l.tsp }); normRows(); redraw(); };
  ACT.delrow = b => { FR.splice(+b.dataset.i, 1); if (!FR.length) FR.push(emptyRow()); redraw(); };
  ACT.applyall = () => { const v = {}; $$('[data-all]').forEach(i => { if (i.value) v[i.dataset.all] = i.value; }); if (!Object.keys(v).length) return toast('Enter the period first', true); FR.forEach(r => Object.assign(r, v)); redraw(); toast('Period applied to all rows'); };
  ACT.clip = () => {
    const m = fMode(), cols = m === 'datetime' ? 'ID | From date | From time | To date | To time (optional: Circle | TSP | Remarks)' : 'Number / ID (optional: Circle | TSP | Remarks)';
    modal('Paste from Excel / clipboard', `<div class="muted small">Copy the cells in Excel (columns: <b>${esc(cols)}</b>), then press Ctrl+V in the box below. Dates may be dd-mm-yyyy, dd/mm/yyyy or yyyy-mm-dd; time as HH:MM or HH:MM:SS. The pasted rows are added to the table; a TSP column (name / alias) selects the respective TSP for each number.</div>
      <div class="row" style="margin:8px 0"><button type="button" data-act="readclip">Read clipboard</button></div><textarea name="txt" id="cliptxt" style="min-height:200px;font-family:ui-monospace,Consolas,monospace;font-size:12px" placeholder="paste here (Ctrl+V)"></textarea>`, {
      submit: 'Insert rows', onSubmit: f => { const r = parseClip(f.txt, m, today);
        if (r.errs.length) throw new Error(r.errs.slice(0, 5).join('; ') + (r.errs.length > 5 ? ` (+${r.errs.length - 5} more)` : ''));
        if (!r.rows.length) throw new Error('Nothing to insert'); putRows(r.rows); normRows(); redraw(); toast(`${r.rows.length} row(s) inserted`); } });
    ACT.readclip = async () => { try { $('#cliptxt').value = await navigator.clipboard.readText(); } catch (e) { toast('The browser did not allow reading the clipboard - press Ctrl+V in the box instead', true); } };
  };
  ACT.save = async b => {
    const m = fMode(), rows = FR.filter(r => r.value.trim());
    if ($('#f_ld').value > today) return toast('PS letter date cannot be a future date', true);
    if (m === 'date') { if (!FPER.from_date || !FPER.to_date) return toast('Select the duration (from and to date)', true);
      if (FPER.from_date > today || FPER.to_date > today) return toast('From / to dates cannot be in the future', true); if (FPER.from_date > FPER.to_date) return toast("'From' date is after 'To' date", true); }
    if (rows.some(r => (r.from_date && r.from_date > today) || (r.to_date && r.to_date > today))) return toast('From / to dates cannot be in the future', true);
    if (m === 'datetime') { const i = rows.findIndex(r => !r.from_date || !r.from_time || !r.to_date || !r.to_time); if (i >= 0) return toast(`Row ${i + 1}: from / to date and time are required`, true); }
    rows.forEach(r => { r.tsp_id = (r.tsp || '').trim(); });
    const body = { crime_no: $('#f_crime').value, case_type: $('#f_ct').value, sections: $('#f_ct').value === 'FIR' ? $('#f_sec').value : '', io_name: $('#f_io').value, ps_id: ME.role === 'ps' ? ME.ps_id : +($('#f_ps').value || 0), ps_letter_no: '', ps_letter_date: $('#f_ld').value, remarks: $('#f_rem').value, types: curPreset().types, rows, ...(isStaff() ? { show_ps: $('#f_show').value === '1' } : {}),
      ...(m === 'date' ? { from_date: FPER.from_date, to_date: FPER.to_date } : {}) };
    b.disabled = true;
    try { const r = id ? await put('/api/requests/' + id, body) : await post('/api/requests', body); toast(id ? 'Request updated' : 'Request submitted: ' + r.req_no); location.hash = '#/request/' + (id || r.id) + (id ? '' : '?letter=1'); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  };
}

/* ====================== request list / detail ====================== */

const STAGES = ['Pending approval', 'Approved - mail pending', 'Mail failed - resend', 'Awaiting TSP reply', 'Partly replied', 'Reply received', 'Partly sent to PS', 'Reply sent to PS', 'Force closed', 'Rejected'];
async function pgRequests(q) {
  await loadPs(); const off = +q.offset || 0;
  const res = await api('/api/requests?' + qs({ ...q, limit: 100, offset: off }));
  const f = (k, d = '') => esc(q[k] || d);
  $('#main').innerHTML = `<h2>Requests</h2><div class="card noprint"><form class="row" id="rf">
    <div class="grow"><label>Search (crime/complaint no., letter no., request no., mobile / IMEI / IP)</label><input name="q" value="${f('q')}" style="width:100%"></div>
    <div><label>Status</label><select name="status">${opts([['PENDING', 'Pending'], ['APPROVED', 'Approved'], ['REJECTED', 'Rejected']], q.status, 'All')}</select></div>
    <div><label>Stage</label><select name="stage">${opts(STAGES.map(s => [s, s]), q.stage, 'All')}</select></div>
    ${ME.role !== 'ps' ? `<div><label>Police station</label><select name="ps_id">${opts(PSS.map(p => [p.id, p.name]), q.ps_id, 'All')}</select></div>` : ''}
    <div><label>From</label><input type="date" name="from" value="${f('from')}"></div><div><label>To</label><input type="date" name="to" value="${f('to')}"></div>
    <button class="primary">Filter</button><a href="#/requests"><button type="button">Reset</button></a></form></div>
  <div class="muted small" style="margin-bottom:6px">${res.total} request(s)${q.stage ? ' (stage filter applies to this page)' : ''}</div>
  <div class="tw"><table><tr><th>Request</th><th>Crime / Complaint</th><th>Police station</th><th>PS letter</th><th>Items</th><th>Raised</th><th>Stage</th></tr>
  ${res.items.map(r => `<tr class="click" data-act="open" data-id="${r.id}"><td class="nowrap">${esc(r.req_no)}</td><td>${esc(r.crime_no)}<div class="muted small">${esc(r.case_type)}${r.hide_ps && isStaff() ? ' <span class="badge b-fail" title="Not visible to police station / division users">Hidden from PS</span>' : ''}</div></td><td>${esc(r.ps_name)}</td>
  <td>${esc(r.ps_letter_no)}<div class="muted small">${fmtD(r.ps_letter_date)}</div></td><td>${r.n_rows} <span class="muted small">${esc((r.types || '').split(',').map(rtLabel).join(', '))}</span></td>
  <td>${fmtDT(r.created_at)}<div class="muted small">${esc(r.created_name || '')}</div></td><td>${badgeFor(r.stage)}</td></tr>`).join('') || '<tr><td colspan=7 class="muted">No requests found.</td></tr>'}</table></div>
  <div class="row" style="margin-top:10px">${off > 0 ? `<a href="${hashLink('requests', { ...q, offset: Math.max(0, off - 100) })}"><button>&laquo; Previous</button></a>` : ''}${off + 100 < res.total ? `<a href="${hashLink('requests', { ...q, offset: off + 100 })}"><button>Next &raquo;</button></a>` : ''}</div>`;
  $('#rf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('requests', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  ACT.open = b => location.hash = '#/request/' + b.dataset.id;
}

function rowsTable(rows, withTsp) {
  const up = uniPeriod(rows), per = up === null;   // columns only when the period differs between rows
  return `<div class="tw"><table><tr><th>#</th><th>Type</th><th>Number / ID</th>${per ? '<th>From</th><th>To</th>' : ''}<th>Circle</th>${withTsp ? '<th>TSP</th>' : ''}<th>Remarks</th></tr>
  ${rows.map((x, i) => { const dt = (APP.rtypes[x.rtype] || {}).dates;
    return `<tr><td>${i + 1}</td><td>${esc(rtLabel(x.rtype))}</td><td>${esc(x.value)}</td>${per ? `<td>${dt === 'none' ? '<span class="muted">n/a</span>' : fmtD(x.from_date) + (x.from_time ? ' ' + esc(x.from_time) : '')}</td><td>${dt === 'none' ? '<span class="muted">n/a</span>' : fmtD(x.to_date) + (x.to_time ? ' ' + esc(x.to_time) : '')}</td>` : ''}<td>${esc(x.circle)}</td>${withTsp ? `<td>${x.tsp_all ? '<b>ALL</b>' : esc(x.tsp_name || '')}</td>` : ''}<td>${esc(x.remarks)}</td></tr>`; }).join('')}</table></div>`;
}
async function pgRequest(id, q = {}) {
  const r = await api('/api/requests/' + id), staff = isStaff();
  const replied = Object.fromEntries(r.replies.map(x => [x.email_id, x]));
  const kindTxt = k => k === 'DUR' ? 'With duration' : 'SDR / CAF (no duration)';
  const arch = e => e.status !== 'SENT' ? '' : e.archived ? '<span class="badge b-ok">Archived</span>' : (APP.imap ? `<span class="badge b-fail" title="${esc(e.archive_error)}">Not archived</span>` : '<span class="muted small">archive off</span>');
  $('#main').innerHTML = `<div class="row noprint"><a href="#/requests">&laquo; Requests</a><span class="grow"></span>
    <button data-act="letter">Requisition letter / Print</button>${r.stage_base === 'Reply received' ? '<button data-act="cert" title="Certificate under Section 63(4)(c) of the Bharatiya Sakshya Adhiniyam for the records received from the TSP(s) by e-mail">Section 63(4)(c) certificate</button>' : ''}
    <a href="#/copy/${id}"><button title="Submit this request again as a new request with a new date / time period">Submit as new request</button></a>${staff && r.status === 'PENDING' ? `<a href="#/edit/${id}"><button>Edit request</button></a><a href="#/approvals"><button class="primary">Go to approvals</button></a>` : ''}
    ${staff && r.status === 'APPROVED' ? `<button data-act="send">Send / retry pending mails</button>` : ''}${staff && r.status === 'APPROVED' && !r.final_at ? `<button class="danger" data-act="fclose" title="Close this request by hand (no further reply to the police station)">Force close</button>` : ''}${staff && r.final_at && (r.final_note || '').startsWith('Force closed') ? `<button data-act="freopen">Re-open</button>` : ''}</div>
  <div class="card"><h2 style="margin-bottom:6px">${esc(r.req_no)} &mdash; ${esc(r.crime_no)} ${badgeFor(r.stage)}</h2><div class="kv">
    <div>Crime / Complaint</div><div>${esc(r.crime_no)} (${esc(r.case_type)})</div>${r.case_type === 'FIR' && r.sections ? '<div>Sections</div><div>' + esc(r.sections) + '</div>' : ''}<div>Request type</div><div>${r.types_list.map(t => `<span class="badge b-info">${esc(rtLabel(t))}</span>`).join(' ')}</div>
    ${r.final_at ? `<div>Request closed</div><div>${fmtDT(r.final_at)} &mdash; ${esc(r.final_note || '')}</div>` : ''}<div>Investigating Officer</div><div>${esc(r.io_name || '-')}</div>${isStaff() ? `<div>Visible to PS / Division</div><div>${r.hide_ps ? '<span class="badge b-fail">No - hidden</span> <span class="muted small">no auto reply goes to the police station / division - close it with Force close</span>' : 'Yes'}</div>` : ''}<div>Police station</div><div>${esc(r.ps_name)}</div>${uniPeriod(r.rows) ? '<div>Period / duration</div><div><b>' + uniPeriod(r.rows) + '</b></div>' : ''}
    <div>PS letter</div><div>${esc(r.ps_letter_no)} dated ${fmtD(r.ps_letter_date)}</div><div>Raised by</div><div>${esc(r.created_name || '')} on ${fmtDT(r.created_at)}${r.created_ip ? ' from IP ' + esc(r.created_ip) : ''}</div>
    ${r.decided_at ? `<div>${r.status === 'APPROVED' ? 'Approved' : 'Rejected'} by</div><div>${esc(r.decided_name || '')} on ${fmtDT(r.decided_at)}${r.decision_reason ? ' &mdash; ' + esc(r.decision_reason) : ''}</div>` : ''}
    <div>Remarks</div><div>${esc(r.remarks) || '<span class="muted">-</span>'}</div></div></div>
  <h3>Numbers / IDs (${r.input_rows.length})</h3>${rowsTable(r.rows, r.status !== 'PENDING')}
  ${r.emails.length ? `<div class="row"><h3 style="margin:0">E-mails to TSPs</h3>${staff && r.status === 'APPROVED' && APP.imap ? '<span class="right noprint"><button data-act="chkinbox" title="Look in the inbox for replies carrying the e-mail reference number">Check inbox for replies</button></span>' : ''}</div><div class="tw"><table><tr><th>TSP</th><th>Notice</th>${staff ? '<th>To / CC</th>' : ''}<th>Items</th><th>Status</th><th>Time</th><th>Reply from TSP</th><th>Reply to PS</th>${staff ? '<th></th>' : ''}</tr>
    ${r.emails.map(e => { const rp = replied[e.id];
      return `<tr><td>${esc(e.tsp_name)}${e.ref ? `<div class="small"><b>${esc(e.ref)}</b></div>` : ''}</td><td>${kindTxt(e.kind)}${e.amends ? '<div><span class="badge b-pending">Amended</span></div>' : ''}</td>${staff ? `<td class="small">${esc(e.to_addr)}<br><span class="muted">CC: ${esc(e.cc_addr || '-')}</span></td>` : ''}<td>${e.n_rows}</td>
      <td>${badgeFor(e.status)} ${staff ? arch(e) : ''}${e.error ? `<div class="small" style="color:var(--bad)">${esc(e.error)}</div>` : ''}<div class="muted small">attempts: ${e.attempts}</div></td><td>${fmtDT(e.sent_at || e.created_at)}<div class="muted small">${esc(e.sent_by_name || '')}</div></td>
      <td>${rp ? `<span class="badge b-ok">Received ${fmtD(rp.received_date)}${rp.received_time ? ' ' + esc(rp.received_time.slice(0, 5)) : ''}</span>${rp.source === 'AUTO' ? '<div class="small"><span class="badge b-info">Auto-marked from inbox</span></div>' : ''}<div class="small muted">${esc(rp.note)}</div>${rp.mail_from && staff ? `<div class="small muted">from ${esc(rp.mail_from)}</div>` : ''}` : (e.status === 'SENT' ? '<span class="muted">awaiting</span>' : '')}</td>
      <td>${e.status !== 'SENT' ? '' : e.ps_reply_date ? `<span class="badge b-ok">Sent to PS ${e.ps_reply_name ? fmtD(e.ps_reply_date) : fmtDT(e.ps_reply_at)}</span><div class="small muted">${esc(e.ps_reply_name || 'Forwarded automatically')}${e.ps_reply_note ? ' &mdash; ' + esc(e.ps_reply_note) : ''}</div>` : '<span class="muted">pending</span>'}</td>
      ${staff ? `<td class="nowrap"><button data-act="view" data-e="${e.id}">View</button> ${e.status !== 'SENT' ? `<button class="primary" data-act="resend" data-e="${e.id}">Resend</button>` : ''}
      <button data-act="amend" data-e="${e.id}">Edit &amp; send</button>
      ${e.status === 'SENT' ? `<button data-act="reply" data-e="${e.id}" data-n="${esc(e.tsp_name + (e.ref ? ' - ' + e.ref : ''))}">${rp ? 'Edit reply' : 'Mark reply'}</button>` : ''}
      ${e.status === 'SENT' && r.status === 'APPROVED' ? `<button class="${rp && !e.ps_reply_date ? 'primary' : ''}" data-act="psreply" data-e="${e.id}" ${rp ? '' : 'disabled title="Mark the TSP reply of this e-mail first"'}>${e.ps_reply_date ? 'Edit PS reply' : 'Reply sent to PS'}</button>${e.ps_reply_date ? ` <button data-act="psundo" data-e="${e.id}">Undo PS</button>` : ''}` : ''}
      ${e.status === 'SENT' && APP.imap && !e.archived ? `<button data-act="archive" data-e="${e.id}">Archive</button>` : ''}</td>` : ''}</tr>`; }).join('')}</table></div>` : ''}
  <h3>Timeline</h3><div class="card tl">${r.history.map(h => `<div><b>${fmtDT(h.ts)}</b> &middot; ${esc(h.action.replace(/_/g, ' ').toLowerCase())}${h.username ? ' by <b>' + esc(h.username) + '</b>' : ''}${h.ip ? ' <span class="muted small">(' + esc(h.ip) + ')</span>' : ''}<div class="muted small">${esc(h.detail)}</div></div>`).join('')}</div>`;
  ACT.letter = () => showRequisition(id).catch(e => toast(e.message, true));
  ACT.cert = () => showCertificate(id).catch(e => toast(e.message, true));
  ACT.fclose = async b => { const why = prompt('Reason for closing this request (it gets no further reply to the police station):'); if (!why) return; try { await post(`/api/requests/${id}/force-close`, { reason: why }); toast('Request closed'); route(); } catch (e) { toast(e.message, true); } };
  ACT.freopen = async b => { if (!confirm('Re-open this force-closed request?')) return; try { await post(`/api/requests/${id}/force-close`, { undo: true }); route(); } catch (e) { toast(e.message, true); } };
  ACT.send = async b => { b.disabled = true; try { const x = await post(`/api/requests/${id}/send-emails`); toast(x.emails.length ? x.emails.map(e => e.tsp + ': ' + e.status).join(', ') : 'Nothing pending - all notices already sent'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.resend = async b => { b.disabled = true; try { const x = await post(`/api/emails/${b.dataset.e}/resend`, {}); toast(x.tsp + ': ' + x.status + (x.error ? ' - ' + x.error : ''), x.status !== 'SENT'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.amend = b => amendModal(+b.dataset.e, route).catch(e => toast(e.message, true));
  ACT.archive = async b => { b.disabled = true; try { const x = await post(`/api/emails/${b.dataset.e}/archive`); toast(x.archived ? 'Copy saved to the IMAP archive' : 'Archive failed: ' + x.error, !x.archived); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.view = async b => { const e = await api('/api/emails/' + b.dataset.e); modal('Email: ' + e.subject, `<div class="small muted">To: ${esc(e.to_addr)} &middot; CC: ${esc(e.cc_addr || '-')}</div><div class="mailbody">${e.body_html || ''}</div>`, { wide: true }); };
  ACT.reply = b => modal('TSP reply - ' + b.dataset.n, `<div class="row"><div><label>Reply received on</label><input type="date" name="received_date" max="${localDate()}" value="${replied[b.dataset.e] ? replied[b.dataset.e].received_date : localDate()}"></div><div><label>Time (optional)</label><input type="time" name="received_time" value="${replied[b.dataset.e] ? esc((replied[b.dataset.e].received_time || '').slice(0, 5)) : ''}"></div></div><label style="margin-top:8px">Note</label><textarea name="note">${esc(replied[b.dataset.e] ? replied[b.dataset.e].note : '')}</textarea>`,
    { submit: 'Save', onSubmit: async f => { await post(`/api/requests/${id}/reply`, { email_id: +b.dataset.e, received_date: f.received_date, received_time: f.received_time, note: f.note }); toast('Reply recorded'); route(); } });
  ACT.chkinbox = async b => { b.disabled = true; try { const x = await post('/api/inbox/check', { request_id: id }); toast(x.matched ? x.matched + ' reply(ies) found in the inbox and marked' : 'No new reply found in the inbox (' + x.checked + ' mail(s) checked)'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.psreply = b => { const e = r.emails.find(x => x.id == b.dataset.e), rp = replied[e.id];
    modal('Reply sent to police station - ' + (e.ref || e.tsp_name), `<div class="muted small" style="margin-bottom:8px">Use this after you have processed the reply of <b>${esc(e.tsp_name)}</b> to this e-mail and e-mailed it to ${esc(r.ps_name)}.</div><label>Reply sent on</label><input type="date" name="date" max="${localDate()}" min="${esc(rp ? rp.received_date : '')}" value="${esc(e.ps_reply_date || localDate())}"><label style="margin-top:8px">Note (optional)</label><textarea name="note" maxlength="300" placeholder="e.g. sent by e-mail to SHO">${esc(e.ps_reply_note || '')}</textarea>`,
      { submit: 'Save', onSubmit: async f => { await post(`/api/emails/${e.id}/ps-reply`, { date: f.date, note: f.note }); toast('Marked: reply sent to the police station'); route(); } }); };
  ACT.psundo = async b => { if (!confirm('Remove the "Reply sent to PS" mark of this e-mail?')) return; try { await post(`/api/emails/${b.dataset.e}/ps-reply`, { undo: true }); route(); } catch (e) { toast(e.message, true); } };
  if (q.letter) { history.replaceState(null, '', '#/request/' + id); showRequisition(id).catch(e => toast(e.message, true)); }
}


/* ====================== approvals ====================== */
function groupRows(rows) {
  const m = new Map();
  rows.forEach(x => { const t = APP.rtypes[x.rtype], k = t.target + '|' + x.value;
    if (!m.has(k)) m.set(k, { kind: t.target, value: x.value, ids: [], types: [], periods: [], tsp: x.tsp_all ? 'ALL' : (x.tsp_id || ''), circle: x.circle || '', suggest: x.suggest || null });
    const g = m.get(k); g.ids.push(x.id); if (!g.types.includes(x.rtype)) g.types.push(x.rtype); if (!g.circle && x.circle) g.circle = x.circle;
    if (t.dates !== 'none') { const p = perTxt(x); if (!g.periods.includes(p)) g.periods.push(p); } });
  return [...m.values()];
}
function sugHtml(s) {
  if (!s) return '<span class="muted">-</span>';
  if (s.error) return `<span style="color:var(--bad)">${esc(s.error)}</span>`;
  if (!s.operator) return `<span class="muted">${esc(s.note || 'not found')}</span>`;
  const src = { 'previous-request': `<span class="badge b-ok">Previous request</span> ${esc(s.ref || '')}`, api: '<span class="badge b-info">API</span>', 'numbering-series': '<span class="badge b-pending">Numbering series</span>' }[s.source] || '';
  return `${src}<div>${esc(s.operator)}${s.circle ? ' / ' + esc(s.circle) : ''}</div>${s.note ? `<div class="small" style="color:var(--warn)">${esc(s.note)}</div>` : ''}`;
}
const normMob = x => { const d = String(x || '').replace(/\D/g, ''); return d.length >= 10 && d.length <= 12 && /^[6-9]/.test(d.slice(-10)) ? d.slice(-10) : ''; };
const TSP_SYN = { jio: ['reliance jio', 'jio infocomm'], airtel: ['bharti airtel', 'bharti'], vi: ['vodafone', 'idea', 'vodafone idea'], bsnl: ['bharat sanchar'], mtnl: ['mahanagar'] };   // same list as the server
function tspFind(list, text) {                      // TSP name / alias (exact, then a single word match); 'ALL' = every active TSP
  const n = String(text || '').trim().toLowerCase(); if (!n) return null; if (n === 'all') return { id: 'ALL', name: 'ALL' };
  const cand = new Map();
  for (const t of list) { const names = [t.name].concat(String(t.alias || '').split(/[;,]/), TSP_SYN[String(t.name).trim().toLowerCase()] || []).map(a => a.trim().toLowerCase()).filter(Boolean);
    if (names.includes(n)) return t;
    if (names.some(a => a.length >= 3 && new RegExp('\\b' + a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\b').test(n))) cand.set(t.id, t); }
  return cand.size === 1 ? [...cand.values()][0] : null;
}
function applyClip(cardEl, text, startIdx) { return applyClipTrs($$('tr.apr-row', cardEl), text, startIdx); }
function applyClipTrs(trs, text, startIdx) {         // approval page: Excel cells -> Circle + TSP of the rows (one request, or every request on the page)
  const act = TSPS.filter(t => t.active), r = { lines: 0, tsp: 0, circle: 0, badTsp: 0, notfound: 0 };
  let pos = startIdx || 0;
  const hd = clipHeader(text);
  const put = (hit, circle, tspTxt) => hit.forEach(tr => {
      if (circle) { $('[data-circle]', tr).value = circle; r.circle++; }
      if (tspTxt) { const t = tspFind(act, tspTxt);
        if (t) { $('select[data-tsp]', tr).value = t.id; tr.classList.remove('missing'); $('.sug', tr).innerHTML = '<span class="badge b-info">Clipboard</span> ' + esc(t.name === 'ALL' ? tspTxt : t.name); r.tsp++; }
        else { $('.sug', tr).innerHTML = `<span style="color:var(--bad)">'${esc(tspTxt)}' does not match any active TSP - select manually</span>`; r.badTsp++; } } });
  if (hd) { hd.rows.forEach(x => { const v = normMob(x.value) || x.value.replace(/\s+/g, ''); const hit = trs.filter(t => t.dataset.value === v); r.lines++; if (!hit.length) r.notfound++; else put(hit, x.circle, x.tsp); }); return r; }
  String(text || '').replace(/\r/g, '').split('\n').forEach(line => {
    if (!line.trim()) return;
    const c = (line.includes('\t') ? line.split('\t') : line.split(/\s*[;,]\s*|\s{2,}/)).map(x => x.trim()), mi = c.findIndex(x => normMob(x));
    if (mi < 0 && /^(mobile|number|msisdn|tsp|operator|circle|s\.?\s?no|sr)\b/i.test(c[0]) && !tspFind(act, c[0])) return;   // header row
    let hit, rest;
    if (mi >= 0) { hit = trs.filter(t => t.dataset.value === normMob(c[mi])); rest = c.filter((_, k) => k !== mi); } else { hit = trs[pos] ? [trs[pos]] : []; pos++; rest = c; }
    r.lines++; if (!hit.length) { r.notfound++; return; }
    const ti = rest.findIndex(x => tspFind(act, x));
    let circle = '', tspTxt = '';
    if (ti >= 0) { tspTxt = rest[ti]; circle = rest.filter((_, k) => k !== ti)[0] || ''; } else { circle = rest[0] || ''; tspTxt = rest[1] || ''; }
    hit.forEach(tr => {
      if (circle) { $('[data-circle]', tr).value = circle; r.circle++; }
      if (tspTxt) { const t = tspFind(act, tspTxt);
        if (t) { $('select[data-tsp]', tr).value = t.id; tr.classList.remove('missing'); $('.sug', tr).innerHTML = '<span class="badge b-info">Clipboard</span> ' + esc(t.name === 'ALL' ? tspTxt : t.name); r.tsp++; }
        else { $('.sug', tr).innerHTML = `<span style="color:var(--bad)">'${esc(tspTxt)}' does not match any active TSP - select manually</span>`; r.badTsp++; } } }); });
  return r;
}
const clipToast = r => toast(`Circle filled for ${r.circle}, TSP for ${r.tsp} row(s)${r.badTsp ? `; ${r.badTsp} TSP name(s) not matched` : ''}${r.notfound ? `; ${r.notfound} line(s) had no matching row` : ''}`, r.badTsp + r.notfound > 0 || !r.lines);
let RFP = { from: '', to: '' };
async function pgReplyFiles() {
  const d = await api('/api/reply-files');
  const st = x => x.action === 'ERROR' ? `<span class="badge b-fail">Failed (${x.attempts})</span><div class="small">${esc(x.detail)}</div>` : x.action === 'FORWARDED' ? `<span class="badge b-ok">Forwarded to PS</span><div class="small muted">${esc(x.detail)}</div>` : `<span class="badge b-info">${x.files.length} file(s) saved</span>`;
  const an = x => x.action !== 'SAVED' ? '' : `${x.analysis_status === 'RUNNING' ? '<span class="badge b-pending">Analysing...</span>' : x.analysis_status === 'DONE' ? '<span class="badge b-ok">Analysed</span>' : x.analysis_status === 'ERROR' ? '<span class="badge b-fail">Analysis failed</span>' : x.analysis_status === 'PASSWORD' ? '<span class="badge b-pending">Password needed</span>' : ''}<div class="small muted">${esc(x.analysis_msg || '')}</div>`;
  const ml = x => x.action === 'ERROR' ? '' : x.mail_status === 'SENT' ? `<span class="badge b-ok">Mailed ${fmtDT(x.mail_at)}</span><div>To: ${esc(x.mail_to)}</div><div>Copy: ${esc(x.mail_cc || '-')}</div><div class="muted">${x.archived ? 'Copy kept in server archive' : 'Archive: ' + esc(x.archive_error || 'no')}</div><div class="muted">${esc(x.mail_msg)}</div>` : x.mail_status === 'WAIT_PASSWORD' ? `<span class="badge b-pending">Waiting for password</span><div class="muted">${esc(x.mail_msg)}</div>` : x.mail_status === 'SKIPPED' ? `<span class="badge b-info">Not sent</span><div class="muted">${esc(x.mail_msg)}</div>` : x.mail_status === 'WAIT_PARTS' ? `<span class="badge b-pending">Waiting for more parts</span><div class="muted">${esc(x.mail_msg)}</div>` : x.mail_status === 'MERGED' ? `<span class="badge b-info">Combined</span><div class="muted">${esc(x.mail_msg)}</div>` : x.mail_status === 'ERROR' ? `<span class="badge b-fail">Mail failed (${x.mail_attempts})</span><div>${esc(x.mail_msg)}</div>` : '<span class="badge b-pending">Waiting / in progress</span>';
  const todo = d.items.filter(x => x.action === 'ERROR' || (x.action === 'SAVED' && !['SENT', 'SKIPPED', 'MERGED'].includes(x.mail_status))).length;
  $('#main').innerHTML = `<h2>TSP Reply Files</h2><div class="row" style="margin-bottom:8px"><label class="small" style="margin:0">From</label><input type="date" id="rf_from" value="${RFP.from}" title="Optional"><label class="small" style="margin:0">To</label><input type="date" id="rf_to" value="${RFP.to}" title="Optional"><button data-act="rfpend" title="Looks in the inbox for the TSP replies of this period (From / To, both optional) that are not processed / forwarded to the police station yet, and lists them so that you can process them">Show Pending Replies</button><button class="${d.enabled ? 'ok' : 'danger'}" data-act="rfmodule" title="Email Reply to PS module: when On, replies are forwarded / saved and mailed automatically">Module: ${d.enabled ? 'ON' : 'OFF'} (click to switch ${d.enabled ? 'Off' : 'On'})</button><button data-act="rfselall" title="Tick every reply in the list below">Select All</button><button data-act="rfdeselall" title="Remove all ticks">Deselect All</button><button class="primary" data-act="rfredosel" title="Download again, process and mail to the police station only the replies ticked in the list below">Process selected (<span id="rfn">0</span>)</button><button class="danger" data-act="rfprocall" title="Download again, process and mail to the police station EVERY reply listed below">Process All</button><button class="primary" data-act="rfcheck" title="Reads the inbox now and forwards / saves the TSP replies. With a From / To date: the replies of that period that were not forwarded to the police station / division yet are forwarded now (also the ones that arrived earlier)">Check Inbox Now</button><button class="ok" data-act="rfsendall" ${todo ? '' : 'disabled'} title="Mails every reply that has not reached the police station yet (copy to the division): saved replies are analysed and mailed, failed forwards are tried again">Send ALL replies (${todo})</button><span class="muted small" id="rfmsg">${todo ? todo + ' reply(ies) not yet mailed to the police station' : 'Nothing is waiting'}</span></div><div class="muted small" style="margin-bottom:8px">${d.auto_minutes ? `Automatic inbox check: every <b>${d.auto_minutes} minute(s)</b>${d.enabled ? ' - a TSP reply is forwarded / saved and mailed as soon as it is found' : ''}.` : '<b>Automatic inbox check is OFF</b> (IMAP not configured, or Settings: check every 0 minutes).'} Last check: ${d.last_scan ? fmtDT(d.last_scan) + ' - ' + esc(d.last_status) : 'none yet'}.</div><div class="muted small" style="margin-bottom:10px">Module <b>Email Reply to PS</b> is <b>${d.enabled ? 'ON' : 'OFF'}</b> (switch it with the Module button above). Replies without attachment are forwarded to the police station; replies with attachments are saved under <code>${esc(d.base)}</code> as <i>request number \\ e-mail reference</i>. <b>Analyse</b> runs the CDR analyzer (email\\cdr_analyzer) on that folder when you need it.</div>
  <div id="rfpend"></div><div class="card tw"><table><tr><th><input type="checkbox" class="rfall" title="Select all"></th><th>Request</th><th>E-mail ref</th><th>TSP</th><th>Reply from</th><th>Result</th><th>Folder / files</th><th>Analysis</th><th>Mail to PS / division</th><th></th></tr>
  ${d.items.map(x => `<tr><td><input type="checkbox" class="rfsel" data-e="${x.email_id}"></td><td><a href="#/request/${x.request_id}">${esc(x.req_no)}</a><div class="small muted">${esc(x.crime_no)} &middot; ${esc(x.ps_name)}</div></td><td>${esc(x.ref)}${x.part > 1 ? '<div class="small muted">reply mail ' + x.part + '</div>' : ''}${x.part_no ? '<div class="small muted">Part ' + x.part_no + '/' + x.part_total + '</div>' : ''}</td><td>${esc(x.tsp_name)}</td><td class="small">${esc(x.mail_from)}<div class="muted">${fmtDT(x.created_at)}</div></td><td>${st(x)}</td>
    <td class="small">${x.action === 'SAVED' ? `<code>${esc(x.folder)}</code>${x.folder_exists ? '' : ' <span class="badge b-fail">folder missing</span>'}<div class="muted">${x.files.map(esc).join('<br>')}</div>` : ''}</td><td>${an(x)}</td><td class="small">${ml(x)}</td>
    <td class="nowrap">${x.action === 'SAVED' ? `${['SENT', 'MERGED'].includes(x.mail_status) ? '' : `<button class="ok" data-act="rfsend" data-id="${x.id}" title="Analyse (if not done) and mail the reports to the police station, copy to the division">Mail to PS</button> <button data-act="rfsend" data-orig="1" data-id="${x.id}" title="Mail the files exactly as received from the TSP">Mail originals</button> `}<button data-act="rfpass" data-id="${x.id}" title="Password of the protected zip / 7z / rar file(s) of this reply">Password</button> <button class="primary" data-act="rfanalyse" data-id="${x.id}" ${x.analyzer_present && x.folder_exists && x.analysis_status !== 'RUNNING' ? '' : 'disabled'}>Analyse</button> <button data-act="rfredo" data-e="${x.email_id}" title="Download this TSP reply from the inbox again, process it and mail it to the police station (copy to the division) once more">Redo</button> <button data-act="rfopen" data-id="${x.id}" ${x.folder_exists ? '' : 'disabled'}>Open folder</button> <button data-act="rfcopy" data-path="${esc(x.folder)}">Copy path</button>` : `<button data-act="rfredo" data-e="${x.email_id}" title="Download this TSP reply from the inbox again and process it once more">Redo</button>`}</td></tr>`).join('') || '<tr><td colspan="10" class="muted">No reply has been handled by the module yet.</td></tr>'}</table></div>`;
  ACT.rfanalyse = async b => { b.disabled = true; try { await post(`/api/reply-files/${b.dataset.id}/analyze`, {}); toast('Analysis started - it can take a few minutes; refresh this page to see the result'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.rfsend = async b => { if (!confirm(b.dataset.orig ? 'Mail the files exactly as received to the police station (copy to the division)?' : 'Analyse the files and mail the reports to the police station (copy to the division)?\n\nIt runs in the background - refresh this page later.')) return; b.disabled = true; try { await post(`/api/reply-files/${b.dataset.id}/send`, { originals: !!b.dataset.orig }); toast('Started - refresh this page in a few minutes'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  const rfRun = async (b, ids, all) => {
    if (!ids.length) return toast(all ? 'There is no reply in the list' : 'Tick the replies to process first', true);
    if (!confirm(`${all ? 'ALL ' : ''}${ids.length} TSP reply(ies): download from the inbox AGAIN, analyse / process the files and mail the result to the police station (copy to the division)?\n\nThe earlier folders are kept (renamed _old_...). It runs in the background - refresh this page in a few minutes.`)) return;
    b.disabled = true;
    try { await post('/api/reply-files/reprocess', { email_ids: ids }); toast(`Started for ${ids.length} reply(ies) - refresh this page in a few minutes`); } catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
  const rfSet = v => { document.querySelectorAll('.rfsel, .rfall').forEach(c => { c.checked = v; }); rfCount(); };
  ACT.rfselall = () => rfSet(true);
  ACT.rfdeselall = () => rfSet(false);
  ACT.rfprocall = b => rfRun(b, [...new Set([...document.querySelectorAll('.rfsel')].map(x => +x.dataset.e))], true);
  const pendIds = all => [...document.querySelectorAll(all ? '.rfpsel' : '.rfpsel:checked')].map(x => +x.dataset.e);
  const pendCount = () => { const el = document.getElementById('rfpn'); if (el) el.textContent = pendIds(false).length; };
  ACT.rfpend = async b => {
    RFP = { from: $('#rf_from').value, to: $('#rf_to').value };
    b.disabled = true; const l = b.textContent; b.textContent = 'Checking the inbox...';
    try {
      const x = await post('/api/reply-files/pending', { from: RFP.from, to: RFP.to });
      const per = `${RFP.from ? fmtD(RFP.from) : 'the beginning'} to ${RFP.to ? fmtD(RFP.to) : 'today'}`;
      $('#rfpend').innerHTML = `<div class="card"><h3 style="margin-top:0">Pending replies - ${per}</h3><div class="muted small" style="margin-bottom:8px">TSP replies found in the inbox for this period that are not processed / forwarded to the police station yet (${x.checked} open notice(s) looked up). Tick the replies and process them: the mail is downloaded again, analysed and mailed to the police station with a copy to the division.${x.error ? ' <span class="badge b-fail">' + esc(x.error) + '</span>' : ''}</div>
      ${x.items.length ? `<div class="row" style="margin-bottom:8px"><button data-act="rfpall">Select All</button><button data-act="rfpnone">Deselect All</button><button class="primary" data-act="rfpproc">Process selected (<span id="rfpn">0</span>)</button><button class="danger" data-act="rfpprocall">Process All (${x.items.length})</button></div>
      <div class="tw"><table><tr><th></th><th>Request</th><th>E-mail ref</th><th>TSP</th><th>Reply received</th><th>From / subject</th><th>State</th></tr>${x.items.map(i => `<tr><td><input type="checkbox" class="rfpsel" data-e="${i.email_id}"></td><td><a href="#/request/${i.request_id}">${esc(i.crime_no)}</a><div class="small muted">${esc(i.ps_name)}</div></td><td>${esc(i.ref)}</td><td>${esc(i.tsp_name)}</td><td>${fmtDT(i.received)}</td><td class="small">${esc(i.from)}<div class="muted">${esc(i.subject)}</div></td><td class="small">${esc(i.state)}</td></tr>`).join('')}</table></div>` : '<div class="badge b-ok">No pending reply in this period.</div>'}</div>`;
      toast(x.items.length ? `${x.items.length} pending reply(ies) found` : 'No pending reply in this period');
    } catch (e) { toast(e.message, true); }
    b.disabled = false; b.textContent = l;
  };
  const pendRun = async (b, ids, all) => {
    if (!ids.length) return toast('Tick the replies to process first', true);
    if (!confirm(`${all ? 'ALL ' : ''}${ids.length} pending TSP reply(ies): download from the inbox again, analyse / process and mail to the police station (copy to the division)?\n\nIt runs in the background - refresh this page in a few minutes.`)) return;
    b.disabled = true;
    try { await post('/api/reply-files/reprocess', { email_ids: ids, only_new: true, from: RFP.from, to: RFP.to }); toast(`Started for ${ids.length} reply(ies) - refresh this page in a few minutes`); } catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
  ACT.rfpall = () => { document.querySelectorAll('.rfpsel').forEach(c => { c.checked = true; }); pendCount(); };
  ACT.rfpnone = () => { document.querySelectorAll('.rfpsel').forEach(c => { c.checked = false; }); pendCount(); };
  ACT.rfpproc = b => pendRun(b, pendIds(false), false);
  ACT.rfpprocall = b => pendRun(b, pendIds(true), true);
  ACT.rfredosel = async b => {
    const ids = [...document.querySelectorAll('.rfsel:checked')].map(x => +x.dataset.e);
    return rfRun(b, ids, false);
  };
  const rfCount = () => { const n = document.querySelectorAll('.rfsel:checked').length, el = document.getElementById('rfn'); if (el) el.textContent = n; };
  $('#main').onchange = ev => {
    const t = ev.target;
    if (t.classList && t.classList.contains('rfall')) { t.closest('table').querySelectorAll('.rfsel').forEach(c => { c.checked = t.checked; }); rfCount(); }
    else if (t.classList && t.classList.contains('rfsel')) rfCount();
    else if (t.classList && t.classList.contains('rfpsel')) pendCount();
  };
  ACT.rfredo = async b => {
    if (!confirm('Download this TSP reply from the inbox AGAIN, analyse / process the files and mail the result to the police station (copy to the division)?\n\nThe earlier folder is kept (renamed _old_...). It runs in the background - refresh this page in a few minutes.')) return;
    b.disabled = true;
    try { await post('/api/reply-files/reprocess', { email_id: +b.dataset.e }); toast('Started - refresh this page in a few minutes'); } catch (e) { toast(e.message, true); b.disabled = false; }
  };
  ACT.rfmodule = async b => {
    const on = !b.textContent.includes('ON (');
    if (!confirm(on ? 'Switch the module Email Reply to PS ON? TSP replies that arrive from now on are forwarded to the police station (copy to the division) / saved and mailed automatically.' : 'Switch the module Email Reply to PS OFF? Replies are then only marked as received.')) return;
    try { await post('/api/reply-module', { on }); toast('Module ' + (on ? 'ON' : 'OFF')); route(); } catch (e) { toast(e.message, true); }
  };
  ACT.rfcheck = async b => {
    RFP = { from: $('#rf_from').value, to: $('#rf_to').value };
    if ((RFP.from || RFP.to) && !confirm(`Check the inbox for the TSP replies of ${RFP.from ? fmtD(RFP.from) : 'the beginning'} to ${RFP.to ? fmtD(RFP.to) : 'today'} and forward to the police station (copy to the division) every reply of that period that has not been forwarded yet - also the ones that arrived before the module was switched on?`)) return;
    b.disabled = true; const l = b.textContent; b.textContent = 'Checking...';
    try { const x = await post('/api/inbox/check', { from: RFP.from, to: RFP.to }); toast(`Inbox checked: ${x.checked} e-mail(s) looked up, ${x.matched} TSP reply(ies) found${x.forwarded ? ', ' + x.forwarded + ' forwarded' : ''}${x.saved ? ', ' + x.saved + ' saved with files (mailed in the background)' : ''}${x.failed ? ', ' + x.failed + ' failed' : ''}`, !!x.failed); route(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = l; }
  };
  ACT.rfsendall = async b => { if (!confirm('Mail all replies that have not reached the police station yet (copy to the division)?\n\nSaved replies are analysed and mailed in the background; failed forwards are tried again. Requests hidden from the police station are skipped.')) return; b.disabled = true; try { const x = await post('/api/reply-files/send-all', {}); toast(`${x.started} mail(s) started${x.waiting_password ? `, ${x.waiting_password} still need a password` : ''}${x.inbox ? `, forwards retried: ${x.inbox.forwarded || 0} sent, ${x.inbox.failed || 0} failed` : ''} - refresh in a few minutes`); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.rfpass = async b => { const pw = prompt('Password of the protected zip / 7z / rar file of this reply:'); if (!pw) return; if (b.closest('tr').innerText.includes('Mailed') && !confirm('The files were already mailed to the police station. Open them with this password and mail the reports again?')) return; try { await post(`/api/reply-files/${b.dataset.id}/password`, { password: pw }); toast('Password saved - the files are analysed and mailed in the background; refresh in a few minutes'); route(); } catch (e) { toast(e.message, true); } };
  ACT.rfopen = async b => { try { await post(`/api/reply-files/${b.dataset.id}/open`, {}); } catch (e) { toast(e.message, true); } };
  ACT.rfcopy = async b => { try { await navigator.clipboard.writeText(b.dataset.path); toast('Folder path copied'); } catch (e) { toast(b.dataset.path); } };
}

async function pgApprovals() {
  const [list] = await Promise.all([api('/api/approvals'), loadTsps()]);
  const tsps = TSPS.filter(t => t.active);
  const opt = sel => `<option value="">-- select TSP --</option><option value="ALL" ${sel === 'ALL' ? 'selected' : ''}>ALL active TSPs</option>${tsps.map(t => `<option value="${t.id}" ${String(sel) === String(t.id) ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}`;
  $('#main').innerHTML = `<h2>Approvals</h2>${list.length ? '<div class="muted small" style="margin-bottom:10px">Choose the TSP for every number (one choice covers all request types of that number), or press <b>Get all TSP</b>: the TSP and circle are taken from an earlier request of the same mobile if there is one, otherwise from the lookup API (numbering series as fallback). Please verify - ported (MNP) numbers can differ. Emails are grouped request-wise, TSP-wise and by duration / no-duration.</div>' : ''}
  ${list.length ? `<div class="card row noprint" style="align-items:center;position:sticky;top:0;z-index:5"><b>All ${list.length} request(s):</b><button data-act="allcopy" title="Mobile numbers of all requests below whose Circle is blank or TSP is not selected, comma separated, copied to the clipboard">Copy ALL mobile numbers</button>
    <button data-act="allfetch" title="Reads the clipboard (Mobile | Circle | TSP), fills the TSP / circle of every matching number in every request and saves it">Fetch ALL Request TSP</button><button class="danger" data-act="allreset" title="Clears the TSP and the Circle of every number in every request below (also the saved ones)">Reset ALL TSP</button><button class="ok" data-act="allsend" title="Approves every request that has a TSP for all its numbers and sends the e-mails, request by request">Send ALL EMAIL</button><span class="muted small" id="allmsg"></span></div>` : ''}
  ${list.map(r => `<div class="card" data-req="${r.id}"><div class="row"><div class="grow"><b style="font-size:15px">${esc(r.req_no)} &mdash; ${esc(r.crime_no)}</b> <span class="muted">(${esc(r.case_type)})</span> ${r.types_list.map(t => `<span class="badge b-info">${esc(rtLabel(t))}</span>`).join(' ')}
    <div class="muted small">${esc(r.ps_name)} &middot; Letter ${esc(r.ps_letter_no)} dated ${fmtD(r.ps_letter_date)} &middot; raised by ${esc(r.created_name || '')} on ${fmtDT(r.created_at)}</div>${uniPeriod(r.rows) ? `<div class="small">Period / duration: <b>${uniPeriod(r.rows)}</b></div>` : ''}${r.remarks ? `<div class="small">Remarks: ${esc(r.remarks)}</div>` : ''}</div>
    <div><label>Set TSP for all numbers</label><select data-all="${r.id}">${opt('')}</select></div><button class="primary" data-act="getall" data-id="${r.id}">Get all TSP</button><button data-act="copynums" data-id="${r.id}" title="Copy all mobile numbers of this request, comma separated">Copy mobile numbers</button><button data-act="cliptsp" data-id="${r.id}">Get TSP from clipboard</button><a href="#/edit/${r.id}"><button type="button">Edit request</button></a></div>
    <div class="tw"><table><tr><th>#</th><th>Number / ID</th><th>Requested</th>${uniPeriod(r.rows) === null ? '<th>Period</th>' : ''}<th style="width:130px">Circle</th><th style="width:200px">TSP *</th><th>Lookup result</th></tr>
    ${groupRows(r.rows).map((x, i) => `<tr class="apr-row" data-ids="${x.ids.join(',')}" data-kind="${x.kind}" data-value="${esc(x.value)}"><td>${i + 1}</td><td>${esc(x.value)}<div class="muted small">${esc(KIND_LABEL[x.kind])}</div></td><td>${x.types.map(t => esc(rtLabel(t))).join(', ')}</td>
      ${uniPeriod(r.rows) === null ? `<td class="small">${x.periods.map(esc).join('<br>') || '<span class="muted">n/a</span>'}</td>` : ''}<td><input data-circle value="${esc(x.circle)}"></td><td><select data-tsp>${opt(x.tsp)}</select></td><td class="small sug">${sugHtml(x.suggest)}</td></tr>`).join('')}</table></div>
    <div class="row" style="margin:12px 0 0"><div class="grow"><label>Approval note (optional)</label><input data-note style="width:100%"></div>
    <button class="ok" data-act="approve" data-id="${r.id}">Approve &amp; send emails</button><button data-act="approve_only" data-id="${r.id}">Approve (send later)</button><button class="danger" data-act="reject" data-id="${r.id}">Reject</button></div></div>`).join('') || '<div class="card">No requests are waiting for approval.</div>'}`;
  const card = id => $(`[data-req="${id}"]`);
  ONINPUT = e => { const tr = e.target.closest('tr.apr-row'); if (tr && e.target.matches('select[data-tsp]') && e.target.value) tr.classList.remove('missing');
    const a = e.target.dataset.all; if (a) $$('tr.apr-row', card(a)).forEach(t => { $('select[data-tsp]', t).value = e.target.value; if (e.target.value) t.classList.remove('missing'); }); };
  ACT.getall = async b => {
    const id = b.dataset.id, trs = $$('tr.apr-row[data-kind=mobile]', card(id));
    if (!trs.length) return toast('This request has no mobile numbers. TSP for IMEI / IP / Cell ID must be selected manually.', true);
    if (trs.some(t => $('select[data-tsp]', t).value) && !confirm('Some numbers already have a TSP selected. Overwrite them with the lookup result?')) return;
    const nums = [...new Set(trs.map(t => t.dataset.value))], label = b.textContent; b.disabled = true; b.textContent = 'Looking up...';
    try {
      let res = []; for (let i = 0; i < nums.length; i += 200) res = res.concat((await post('/api/tsp-lookup/bulk', { numbers: nums.slice(i, i + 200), use_history: true, exclude_request: +id })).results);
      const by = Object.fromEntries(res.map(x => [x.number, x])); let ok = 0, miss = 0, prev = 0;
      trs.forEach(tr => { const x = by[tr.dataset.value]; $('.sug', tr).innerHTML = sugHtml(x);
        if (x && x.tsp_id) { $('select[data-tsp]', tr).value = x.tsp_id; tr.classList.remove('missing'); if (x.circle) $('[data-circle]', tr).value = x.circle; ok++; if (x.source === 'previous-request') prev++; } else miss++; });
      toast(`TSP filled for ${ok} number(s) (${prev} from earlier requests)${miss ? `; ${miss} not found - select manually` : ''}`, miss > 0);
    } catch (e) { toast(e.message, true); }
    b.disabled = false; b.textContent = label;
  };
  const copyText = async txt => {
    try { await navigator.clipboard.writeText(txt); }
    catch (e) { const ta = document.createElement('textarea'); ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select();   // plain http on a LAN is not a secure context
      let ok = false; try { ok = document.execCommand('copy'); } catch (x) { } ta.remove(); if (!ok) return toast('Copy was blocked by the browser', true); }
    return true;
  };
  ACT.copynums = async b => {
    const nums = [...new Set($$('tr.apr-row[data-kind=mobile]', card(b.dataset.id)).map(t => t.dataset.value))];
    if (!nums.length) return toast('This request has no mobile numbers', true);
    if (await copyText(nums.join(','))) toast(`Copied ${nums.length} mobile number(s), comma separated`);
  };
  ACT.allcopy = async () => {                    // only the numbers that still need work: Circle blank or no TSP selected
    const all = $$('tr.apr-row[data-kind=mobile]', $('#main')), pend = all.filter(t => !$('[data-circle]', t).value.trim() || !$('select[data-tsp]', t).value);
    const nums = [...new Set(pend.map(t => t.dataset.value))];
    if (!all.length) return toast('None of the requests has a mobile number', true);
    if (!nums.length) return toast('Nothing to copy - every mobile number already has a Circle and a TSP', true);
    if (await copyText(nums.join(','))) toast(`Copied ${nums.length} mobile number(s) with Circle blank or TSP not selected (of ${new Set(all.map(t => t.dataset.value)).size}), comma separated`);
  };
  const saveAll = async () => { const rows = []; $$('[data-req]').forEach(c => rows.push(...collect(c.dataset.req).rows)); const x = await post('/api/approvals/save-tsp', { rows }); return x.saved; };
  const fetchAllText = async txt => { const r = applyClipTrs($$('tr.apr-row', $('#main')), txt, 0); if (!r.lines) throw new Error('Nothing to apply - the clipboard has no Mobile | Circle | TSP rows');
    const saved = await saveAll(); $$('tr.apr-row').forEach(t => { if (!$('select[data-tsp]', t).value) t.classList.add('missing'); }); const miss = $$('tr.apr-row.missing').length;
    toast(`Circle filled for ${r.circle}, TSP for ${r.tsp} row(s) and saved (${saved} row(s))${r.badTsp ? `; ${r.badTsp} TSP name(s) not matched` : ''}${r.notfound ? `; ${r.notfound} line(s) had no matching number` : ''}${miss ? `; ${miss} row(s) still without TSP` : ''}`, r.badTsp + r.notfound + miss > 0);
    $('#allmsg').textContent = miss ? miss + ' row(s) still need a TSP' : 'All numbers have a TSP'; };
  ACT.allfetch = async b => {
    b.disabled = true;
    try { let txt = ''; try { txt = await navigator.clipboard.readText(); } catch (e) { txt = null; }
      if (txt === null || !txt.trim()) {                       // the browser did not allow reading the clipboard (plain http): paste it into a box instead
        modal('Fetch ALL Request TSP', `<div class="muted small">Copy the cells (Mobile | Circle | TSP) from Excel and press Ctrl+V in the box. Every matching number in every request below is filled and saved.</div><textarea name="txt" style="min-height:220px;font-family:ui-monospace,Consolas,monospace;font-size:12px" placeholder="paste here (Ctrl+V)"></textarea>`,
          { submit: 'Fill & save', onSubmit: async f => { await fetchAllText(f.txt); } });
      } else await fetchAllText(txt);
    } catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
  ACT.allreset = async b => {
    const trs = $$('tr.apr-row', $('#main')), filled = trs.filter(t => $('select[data-tsp]', t).value || $('[data-circle]', t).value.trim()).length;
    if (!trs.length) return;
    if (!confirm(`Clear the TSP and the Circle of all ${trs.length} number(s) in ${$$('[data-req]').length} request(s)${filled ? ` (${filled} filled)` : ''}?`)) return;
    b.disabled = true;
    try { const rows = []; trs.forEach(t => t.dataset.ids.split(',').forEach(id => rows.push({ id: +id, clear: true })));
      await post('/api/approvals/save-tsp', { rows });
      trs.forEach(t => { $('select[data-tsp]', t).value = ''; $('[data-circle]', t).value = ''; t.classList.remove('missing'); $('.sug', t).innerHTML = ''; });
      $('#allmsg').textContent = ''; toast(`TSP and Circle cleared for ${trs.length} number(s)`); }
    catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
  ACT.allsend = async b => {
    const cards = $$('[data-req]'); let ready = [], skip = [];
    cards.forEach(c => { const x = collect(c.dataset.req); (x.miss ? skip : ready).push({ id: c.dataset.req, x, name: $('b', c).textContent }); });
    if (!ready.length) return toast('No request has a TSP for all its numbers - use Fetch ALL Request TSP or choose the TSPs first', true);
    const names = new Set(); ready.forEach(q_ => q_.x.rows.forEach(r => { if (r.tsp_id === 'ALL') tsps.forEach(t => names.add(t.name)); else names.add(tsps.find(t => t.id === r.tsp_id).name); }));
    if (!confirm(`Approve ${ready.length} request(s) and send the e-mails to ${names.size} TSP(s)?\n\n${[...names].join(', ')}${skip.length ? `\n\n${skip.length} request(s) will be skipped because a TSP is missing:\n${skip.map(s_ => s_.name).join('\n')}` : ''}`)) return;
    b.disabled = true; let okN = 0, sent = 0; const bad = [];
    for (const q_ of ready) {
      $('#allmsg').textContent = `Sending ${okN + 1} of ${ready.length}...`;
      try { const x = await post(`/api/requests/${q_.id}/approve`, { rows: q_.x.rows, note: q_.x.note, send_email: true }); okN++; x.emails.forEach(e => { if (e.status === 'SENT') sent++; else bad.push(q_.name + ' - ' + e.tsp + ': ' + e.error); }); }
      catch (e) { bad.push(q_.name + ': ' + e.message); }
    }
    toast(`${okN} request(s) approved, ${sent} e-mail(s) sent${bad.length ? `, ${bad.length} problem(s)` : ''}${skip.length ? `, ${skip.length} skipped (no TSP)` : ''}`, bad.length > 0 || skip.length > 0);
    if (bad.length) alert('Some e-mails / requests had a problem:\n\n' + bad.join('\n') + '\n\nUse "Resend" from the request page / Email History after fixing the issue.');
    route();
  };
  ACT.cliptsp = b => {
    const id = b.dataset.id, cardEl = card(id);
    modal('Get circle / TSP from clipboard (Excel)', `<div class="muted small">Copy cells from Excel and press Ctrl+V in the box. Columns may be <b>Mobile | Circle | TSP</b> in any order (header row allowed): rows that contain a mobile number are matched by number; rows <u>without</u> a number are filled <u>in order</u> from the first row of this request (so you can paste just the Circle | TSP columns). The TSP is matched with TSP names / aliases, or write ALL. You can also paste several lines straight into a Circle box of the table.</div>
      <div class="row" style="margin:8px 0"><button type="button" data-act="readclip2">Read clipboard</button></div><textarea name="txt" id="cliptxt" style="min-height:200px;font-family:ui-monospace,Consolas,monospace;font-size:12px" placeholder="paste here (Ctrl+V)"></textarea>`, {
      submit: 'Fill circle / TSP', onSubmit: f => { const r = applyClip(cardEl, f.txt, 0); if (!r.lines) throw new Error('Nothing to apply - paste the Excel cells first'); clipToast(r); } });
    ACT.readclip2 = async () => { try { $('#cliptxt').value = await navigator.clipboard.readText(); } catch (e) { toast('The browser did not allow reading the clipboard - press Ctrl+V in the box instead', true); } };
  };
  $('#main').onpaste = e => {            // several lines pasted into a Circle box -> fills Circle / TSP downwards from that row
    const t = e.target; if (!t.matches || !t.matches('input[data-circle]')) return;
    const txt = (e.clipboardData || window.clipboardData).getData('text'); if (!/[\n\t]/.test(txt.trim())) return;
    e.preventDefault(); const cardEl = t.closest('[data-req]'), r = applyClip(cardEl, txt, $$('tr.apr-row', cardEl).indexOf(t.closest('tr'))); clipToast(r); };
  const collect = id => { const rows = []; let miss = 0;
    $$('tr.apr-row', card(id)).forEach(tr => { const v = $('select[data-tsp]', tr).value; tr.classList.toggle('missing', !v); if (!v) miss++;
      tr.dataset.ids.split(',').forEach(i => rows.push({ id: +i, tsp_id: v === 'ALL' ? 'ALL' : (v ? +v : null), circle: $('[data-circle]', tr).value })); });
    return { rows, miss, note: $('[data-note]', card(id)).value }; };
  const approve = send => async b => {
    const id = b.dataset.id, c = collect(id); if (c.miss) return toast(`Select a TSP for ${c.miss} highlighted number(s)`, true);
    const names = new Set(); c.rows.forEach(r => { if (r.tsp_id === 'ALL') tsps.forEach(t => names.add(t.name)); else names.add(tsps.find(t => t.id === r.tsp_id).name); });
    if (!confirm(send ? `Approve and send notices to ${names.size} TSP(s)?\n\n${[...names].join(', ')}` : 'Approve without sending emails now?')) return;
    b.disabled = true;
    try { const x = await post(`/api/requests/${id}/approve`, { rows: c.rows, note: c.note, send_email: send });
      const bad = x.emails.filter(e => e.status !== 'SENT'); toast(send ? `Approved. E-mails: ${x.emails.length - bad.length} sent, ${bad.length} failed` : 'Approved', bad.length > 0);
      if (bad.length) alert('Some emails failed:\n\n' + bad.map(e => e.tsp + ': ' + e.error).join('\n') + '\n\nUse "Resend" from the request page / Email History after fixing the issue.');
      route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.approve = approve(true); ACT.approve_only = approve(false);
  ACT.reject = b => modal('Reject request', '<label>Reason (visible to the police station)</label><textarea name="reason"></textarea>', { submit: 'Reject', onSubmit: async f => { await post(`/api/requests/${b.dataset.id}/reject`, { reason: f.reason }); toast('Request rejected'); route(); } });
}

/* ====================== email history ====================== */
async function pgEmails(q) {
  await loadTsps();
  const rows = await api('/api/emails?' + qs(q));
  const arch = e => e.status !== 'SENT' ? '' : e.archived ? '<span class="badge b-ok">Archived</span>' : (APP.imap ? `<span class="badge b-fail" title="${esc(e.archive_error)}">Not archived</span>` : '');
  $('#main').innerHTML = `<h2>Email history</h2><div class="card noprint"><form class="row" id="ef"><div class="grow"><label>Search (crime no., reference no., subject, police station)</label><input name="q" value="${esc(q.q || '')}" style="width:100%"></div>
  <div><label>TSP</label><select name="tsp_id">${opts(TSPS.map(t => [t.id, t.name]), q.tsp_id, 'All')}</select></div><div><label>Status</label><select name="status">${opts([['SENT', 'Sent'], ['FAILED', 'Failed'], ['PENDING', 'Pending']], q.status, 'All')}</select></div>
  <div><label>From</label><input type="date" name="from" value="${esc(q.from || '')}"></div><div><label>To</label><input type="date" name="to" value="${esc(q.to || '')}"></div><button class="primary">Filter</button><a href="#/emails"><button type="button">Reset</button></a>${isStaff() && APP.imap ? '<span class="right"><button type="button" class="primary" data-act="chkall" title="Looks in the inbox right now for replies to every e-mail still awaiting a TSP reply and marks them">Check ALL TSP replies now</button></span>' : ''}</form></div>
  <div class="tw"><table><tr><th>Ref. no.</th><th>Time</th><th>Crime / Complaint</th><th>Police station</th><th>TSP / To</th><th>Notice</th><th>Items</th><th>Status</th><th>By</th><th></th></tr>
  ${rows.map(e => `<tr><td class="nowrap"><b>${esc(e.ref || '#' + e.id)}</b></td><td class="nowrap">${fmtDT(e.sent_at || e.created_at)}</td><td><a href="#/request/${e.request_id}">${esc(e.crime_no)}</a></td><td>${esc(e.ps_name)}</td><td>${esc(e.tsp_name)}<div class="small muted">${esc(e.to_addr || '')}</div></td>
  <td class="small">${e.kind === 'DUR' ? 'With duration' : 'SDR / CAF'}${e.amends ? '<div><span class="badge b-pending">Amended #' + e.amends + '</span></div>' : ''}</td><td>${e.n_rows}</td>
  <td>${badgeFor(e.status)} ${arch(e)}${e.error ? `<div class="small" style="color:var(--bad)">${esc(e.error)}</div>` : ''}<div class="small muted">attempts ${e.attempts}</div></td><td>${esc(e.sent_by_name || '')}<div class="small muted">${esc(e.ip || '')}</div></td>
  <td class="nowrap"><button data-act="view" data-e="${e.id}">View</button> ${e.status !== 'SENT' ? `<button class="primary" data-act="resend" data-e="${e.id}">Resend</button>` : `<button data-act="force" data-e="${e.id}">Send again</button>`}
  <button data-act="amend" data-e="${e.id}">Edit &amp; send</button>${e.status === 'SENT' && APP.imap && !e.archived ? ` <button data-act="archive" data-e="${e.id}">Archive</button>` : ''}</td></tr>`).join('') || '<tr><td colspan=10 class="muted">No emails.</td></tr>'}</table></div>`;
  ACT.chkall = async b => { b.disabled = true; b.textContent = 'Checking inbox...';
    try { const x = await post('/api/inbox/check', {}); toast(x.matched ? x.matched + ' reply(ies) found in the inbox and marked (' + x.checked + ' awaiting notice(s) checked)' : 'No new reply found - ' + x.checked + ' awaiting notice(s) checked'); route(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = 'Check ALL TSP replies now'; } };
  $('#ef').onsubmit = e => { e.preventDefault(); location.hash = hashLink('emails', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
  ACT.view = async b => { const e = await api('/api/emails/' + b.dataset.e); modal('Email: ' + e.subject, `<div class="small muted">To: ${esc(e.to_addr)} &middot; CC: ${esc(e.cc_addr || '-')}</div><div class="mailbody">${e.body_html || ''}</div>`, { wide: true }); };
  const rs = force => async b => { if (force && !confirm('Send another copy of this e-mail?')) return; b.disabled = true; try { const x = await post(`/api/emails/${b.dataset.e}/resend`, { force }); toast(x.tsp + ': ' + x.status + (x.error ? ' - ' + x.error : ''), x.status !== 'SENT'); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
  ACT.resend = rs(false); ACT.force = rs(true);
  ACT.amend = b => amendModal(+b.dataset.e, route).catch(e => toast(e.message, true));
  ACT.archive = async b => { b.disabled = true; try { const x = await post(`/api/emails/${b.dataset.e}/archive`); toast(x.archived ? 'Copy saved to the IMAP archive' : 'Archive failed: ' + x.error, !x.archived); route(); } catch (e) { toast(e.message, true); b.disabled = false; } };
}

/* ====================== notesheet (A4 portrait, template driven) ====================== */
async function pgNotesheet(q) {
  const day = q.date || localDate();
  const n = await api('/api/notesheet?date=' + day);
  const st = [['DRAFT', 'Draft'], ['PUT_UP', 'Put up to SP'], ['APPROVED', 'Approved by SP'], ['REJECTED', 'Not approved']];
  $('#main').innerHTML = `<h2>Notesheet</h2><div class="card"><div class="row"><div><label>Date</label><input type="date" id="nd" value="${day}"></div><button data-act="load">Load</button><button class="primary" data-act="print">Print notesheet (A4 portrait)</button>
    <div style="margin-left:auto"><label>SP approval status</label><select id="ns_st">${opts(st, n.status)}</select></div><div class="grow"><label>Remark</label><input id="ns_rm" value="${esc(n.remark)}" style="width:100%"></div><button data-act="savest">Save status</button></div>
    <div class="muted small">Lists the notices sent to TSPs on the selected date, request-wise and TSP-wise, with the numbers. The layout is editable in Admin &gt; Print Templates.</div>
    ${n.failed ? `<div class="small" style="color:var(--warn);margin-top:6px">${n.failed} e-mail(s) created on this date are failed / pending and are not included in the notesheet.</div>` : ''}</div>
    <div class="docview" id="nsdoc">${n.html}</div>`;
  ACT.load = () => location.hash = hashLink('notesheet', { date: $('#nd').value });
  ACT.print = () => printHtml(n.html);
  ACT.savest = async () => { await post('/api/notesheet/status', { date: day, status: $('#ns_st').value, remark: $('#ns_rm').value }); toast('Notesheet status saved'); };
}


/* ====================== status check, reports, lookup ====================== */
async function pgStatus(q) {
  $('#main').innerHTML = `<h2>Request status check</h2><div class="card"><form class="row" id="sf"><div class="grow"><label>Crime / complaint number, PS letter number, request number, or mobile / IMEI / IP</label><input name="q" value="${esc(q.q || '')}" style="width:100%" required minlength="3" autofocus></div><button class="primary">Check status</button></form></div><div id="sres"></div>`;
  $('#sf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('status', { q: new FormData(e.target).get('q') }); };
  if (!q.q) return;
  const items = await api('/api/status-check?' + qs({ q: q.q }));
  $('#sres').innerHTML = items.map(r => `<div class="card"><div class="row"><div class="grow"><a href="#/request/${r.id}"><b>${esc(r.req_no)}</b></a> &mdash; ${esc(r.crime_no)} (${esc(r.case_type)}) &middot; ${esc(r.ps_name)}<div class="muted small">Letter ${esc(r.ps_letter_no)} dated ${fmtD(r.ps_letter_date)} &middot; raised ${fmtDT(r.created_at)}${r.decided_at ? ' &middot; decided ' + fmtDT(r.decided_at) : ''}${r.status === 'REJECTED' ? ' &middot; reason: ' + esc(r.decision_reason) : ''}</div></div>${badgeFor(r.stage)}</div>
    <div class="small">${r.rows.slice(0, 12).map(x => `<span class="badge">${esc(rtLabel(x.rtype))}: ${esc(x.value)}${x.tsp_all ? ' &rarr; ALL' : x.tsp_name ? ' &rarr; ' + esc(x.tsp_name) : ''}</span>`).join(' ')}${r.rows.length > 12 ? ' ...' : ''}</div></div>`).join('') || '<div class="card muted">No matching request found.</div>';
}
async function pgReports(q) {
  const from = q.from || addDays(-29), to = q.to || localDate();
  const u = await api('/api/reports/user-summary?' + qs({ from, to })), p = qs({ from, to });
  const exp = (w, l) => `<a href="/api/export/${w}?${p}&format=xlsx" download><button>${l} (Excel)</button></a> <a href="/api/export/${w}?${p}&format=csv" download><button>CSV</button></a>`;
  $('#main').innerHTML = `<h2>Reports &amp; export</h2><div class="card"><div class="row"><div><label>From</label><input type="date" id="rf1" value="${from}"></div><div><label>To</label><input type="date" id="rf2" value="${to}"></div><button class="primary" data-act="go">Apply period</button></div></div>
  <div class="card"><h3 style="margin-top:0">Periodic export (${fmtD(from)} to ${fmtD(to)})</h3><div class="row" style="flex-direction:column;align-items:flex-start;gap:8px"><div>${exp('requests', 'Requests with all rows')}</div><div>${exp('emails', 'Email history')}</div><div>${exp('user-summary', 'User-wise summary')}</div>${ME.role === 'admin' ? `<div>${exp('activity', 'Activity log')}</div>` : ''}</div></div>
  <h3>User-wise summary</h3><div class="tw"><table><tr><th>User</th><th>Role</th><th>Police station</th><th>Requests raised</th><th>Approved</th><th>Rejected</th><th>Emails sent</th><th>TSP replies marked</th></tr>
  ${u.items.map(x => `<tr><td>${esc(x.full_name)}<div class="muted small">${esc(x.username)}</div></td><td>${esc(x.role)}</td><td>${esc(x.ps)}</td><td>${x.raised}</td><td>${x.approved}</td><td>${x.rejected}</td><td>${x.emails_sent}</td><td>${x.replies_marked}</td></tr>`).join('')}</table></div>`;
  ACT.go = () => location.hash = hashLink('reports', { from: $('#rf1').value, to: $('#rf2').value });
}
async function pgLookup() {
  $('#main').innerHTML = `<h2>TSP lookup</h2><div class="card"><div class="muted small" style="margin-bottom:8px">Paste mobile numbers (one per line or comma separated) or load a .txt / .csv file. Up to 200 numbers are looked up per call; larger lists are split automatically.</div>
  <textarea id="nums" placeholder="98765 43210&#10;9123456789&#10;+91 99887 76655" style="min-height:130px"></textarea>
  <div class="row" style="margin:8px 0 0"><label class="chk"><input type="checkbox" id="usehist" checked> Use earlier requests first (TSP / circle of a previous CDR)</label>
  <div><input type="file" id="lfile" accept=".txt,.csv,text/plain,text/csv"></div><span class="grow"></span><button class="primary" id="lgo">Lookup all</button><button id="lcsv" disabled>Download CSV</button></div>
  <div id="lsum" class="muted small" style="margin:8px 0"></div><div id="lres"></div>
  <p class="muted small">Order: earlier request &rarr; lookup API &rarr; numbering series. Ported (MNP) numbers may belong to a different operator than the series suggests.</p></div>`;
  let last = [];
  $('#lfile').onchange = e => { const f = e.target.files[0]; if (!f) return; const rd = new FileReader(); rd.onload = () => { $('#nums').value = ($('#nums').value.trim() ? $('#nums').value.trim() + '\n' : '') + String(rd.result).replace(/\r/g, ''); }; rd.readAsText(f); e.target.value = ''; };
  $('#lgo').onclick = async () => {
    const nums = [...new Set($('#nums').value.split(/[\n,;\t]+/).map(x => x.trim()).filter(Boolean))];
    if (!nums.length) return toast('Enter at least one number', true);
    const b = $('#lgo'); b.disabled = true; last = [];
    try {
      for (let i = 0; i < nums.length; i += 200) { $('#lsum').textContent = `Looking up ${Math.min(i + 200, nums.length)} of ${nums.length}...`;
        last = last.concat((await post('/api/tsp-lookup/bulk', { numbers: nums.slice(i, i + 200), use_history: $('#usehist').checked })).results); }
      const cnt = k => last.filter(r => r.source === k).length, bad = last.filter(r => r.error).length, none = last.filter(r => !r.error && !r.operator).length;
      $('#lsum').textContent = `${last.length} number(s): ${cnt('previous-request')} from earlier requests, ${cnt('api')} from API, ${cnt('numbering-series')} from numbering series, ${none} not found, ${bad} invalid.`;
      $('#lres').innerHTML = `<div class="tw" style="max-height:60vh"><table><tr><th>#</th><th>Number</th><th>Operator</th><th>Circle</th><th>Mapped TSP</th><th>Source</th><th>Note</th></tr>${last.map((r, i) => `<tr><td>${i + 1}</td><td>${esc(r.number)}</td><td>${esc(r.operator || '')}</td><td>${esc(r.circle || '')}</td><td>${r.tsp_name ? '<b>' + esc(r.tsp_name) + '</b>' : '<span class="muted">-</span>'}</td><td class="small">${esc(r.source || '')}${r.ref ? '<div class="muted">' + esc(r.ref) + '</div>' : ''}</td><td class="small">${esc(r.error || r.note || '')}</td></tr>`).join('')}</table></div>`;
      $('#lcsv').disabled = !last.length;
    } catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
  $('#lcsv').onclick = () => download(`tsp_lookup_${localDate()}.csv`, '﻿' + 'Number,Operator,Circle,TSP,Source,Reference,Note\n' + last.map(r => [r.number, r.operator, r.circle, r.tsp_name, r.source, r.ref, r.error || r.note].map(csvCell).join(',')).join('\n'));
}


async function pgActivity(q) {
  const off = +q.offset || 0, f = { from: q.from || addDays(-6), to: q.to || localDate(), user: q.user, action: q.action, q: q.q };
  const r = await api('/api/activity?' + qs({ ...f, limit: 200, offset: off }));
  $('#main').innerHTML = `<h2>Activity log</h2><div class="card noprint"><form class="row" id="af"><div><label>From</label><input type="date" name="from" value="${esc(f.from)}"></div><div><label>To</label><input type="date" name="to" value="${esc(f.to)}"></div>
  <div><label>User</label><input name="user" value="${esc(q.user || '')}"></div><div><label>Action</label><select name="action">${opts(r.actions.map(a => [a, a]), q.action, 'All')}</select></div><div class="grow"><label>Detail / IP contains</label><input name="q" value="${esc(q.q || '')}" style="width:100%"></div>
  <button class="primary">Filter</button><a href="/api/export/activity?${qs({ from: f.from, to: f.to, format: 'xlsx' })}" download><button type="button">Export Excel</button></a></form></div>
  <div class="muted small" style="margin-bottom:6px">${r.total} entries</div><div class="tw"><table><tr><th>Time</th><th>User</th><th>Client IP</th><th>Action</th><th>Detail</th></tr>
  ${r.items.map(a => `<tr><td class="nowrap">${esc(a.ts)}</td><td>${esc(a.username || '-')}</td><td>${esc(a.ip)}</td><td>${esc(a.action)}</td><td class="small">${a.entity === 'request' ? `<a href="#/request/${a.entity_id}">request ${a.entity_id}</a> ` : ''}${esc(a.detail)}</td></tr>`).join('')}</table></div>
  <div class="row" style="margin-top:10px">${off > 0 ? `<a href="${hashLink('activity', { ...q, offset: Math.max(0, off - 200) })}"><button>&laquo; Newer</button></a>` : ''}${off + 200 < r.total ? `<a href="${hashLink('activity', { ...q, offset: off + 200 })}"><button>Older &raquo;</button></a>` : ''}</div>`;
  $('#af').onsubmit = e => { e.preventDefault(); location.hash = hashLink('activity', Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v))); };
}
async function pgUsers() {
  await loadPs(); const users = await api('/api/users');
  $('#main').innerHTML = `<h2>Users</h2><div class="row"><button class="primary" data-act="add">+ Add user</button></div><div class="tw"><table><tr><th>Username</th><th>Name</th><th>Role</th><th>Police station / division</th><th>E-mail (OTP)</th><th>Last login</th><th>Status</th><th></th></tr>
  ${users.map(u => `<tr><td>${esc(u.username)}</td><td>${esc(u.full_name)}</td><td>${esc(u.role === 'ps' ? 'Police Station' : u.role === 'division' ? 'Division / Circle' : u.role === 'cyber' ? 'Cyber Cell' : 'System Admin')}</td><td>${esc(u.ps_name || u.division_name || '')}</td><td class="small">${esc(u.email || '')}</td><td>${fmtDT(u.last_login)}</td><td>${u.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Disabled</span>'}</td>
  <td class="nowrap"><button data-act="edit" data-id="${u.id}">Edit</button> <button data-act="reset" data-id="${u.id}" data-n="${esc(u.username)}">Reset password</button></td></tr>`).join('')}</table></div>`;
  const divs = await api('/api/divisions');
  const form = u => `<div class="grid"><div><label>Username</label><input name="username" value="${esc(u.username || '')}" ${u.id ? 'disabled' : 'required'}></div><div><label>Full name</label><input name="full_name" value="${esc(u.full_name || '')}" required></div>
    <div><label>Role</label><select name="role" id="urole">${opts([['ps', 'Police Station User'], ['division', 'Division / Circle User'], ['cyber', 'Cyber Cell User'], ['admin', 'System Admin']], u.role || 'ps')}</select></div>
    <div><label>Police station (for PS users)</label><select name="ps_id">${opts(PSS.filter(p => p.active || p.id == u.ps_id).map(p => [p.id, p.name]), u.ps_id, '-- none --')}</select></div>
    <div><label>Division / circle (for division users)</label><select name="division_id">${opts(divs.filter(d => d.active || d.id == u.division_id).map(d => [d.id, d.name]), u.division_id, '-- none --')}</select></div>
    <div><label>E-mail (login OTP is sent here; required for PS / division / cyber cell users)</label><input name="email" type="email" value="${esc(u.email || '')}"></div>
    ${u.id ? `<div><label>Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Disabled']], u.active ? '1' : '0')}</select></div>` : `<div><label>Temporary password (min 8, letters + digits)</label><input name="password" required></div>`}</div>
    <p class="muted small">New and reset passwords must be changed by the user at first login.</p>`;
  ACT.add = () => modal('Add user', form({}), { onSubmit: async f => { await post('/api/users', { ...f, ps_id: +f.ps_id || null, division_id: +f.division_id || null }); toast('User created'); route(); } });
  ACT.edit = b => { const u = users.find(x => x.id == b.dataset.id); modal('Edit ' + u.username, form(u), { onSubmit: async f => { await put('/api/users/' + u.id, { full_name: f.full_name, role: f.role, ps_id: +f.ps_id || null, division_id: +f.division_id || null, email: f.email, active: f.active === '1' }); toast('User updated'); route(); } }); };
  ACT.reset = b => modal('Reset password - ' + b.dataset.n, '<label>New temporary password (leave blank to auto-generate)</label><input name="p"><p class="muted small">The user will be forced to change it at next login.</p>', { submit: 'Reset', onSubmit: async f => { const r = await post(`/api/users/${b.dataset.id}/reset-password`, { new_password: f.p }); alert('Temporary password for ' + b.dataset.n + ':\n\n' + r.temp_password + '\n\nShare it securely. It will not be shown again.'); } });
}
async function pgPs() {
  await loadPs();
  $('#main').innerHTML = `<h2>Police stations</h2><div class="row"><button class="primary" data-act="add">+ Add police station</button><span class="muted small">Address / phone / e-mail appear in the letterhead of the requisition letter.</span></div><div class="tw"><table><tr><th>Name</th><th>Division / circle</th><th>Letter code</th><th>District</th><th>Address</th><th>Phone</th><th>E-mail</th><th>Status</th><th></th></tr>
  ${PSS.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.division_name || '')}</td><td>${esc(p.code || '')}</td><td>${esc(p.district)}</td><td class="small">${esc(p.address)}</td><td>${esc(p.phone)}</td><td>${esc(p.email)}</td><td>${p.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td class="nowrap"><button data-act="edit" data-id="${p.id}">Edit</button> <button class="danger" data-act="delete" data-id="${p.id}" data-n="${esc(p.name)}">Delete</button></td></tr>`).join('')}</table></div>`;
  const divs = await api('/api/divisions');
  const form = p => `<label>Name</label><input name="name" value="${esc(p.name || '')}" required><div class="grid" style="margin-top:8px"><div><label>Division / circle</label><select name="division_id">${opts(divs.filter(d => d.active || d.id == p.division_id).map(d => [d.id, d.name]), p.division_id, '-- none --')}</select></div><div><label>Letter code (e.g. KOT; blank = automatic from name)</label><input name="code" value="${esc(p.code || '')}" maxlength="10"></div></div><label style="margin-top:8px">District</label><input name="district" value="${esc(p.district || APP.district || '')}">
    <label style="margin-top:8px">Address (letterhead)</label><input name="address" value="${esc(p.address || '')}"><div class="grid" style="margin-top:8px"><div><label>Phone</label><input name="phone" value="${esc(p.phone || '')}"></div><div><label>E-mail</label><input name="email" value="${esc(p.email || '')}"></div></div>
    ${p.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], p.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add police station', form({}), { onSubmit: async f => { await post('/api/police-stations', { ...f, division_id: +f.division_id || null }); route(); } });
  ACT.delete = async b => { if (!confirm(`Delete police station "${b.dataset.n}"?\n\nOnly a station with no requests and no users can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/police-stations/' + b.dataset.id, { method: 'DELETE' }); toast('Police station deleted'); route(); } catch (e) { toast(e.message, true); } };
  ACT.edit = b => { const p = PSS.find(x => x.id == b.dataset.id); modal('Edit police station', form(p), { onSubmit: async f => { await put('/api/police-stations/' + p.id, { name: f.name, district: f.district, address: f.address, phone: f.phone, email: f.email, division_id: +f.division_id || null, code: f.code, active: f.active === '1' }); route(); } }); };
}

async function pgDivisions() {
  const dv = await api('/api/divisions');
  $('#main').innerHTML = `<h2>Divisions / circles</h2><div class="row"><button class="primary" data-act="add">+ Add division</button><span class="muted small">Assign police stations to a division in Police Stations; a division user can work on every station of the division. Create the division users in Users.</span></div><div class="tw"><table><tr><th>Division / circle</th><th>E-mail (copy of TSP replies)</th><th>Police stations</th><th>Status</th><th></th></tr>
  ${dv.map(d => `<tr><td>${esc(d.name)}</td><td class="small">${esc(d.email || '')}</td><td class="small">${esc(d.ps_names || '-')} <span class="muted">(${d.n_ps})</span></td><td>${d.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td class="nowrap"><button data-act="edit" data-id="${d.id}">Edit</button> <button class="danger" data-act="delete" data-id="${d.id}" data-n="${esc(d.name)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="5" class="muted">No divisions yet</td></tr>'}</table></div>`;
  const form = d => `<label>Name</label><input name="name" value="${esc(d.name || '')}" required><label style="margin-top:8px">Division e-mail id (the TSP replies mailed to the police stations are copied here; several ids separated by comma)</label><input name="email" value="${esc(d.email || '')}">${d.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], d.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add division / circle', form({}), { onSubmit: async f => { await post('/api/divisions', f); route(); } });
  ACT.delete = async b => { if (!confirm(`Delete division "${b.dataset.n}"?\n\nIts police stations stay but are no longer in any division.`)) return; try { await api('/api/divisions/' + b.dataset.id, { method: 'DELETE' }); toast('Division deleted'); route(); } catch (e) { toast(e.message, true); } };
  ACT.edit = b => { const d = dv.find(x => x.id == b.dataset.id); modal('Edit division / circle', form(d), { onSubmit: async f => { await put('/api/divisions/' + d.id, { name: f.name, email: f.email, active: f.active === '1' }); route(); } }); };
}

/*S*/async function pgSettings() {
  const s = await api('/api/settings'), v = k => esc(s[k] || '');
  $('#main').innerHTML = `<h2>Mail &amp; settings</h2><form id="sf2"><div class="card"><h3 style="margin-top:0">Office &amp; security</h3><div class="grid"><div><label>Office name (notesheet / mail)</label><input name="office_name" value="${v('office_name')}"></div><div><label>District</label><input name="district_name" value="${v('district_name')}"></div>
  <div><label>SP designation (letter / notesheet)</label><input name="sp_designation" value="${v('sp_designation')}"></div><div><label>Incharge Cyber Cell designation (SM notice signature option)</label><input name="cyber_designation" value="${v('cyber_designation')}"></div><div><label>Cyber Cell letter number code (SM notices, e.g. CC)</label><input name="cyber_letter_code" maxlength="12" value="${v('cyber_letter_code')}"></div><div><label>Session idle time-out (minutes, 5-480)</label><input name="session_timeout_min" value="${v('session_timeout_min')}"></div><div><label>Lock after wrong passwords - same user + same PC</label><input name="lock_user_ip" value="${v('lock_user_ip')}"></div><div><label>Lock after wrong passwords - same user from any PC</label><input name="lock_user_any" value="${v('lock_user_any')}"></div><div><label>Lock after wrong passwords - same PC (any user)</label><input name="lock_ip" value="${v('lock_ip')}"></div><div><label>Lock time (minutes)</label><input name="lock_minutes" value="${v('lock_minutes')}"></div><div><label>Tie a login to the PC's IP address</label><select name="bind_session_ip"><option value="0" ${s.bind_session_ip !== '1' ? 'selected' : ''}>No (browser only)</option><option value="1" ${s.bind_session_ip === '1' ? 'selected' : ''}>Yes (re-login if IP changes)</option></select></div></div></div>
  <div class="card"><h3 style="margin-top:0">Department logo</h3><div class="muted small" style="margin-bottom:8px">Saved once; it is printed at the top centre of every letter (requisition letter, 63(4)(c) certificate, social media notice; not the notesheet). PNG / JPG / GIF / WEBP, up to 700 KB.</div>
  <div class="row" style="align-items:center"><div id="logoprev" style="min-width:110px;min-height:70px;border:1px dashed var(--line);display:flex;align-items:center;justify-content:center;padding:4px" class="muted small">No logo saved</div>
  <div><input type="file" id="logofile" accept="image/png,image/jpeg,image/gif,image/webp"></div><button type="button" class="primary" data-act="logosave">Save logo</button><button type="button" data-act="logorm">Remove logo</button></div></div>
  <div class="card"><h3 style="margin-top:0">Outgoing e-mail (SMTP)</h3><div class="grid"><div><label>Permanent CC address(es)</label><input name="cc_email" value="${v('cc_email')}" placeholder="added in CC of every TSP mail"></div><div><label>From address</label><input name="smtp_from" value="${v('smtp_from')}"></div>
  <div><label>SMTP host</label><input name="smtp_host" value="${v('smtp_host')}"></div><div><label>Port</label><input name="smtp_port" value="${v('smtp_port')}"></div><div><label>Security</label><select name="smtp_security">${opts([['starttls', 'STARTTLS (587)'], ['ssl', 'SSL/TLS (465)'], ['none', 'None (25, internal relay only)']], s.smtp_security)}</select></div>
  <div><label>SMTP username</label><input name="smtp_user" value="${v('smtp_user')}"></div><div><label>SMTP password ${s.smtp_password_set ? '(set - leave blank to keep)' : ''}</label><input name="smtp_password" type="password" autocomplete="new-password"></div><div><label>Timeout (sec)</label><input name="smtp_timeout" value="${v('smtp_timeout')}"></div></div>
  <div class="row" style="margin-top:8px"><button type="button" data-act="testsmtp">Test SMTP connection</button><span class="muted small">Save the settings first. Connects, starts TLS and logs in; no mail is sent.</span></div>
  <p class="muted small">Tip: set the environment variable CDR_SMTP_PASSWORD on the server to keep the password out of the database.</p></div>
  <div class="card"><h3 style="margin-top:0">Login OTP e-mail &amp; daily database backup (separate mailbox, SMTP only)</h3><div class="muted small" style="margin-bottom:8px">Police station and division users always receive a one-time password on their e-mail address at every login; Cyber Cell users receive it while "Cyber Cell login through OTP" is On (when Off, the OTP is not required for them). The System Admin logs in with the password alone. OTP mails are sent from this mailbox only - it is separate from the notice mailbox above and uses no IMAP. <b>Until it is configured, police station / division / cyber cell users cannot login.</b> The same mailbox receives a copy of the database every day when the date changes.</div>
  <div class="grid"><div><label>From / mailbox address</label><input name="otp_smtp_from" value="${v('otp_smtp_from')}" placeholder="otp@example.gov.in"></div><div><label>SMTP host</label><input name="otp_smtp_host" value="${v('otp_smtp_host')}"></div><div><label>Port</label><input name="otp_smtp_port" value="${v('otp_smtp_port')}"></div>
  <div><label>Security</label><select name="otp_smtp_security">${opts([['starttls', 'STARTTLS (587)'], ['ssl', 'SSL/TLS (465)'], ['none', 'None (internal relay only)']], s.otp_smtp_security)}</select></div><div><label>SMTP username</label><input name="otp_smtp_user" value="${v('otp_smtp_user')}"></div>
  <div><label>SMTP password ${s.otp_smtp_password_set ? '(set - leave blank to keep)' : ''}</label><input name="otp_smtp_password" type="password" autocomplete="new-password"></div><div><label>OTP valid for (minutes, 1-30)</label><input name="otp_minutes" value="${v('otp_minutes')}"></div>
  <div><label>Cyber Cell login through OTP</label><select name="cyber_otp">${opts([['1', 'On - password + e-mail OTP is mandatory'], ['0', 'Off - password alone is enough']], s.cyber_otp || '1')}</select></div>
  <div><label>Daily database backup by e-mail</label><select name="backup_enabled">${opts([['1', 'On (mailed to the mailbox address above)'], ['0', 'Off']], s.backup_enabled || '1')}</select></div></div>
  <div class="row" style="margin-top:8px"><button type="button" data-act="testotp">Test OTP SMTP</button><button type="button" data-act="testotpmail">Send test mail to...</button><button type="button" data-act="backupnow">Send database backup now</button></div>
  <div class="muted small" style="margin-top:6px">Last backup: ${s.backup_last_at ? esc(s.backup_last_at) + ' - ' : ''}${esc(s.backup_last_status || 'not sent yet')}. The mailed copy is the complete database (nothing removed, so it also holds the stored mail / API passwords - keep this mailbox protected). Environment variable CDR_OTP_SMTP_PASSWORD is also supported.</div></div>
  <div class="card"><h3 style="margin-top:0">Server archive &amp; reply tracking (IMAP)</h3><div class="muted small" style="margin-bottom:8px">A copy of every notice that is sent to a TSP is appended to the Sent folder of this mailbox (created if missing). The same mailbox's Inbox is checked for the TSP's reply: every notice carries a reference number (EML-year-serial) at the start of its subject, and a reply whose subject carries that number marks the TSP reply as received with its date and time. Leave the host empty to switch both off.</div><div class="grid"><div><label>IMAP host</label><input name="imap_host" value="${v('imap_host')}"></div><div><label>Port</label><input name="imap_port" value="${v('imap_port')}"></div>
  <div><label>Security</label><select name="imap_security">${opts([['ssl', 'SSL/TLS (993)'], ['starttls', 'STARTTLS (143)'], ['none', 'None (internal only)']], s.imap_security)}</select></div><div><label>IMAP username</label><input name="imap_user" value="${v('imap_user')}"></div>
  <div><label>IMAP password ${s.imap_password_set ? '(set - leave blank to keep)' : ''}</label><input name="imap_password" type="password" autocomplete="new-password"></div><div><label>Folder for the copy (Sent)</label><input name="imap_folder" value="${v('imap_folder')}" placeholder="Sent"></div>
  <div><label>Inbox folder to watch for replies</label><input name="imap_inbox" value="${v('imap_inbox')}" placeholder="INBOX"></div><div><label>Check the inbox every (minutes, 0 = off)</label><input name="imap_poll_minutes" inputmode="numeric" value="${v('imap_poll_minutes')}"></div></div>
  <div class="grid" style="margin-top:8px"><div><label>Email Reply to PS (module)</label><div class="muted small" style="padding-top:6px">Currently <b>${s.reply_to_ps === '1' ? 'ON' : 'OFF'}</b> - switch it On / Off with the button on the <b>TSP Reply Files</b> page.</div></div>
  <div><label>Wait for more parts (minutes, 0 = do not wait)</label><input name="reply_wait_minutes" inputmode="numeric" value="${v('reply_wait_minutes') || '30'}" title="A big TSP reply often comes in several mails. After the last mail the module waits this long, then analyses all the parts together and mails ONE reply to the police station"></div>
  <div class="grow"><label>Folder for the TSP reply files (blank = data\\TSP_Replies)</label><input name="reply_folder" value="${v('reply_folder')}" placeholder="D:\\TSP_Replies"></div></div>
  <div class="muted small">When on, every TSP reply found in the inbox (needs the inbox check above): every mail goes to the concerned police station <b>with a copy to its division</b> (division e-mail is set in Divisions) and a copy is kept in the server archive; <b>without attachment</b> it is forwarded as it is; <b>with attachment</b> the files are saved in <i>folder \\ request number \\ e-mail reference</i> (created if missing), analysed by the CDR analyzer (Excel / CSV / zip / 7z / rar) and the output files are mailed. The e-mail is then marked <i>Reply sent to PS</i> with the date and time, and when every e-mail of the request is done the request stage stays <b>Reply sent to PS</b> and the request is closed. See <a href="#/replyfiles">TSP Reply Files</a>. While it is On the inbox is read <b>automatically every minute</b> (whatever the interval below), so a reply is forwarded / saved and mailed as soon as it arrives. Only replies that arrive after it is switched on are handled.</div>
  <div class="row" style="margin-top:8px"><button type="button" data-act="testimap">Test IMAP connection</button><button type="button" data-act="chkinbox">Check inbox for TSP replies now</button><span class="muted small">Save the settings first. "Sent" (or blank / auto) uses the folder your mail server flags as Sent, so the mails appear under Sent items in your mail client.</span></div>
  <div class="muted small" style="margin-top:6px">Last inbox check: ${s.inbox_last_scan ? esc(s.inbox_last_scan) + ' - ' : ''}${esc(s.inbox_last_status || 'not run yet')}</div>
  <p class="muted small">Tip: CDR_IMAP_PASSWORD environment variable is also supported. If archiving fails, the mail is still recorded as sent and an "Archive" retry button appears.</p></div>
  <div class="card"><h3 style="margin-top:0">TSP / circle lookup API (optional)</h3><div class="grid"><div class="grow"><label>URL template, use {number}</label><input name="lookup_url" value="${v('lookup_url')}" placeholder="https://lookup.example/api?mobile={number}"></div>
  <div><label>JSON key for operator (dots for nesting)</label><input name="lookup_operator_key" value="${v('lookup_operator_key')}"></div><div><label>JSON key for circle</label><input name="lookup_circle_key" value="${v('lookup_circle_key')}"></div>
  <div><label>Auth header name (optional)</label><input name="lookup_auth_header" value="${v('lookup_auth_header')}" placeholder="e.g. X-API-Key"></div><div><label>Auth header value ${s.lookup_auth_value_set ? '(set - leave blank to keep)' : ''}</label><input name="lookup_auth_value" type="password" autocomplete="new-password"></div></div></div>
  <button class="primary">Save settings</button></form>`;
  ACT.chkinbox = async b => { b.disabled = true; try { const x = await post('/api/inbox/check', {}); toast(x.matched ? x.matched + ' reply(ies) found and marked' : 'No new reply found (' + x.checked + ' notice(s) checked)'); } catch (e) { toast(e.message, true); } b.disabled = false; };
  ACT.testsmtp = async b => { b.disabled = true; try { const r = await post('/api/settings/test-smtp'); toast(`SMTP OK - ${r.host}:${r.port} (${r.security})${r.authenticated ? ', login accepted' : ', no login configured'}`); } catch (e) { toast(e.message, true); } b.disabled = false; };
  const showLogo = d => { $('#logoprev').innerHTML = d ? `<img src="${d}" style="max-height:90px;max-width:220px" alt="logo">` : 'No logo saved'; };
  api('/api/logo').then(x => showLogo(x.data)).catch(() => {});
  ACT.logosave = async b => {
    const f = $('#logofile').files[0]; if (!f) { toast('Choose a logo image first', true); return; }
    if (f.size > 700 * 1024) { toast('The logo is too large (maximum 700 KB)', true); return; }
    const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(f); });
    b.disabled = true; try { await post('/api/logo', { data }); showLogo(data); toast('Logo saved - it now appears on every letter'); } catch (e) { toast(e.message, true); } b.disabled = false;
  };
  ACT.logorm = async () => { if (!confirm('Remove the department logo from all letters?')) return; try { await api('/api/logo', { method: 'DELETE' }); showLogo(''); toast('Logo removed'); } catch (e) { toast(e.message, true); } };
  ACT.testotp = async b => { b.disabled = true; try { const r = await post('/api/settings/test-otp-smtp', {}); toast(r.message); } catch (e) { toast(e.message, true); } b.disabled = false; };
  ACT.testotpmail = () => modal('Send OTP test mail', '<label>Send a test mail to</label><input name="to" type="email" required><p class="muted small">Save the settings first.</p>', { submit: 'Send', onSubmit: async f => { const r = await post('/api/settings/test-otp-smtp', { to: f.to }); toast(r.message); } });
  ACT.backupnow = async b => { b.disabled = true; try { const r = await post('/api/backup/send-now', {}); toast(r.message); route(); } catch (e) { toast(e.message, true); } b.disabled = false; };
  ACT.testimap = async b => { b.disabled = true; try { const r = await post('/api/settings/test-imap'); toast(`IMAP OK - copies will be saved in folder "${r.folder}"`); } catch (e) { toast(e.message, true); } b.disabled = false; };
  $('#sf2').onsubmit = async e => { e.preventDefault(); try { await put('/api/settings', Object.fromEntries(new FormData(e.target))); toast('Settings saved'); const me = await api('/api/me'); APP = me.app; startIdle(); route(); } catch (er) { toast(er.message, true); } };
}

async function pgLookupAdmin(q) {
  const [ser, keys] = await Promise.all([api('/api/tsp-series?' + qs({ q: q.q })), api('/api/api-keys')]);
  $('#main').innerHTML = `<h2>Lookup data &amp; API</h2><div class="card"><h3 style="margin-top:0">Numbering series (${ser.total} entries)</h3><div class="muted small" style="margin-bottom:8px">Fallback when the lookup API gives no answer. Import CSV lines: <code>prefix,operator,circle</code> (prefix 4-7 digits; longest prefix wins). The operator must match a TSP name or alias to be mapped.</div>
  <textarea id="csvin" placeholder="98765,Reliance Jio,Madhya Pradesh" style="min-height:90px"></textarea><div class="row" style="margin-top:8px"><button class="primary" data-act="imp">Import (add / update)</button><button class="danger" data-act="impr">Replace all</button>
  <form id="sq" class="row" style="margin:0 0 0 auto"><input name="q" placeholder="search prefix / operator" value="${esc(q.q || '')}"><button>Search</button></form></div>
  <div class="tw" style="max-height:260px"><table><tr><th>Prefix</th><th>Operator</th><th>Circle</th><th></th></tr>${ser.items.map(s => `<tr><td>${esc(s.prefix)}</td><td>${esc(s.operator)}</td><td>${esc(s.circle)}</td><td><button class="danger" data-act="del" data-id="${s.id}">&times;</button></td></tr>`).join('') || '<tr><td colspan=4 class="muted">No entries.</td></tr>'}</table></div></div>
  <div class="card"><h3 style="margin-top:0">TSP lookup API (for other systems)</h3><div class="small">Authenticate with header <code>X-API-Key: &lt;key&gt;</code>. At most 200 numbers per call. Every call is logged. External callers get API / numbering-series answers only (never answers derived from your case records).<br>
  Single / several: <code>GET /api/v1/tsp-lookup?mobile=9876543210,9123456789</code><br>Bulk: <code>POST /api/v1/tsp-lookup/bulk</code> with JSON <code>{"mobiles": ["9876543210", "9123456789"]}</code> &nbsp; (add <code>?format=csv</code> for CSV)</div>
  <div class="row" style="margin-top:10px"><button class="primary" data-act="newkey">Generate API key</button></div><div class="tw"><table><tr><th>Name</th><th>Created</th><th>Last used</th><th>Status</th><th></th></tr>
  ${keys.map(k => `<tr><td>${esc(k.name)}</td><td>${fmtDT(k.created_at)}</td><td>${fmtDT(k.last_used)}</td><td>${k.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Revoked</span>'}</td><td>${k.active ? `<button class="danger" data-act="revoke" data-id="${k.id}">Revoke</button>` : ''}</td></tr>`).join('') || '<tr><td colspan=5 class="muted">No keys.</td></tr>'}</table></div></div>`;
  $('#sq').onsubmit = e => { e.preventDefault(); location.hash = hashLink('admin/lookup', { q: new FormData(e.target).get('q') }); };
  const imp = rep => async () => { if (rep && !confirm('Delete all existing series and import only the text above?')) return; const r = await post('/api/tsp-series/import', { csv: $('#csvin').value, replace: rep }); toast(`Imported ${r.added} line(s)` + (r.bad_lines.length ? `; invalid lines: ${r.bad_lines.join(', ')}` : ''), r.bad_lines.length > 0); route(); };
  ACT.imp = imp(false); ACT.impr = imp(true);
  ACT.del = async b => { await api('/api/tsp-series/' + b.dataset.id, { method: 'DELETE' }); route(); };
  ACT.newkey = () => modal('Generate API key', '<label>Key name (system / user it is for)</label><input name="name" required>', { submit: 'Generate', onSubmit: async f => { const r = await post('/api/api-keys', f); alert('API key (copy now - it cannot be shown again):\n\n' + r.key); route(); } });
  ACT.revoke = async b => { if (confirm('Revoke this key?')) { await api('/api/api-keys/' + b.dataset.id, { method: 'DELETE' }); route(); } };
}

/* ====================== print / mail templates ====================== */
async function pgTemplates(q) {
  const list = await api('/api/templates'), cur = list.find(t => t.key === q.k) || list[0];
  $('#main').innerHTML = `<h2>Print templates</h2><div class="muted small" style="margin-bottom:8px">Customise the letter, notesheet and e-mail notices. Use the placeholders below (click to insert); tables are generated automatically. Simple HTML is allowed (scripts and external images are removed). The notice wording must be vetted by your legal section.</div>
  <div class="row">${list.map(t => `<a href="${hashLink('admin/templates', { k: t.key })}"><button class="${t.key === cur.key ? 'primary' : ''}">${esc(t.name)}${t.custom ? ' *' : ''}</button></a>`).join('')}</div>
  <div class="card"><div class="muted small">* = customised. Printed documents use A4 portrait.</div>
  ${cur.has_subject ? `<label style="margin-top:8px">Subject</label><input id="tsub" value="${esc(cur.subject)}" style="width:100%">` : ''}
  <label style="margin-top:8px">Template (HTML)</label><textarea id="tbody" spellcheck="false" style="min-height:340px;font-family:ui-monospace,Consolas,monospace;font-size:12px">${esc(cur.body)}</textarea>
  <div style="margin:8px 0"><span class="muted small">Placeholders:</span> ${cur.keys.map(k => `<span class="chip" data-act="ins" data-k="${k.key}" title="${esc(k.help)}${k.html ? ' (generated block)' : ''}">{{${k.key}}}${k.html ? ' &#9638;' : ''}</span>`).join(' ')}</div>
  <div class="muted small">Required: ${cur.required.map(r => `{{${r}}}`).join(', ')}</div>
  <div class="row" style="margin-top:10px"><button data-act="prev">Preview</button><button class="primary" data-act="save">Save template</button><button class="danger" data-act="reset">Reset to default</button></div></div>
  <div id="pv"></div>`;
  const getv = () => ({ subject: $('#tsub') ? $('#tsub').value : '', body: $('#tbody').value });
  ACT.ins = b => { const ta = $('#tbody'); ta.focus(); ta.setRangeText('{{' + b.dataset.k + '}}', ta.selectionStart, ta.selectionEnd, 'end'); };
  const tpl = () => { const c = $('#pvedit').cloneNode(true);       // edited preview -> template: protected placeholder elements become {{key}} again
    c.querySelectorAll('[data-ph]').forEach(n => n.replaceWith(document.createTextNode('{{' + n.dataset.ph + '}}')));
    c.querySelectorAll('[contenteditable]').forEach(n => n.removeAttribute('contenteditable')); return c.innerHTML; };
  ACT.prev = async () => { try { const r = await post(`/api/templates/${cur.key}/preview`, { ...getv(), mark: true });
    const tb = [['bold', '<b>B</b>'], ['italic', '<i>I</i>'], ['underline', '<u>U</u>'], ['justifyLeft', 'Left'], ['justifyCenter', 'Center'], ['justifyRight', 'Right'], ['insertUnorderedList', '&bull; List'], ['undo', 'Undo'], ['redo', 'Redo']];
    $('#pv').innerHTML = `<div class="card"><div class="row noprint"><b>Preview - click in the document to edit it directly</b><span class="muted small grow">${esc(r.note)} Highlighted fields are placeholders: they are filled automatically and cannot be typed over (delete a whole field to remove it).${r.subject ? ' &middot; Subject: <b>' + esc(r.subject) + '</b>' : ''}</span></div>
      <div class="row noprint tbar">${tb.map(([c, l]) => `<button type="button" data-act="fmt" data-c="${c}">${l}</button>`).join('')}<span class="grow"></span><button type="button" data-act="applyprev">Use edits in editor</button><button type="button" class="primary" data-act="saveprev">Save template from preview</button><button type="button" data-act="pprint">Print preview</button></div>
      <div class="docview" id="pvedit" contenteditable="true" spellcheck="false">${r.html}</div></div>`;
    try { document.execCommand('styleWithCSS', false, true); } catch (e) { }
    ACT.fmt = b => { $('#pvedit').focus(); document.execCommand(b.dataset.c, false, null); };
    ACT.pprint = () => printHtml($('#pvedit').innerHTML.replace(/ contenteditable="[^"]*"/g, ''));
    ACT.applyprev = () => { $('#tbody').value = tpl(); toast('Edits copied to the template editor above - press Save template'); };
    ACT.saveprev = async () => { try { const body = tpl(); const x = await put('/api/templates/' + cur.key, { subject: getv().subject, body }); $('#tbody').value = x.body; toast('Template saved'); route(); } catch (e) { toast(e.message, true); } };
  } catch (e) { toast(e.message, true); } };
  ACT.save = async () => { try { const r = await put('/api/templates/' + cur.key, getv()); $('#tbody').value = r.body; toast('Template saved'); route(); } catch (e) { toast(e.message, true); } };
  ACT.reset = async () => { if (!confirm('Discard your changes and restore the default template?')) return; await post(`/api/templates/${cur.key}/reset`); toast('Default restored'); route(); };
}

async function pgTsps() {
  const tsps = await api('/api/tsps');
  $('#main').innerHTML = `<h2>TSP management</h2><div class="row"><button class="primary" data-act="add">+ Add TSP</button><span class="muted small">Emails are sent to the address(es) below, with the permanent CC from Mail &amp; Settings. "ALL" in a request mails every <b>active</b> TSP.</span></div><div class="tw"><table><tr><th>TSP</th><th>Nodal email(s)</th><th>Lookup aliases</th><th>Status</th><th></th></tr>
  ${tsps.map(t => `<tr><td>${esc(t.name)}</td><td>${esc(t.email) || '<span style="color:var(--bad)">not set</span>'}</td><td class="small">${esc(t.alias)}</td><td>${t.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td class="nowrap"><button data-act="edit" data-id="${t.id}">Edit</button> <button class="danger" data-act="delete" data-id="${t.id}" data-n="${esc(t.name)}">Delete</button></td></tr>`).join('')}</table></div>`;
  const form = t => `<label>TSP name</label><input name="name" value="${esc(t.name || '')}" required><label style="margin-top:8px">Nodal email address(es) - separate with ; or ,</label><input name="email" value="${esc(t.email || '')}">
    <label style="margin-top:8px">Operator names used in lookup data (aliases, ; separated)</label><input name="alias" value="${esc(t.alias || '')}">${t.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], t.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add TSP', form({}), { onSubmit: async f => { await post('/api/tsps', f); route(); } });
  ACT.delete = async b => { if (!confirm(`Delete TSP "${b.dataset.n}"?\n\nOnly a TSP that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/tsps/' + b.dataset.id, { method: 'DELETE' }); toast('TSP deleted'); route(); } catch (e) { toast(e.message, true); } };
  ACT.edit = b => { const t = tsps.find(x => x.id == b.dataset.id); modal('Edit TSP', form(t), { onSubmit: async f => { await put('/api/tsps/' + t.id, { name: f.name, email: f.email, alias: f.alias, active: f.active === '1' }); route(); } }); };
}
/* ====================== social media platform notices (Section 94 BNSS) ====================== */
const SM_KINDS = [['URL', 'Profile URL'], ['USERNAME', 'User Name'], ['EMAIL', 'Email ID'], ['MOBILE', 'Mobile Number'], ['IMEI', 'IMEI'], ['DEVICE', 'Android / Device ID'], ['OTHER', 'Other']];
const smKind = k => (SM_KINDS.find(x => x[0] === k) || [k, k])[1];
let SMI = [];
const smMobile = v => { const d = v.replace(/[\s\-().]/g, ''); if (d.startsWith('+') || !/^\d+$/.test(d)) return d; return d.length === 12 && d.startsWith('91') ? '+' + d : d.length === 11 && d.startsWith('0') ? '+91' + d.slice(1) : '+91' + d; };

async function pgPlatforms() {
  const list = await api('/api/sm-platforms');
  $('#main').innerHTML = `<h2>Social media platforms</h2><div class="row"><button class="primary" data-act="add">+ Add platform</button><span class="muted small">Police stations select one of the active platforms when they raise a Section 94 BNSS notice.</span></div>
  <div class="tw"><table><tr><th>Platform</th><th>Address</th><th>E-mail</th><th>Status</th><th>Notices</th><th></th></tr>
  ${list.map(p => `<tr><td>${esc(p.name)}</td><td class="small" style="white-space:pre-line">${esc(p.address)}</td><td class="small">${esc(p.email) || '-'}</td><td>${p.active ? '<span class="badge b-ok">Active</span>' : '<span class="badge b-rej">Inactive</span>'}</td><td>${p.used}</td>
  <td class="nowrap"><button data-act="edit" data-id="${p.id}">Edit</button> <button data-act="delete" data-id="${p.id}" data-n="${esc(p.name)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="6" class="muted">No platform yet - add one.</td></tr>'}</table></div>`;
  const form = p => `<label>Social media platform name *</label><input name="name" value="${esc(p.name || '')}" required>
    <label style="margin-top:8px">Address *</label><textarea name="address" rows="3" required>${esc(p.address || '')}</textarea>
    <label style="margin-top:8px">Nodal / grievance e-mail (optional, for reference)</label><input name="email" value="${esc(p.email || '')}">
    ${p.id ? `<label style="margin-top:8px">Status</label><select name="active">${opts([['1', 'Active'], ['0', 'Inactive']], p.active ? '1' : '0')}</select>` : ''}`;
  ACT.add = () => modal('Add social media platform', form({}), { onSubmit: async f => { await post('/api/sm-platforms', f); route(); } });
  ACT.edit = b => { const p = list.find(x => x.id == b.dataset.id); modal('Edit platform', form(p), { onSubmit: async f => { await put('/api/sm-platforms/' + p.id, { name: f.name, address: f.address, email: f.email, active: f.active === '1' }); route(); } }); };
  ACT.delete = async b => { if (!confirm(`Delete platform "${b.dataset.n}"?\n\nOnly a platform that was never used can be deleted; otherwise mark it Inactive.`)) return; try { await api('/api/sm-platforms/' + b.dataset.id, { method: 'DELETE' }); toast('Platform deleted'); route(); } catch (e) { toast(e.message, true); } };
}

function smIdTable() {
  return `<div class="tw"><table class="formrows"><tr><th style="width:44px">#</th><th style="width:190px">Type</th><th>Identifier</th><th style="width:60px"></th></tr>
  ${SMI.map((x, i) => `<tr data-i="${i}"><td>${i + 1}</td><td><select data-f="kind">${opts(SM_KINDS, x.kind)}</select></td><td><input data-f="value" value="${esc(x.value)}" style="width:100%"></td><td><button type="button" data-act="rm" data-i="${i}">&times;</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">No identifier added yet.</td></tr>'}</table></div>`;
}

async function pgSmForm(id, copyId) {
  const [plats] = await Promise.all([api('/api/sm/platforms'), loadPs()]);
  let r = { platform_id: '', case_type: 'FIR', crime_no: '', sections: '', io_name: '', ps_id: ME.ps_id || (PSS.length === 1 ? PSS[0].id : ''), ps_letter_no: '', ps_letter_date: localDate(), remarks: '', period_from: '', period_to: '', brief: '' };
  SMI = [];
  if (id) { const e = await api('/api/sm/' + id); if (e.locked) { $('#main').innerHTML = '<div class="card">&#128274; This notice is locked because the platform reference number has been saved, so it cannot be edited. Use <a href="#/smcopy/' + id + '">Edit as new / Submit as new</a> to issue a corrected notice.</div>'; return; } r = e; SMI = e.identifiers.map(x => ({ kind: x.kind, value: x.value })); }
  else if (copyId) {   // submit an earlier notice again as a NEW one: same platform / case / identifiers, new letter number, date and period
    const e = await api('/api/sm/' + copyId);
    r = { ...r, platform_id: e.platform_id, case_type: e.case_type, crime_no: e.crime_no, sections: e.sections || '', io_name: e.io_name || '', ps_id: e.ps_id, remarks: e.remarks || '', brief: e.brief || '' };
    SMI = e.identifiers.map(x => ({ kind: x.kind, value: x.value })); r.copyOf = e.sm_no;
  }
  const today = localDate(), psField = ME.role === 'ps' ? `<input value="${esc(ME.ps_name)}" disabled>` : `<select id="s_ps">${opts(PSS.filter(p => p.active || p.id == r.ps_id).map(p => [p.id, p.name]), r.ps_id, '-- select --')}</select>`;
  $('#main').innerHTML = `<h2>${id ? 'Edit notice ' + esc(r.sm_no) : r.copyOf ? 'New notice (copied from ' + esc(r.copyOf) + ')' : 'New social media notice'} <span class="muted small">(Section 94 BNSS)</span></h2>
  ${r.copyOf ? `<div class="card" style="background:var(--note-bg);border-color:var(--note-line)">Copied from <b>${esc(r.copyOf)}</b>. A new letter number is generated on submit &mdash; set the new letter date and the new <b>period of information sought</b>, and change the identifiers / description if needed.</div>` : ''}
  <div class="card"><div class="grid fgrid">
    <div style="grid-column:1/-1"><label>Social media platform *</label><select id="s_pf" style="max-width:420px">${opts(plats.map(p => [p.id, p.name]), r.platform_id, '-- select platform --')}</select><div class="muted small" id="s_pfaddr" style="white-space:pre-line;margin-top:4px"></div></div>
    <div><label>Type</label><select id="s_ct">${opts([['FIR', 'FIR'], ['Complaint', 'Complaint'], ['MARG', 'MARG'], ['Other', 'Other']], r.case_type)}</select></div>
    <div><label>FIR / Complaint No. *</label><input id="s_crime" value="${esc(r.crime_no)}"></div>
    <div id="s_secw"><label>Sections of law (FIR)</label><input id="s_sec" maxlength="200" placeholder="e.g. 303(2), 318(4) BNS" value="${esc(r.sections || '')}"></div>
    <div><label>Police station *</label>${psField}</div>
    <div><label>Cyber Cell letter number (automatic)</label><input value="${esc(r.ps_letter_no || '')}" placeholder="Generated when submitted" disabled></div>
    <div><label>Letter date * (not a future date)</label><input type="date" id="s_ld" max="${today}" value="${esc(r.ps_letter_date)}"></div>
    <div><label>Investigating Officer *</label><input id="s_io" maxlength="120" placeholder="Name (and rank)" value="${esc(r.io_name || '')}"></div>
    <div><label>Remarks</label><input id="s_rem" value="${esc(r.remarks || '')}"></div>
    ${id ? `<div><label>Platform reference number</label><input id="s_pref" maxlength="120" value="${esc(r.platform_ref || '')}"></div>` : ''}</div></div>
  <div class="card"><b style="font-size:15px">Period of information sought</b> <span class="muted small">&mdash; both dates, or leave both empty</span>
    <div class="row" style="margin-top:6px"><div><label>From</label><input type="date" id="s_pf_from" max="${today}" value="${esc(r.period_from || '')}"></div><div><label>To</label><input type="date" id="s_pf_to" max="${today}" value="${esc(r.period_to || '')}"></div></div></div>
  <div class="card"><b style="font-size:15px">Brief description of the request *</b> <span class="muted small">&mdash; brief facts / purpose; printed before the identifiers table. The standard &quot;Information Required&quot; text is printed below the table</span>
    <textarea id="s_brief" rows="5" style="width:100%;margin-top:6px" maxlength="4000">${esc(r.brief || '')}</textarea></div>
  <div class="card"><div class="row" style="align-items:center;margin-bottom:4px"><b style="font-size:15px" class="grow">Request identifiers</b><span class="muted small" id="s_cnt"></span><button type="button" data-act="clear">Clear all</button></div>
    <div class="row" style="align-items:flex-start"><div><label>Type</label><select id="s_bk" style="min-width:190px">${opts(SM_KINDS, 'URL')}</select></div>
    <div class="grow"><label>Add in bulk - one per line (or separated by comma / semicolon); paste a column from Excel</label><textarea id="s_bulk" rows="4" style="width:100%" placeholder="https://www.example.com/profile/abc&#10;https://www.example.com/profile/xyz"></textarea></div>
    <div style="align-self:flex-end"><button type="button" class="primary" data-act="addids">Add identifiers</button></div></div>
    <div id="s_idwrap" style="margin-top:8px">${smIdTable()}</div></div>
  <div class="row"><button class="primary" data-act="save">${id ? 'Save changes' : 'Submit &amp; generate notice'}</button><a href="${id ? '#/sm/' + id : '#/sm'}"><button type="button">Cancel</button></a></div>`;
  const redraw = () => { $('#s_idwrap').innerHTML = smIdTable(); $('#s_cnt').textContent = SMI.length + ' identifier(s)'; };
  const pfShow = () => { const p = plats.find(x => x.id == $('#s_pf').value); $('#s_pfaddr').textContent = p ? p.address : ''; };
  const secShow = () => { $('#s_secw').style.visibility = $('#s_ct').value === 'FIR' ? 'visible' : 'hidden'; };
  $('#s_pf').onchange = pfShow; $('#s_ct').onchange = secShow; pfShow(); secShow(); redraw();
  ONINPUT = e => { const tr = e.target.closest('tr[data-i]'); if (tr && e.target.dataset.f) SMI[+tr.dataset.i][e.target.dataset.f] = e.target.value; };
  ACT.addids = () => {
    const kind = $('#s_bk').value, vals = $('#s_bulk').value.split(/[\n\r,;\t]+/).map(v => v.trim()).filter(Boolean);
    if (!vals.length) { toast('Enter at least one identifier', true); return; }
    vals.forEach(v => SMI.push({ kind, value: kind === 'MOBILE' ? smMobile(v) : v })); $('#s_bulk').value = ''; redraw(); toast(vals.length + ' identifier(s) added');
  };
  ACT.rm = b => { SMI.splice(+b.dataset.i, 1); redraw(); };
  ACT.clear = () => { if (SMI.length && confirm('Remove all identifiers?')) { SMI = []; redraw(); } };
  ACT.save = async b => {
    const body = { platform_id: +($('#s_pf').value || 0), case_type: $('#s_ct').value, crime_no: $('#s_crime').value, sections: $('#s_ct').value === 'FIR' ? $('#s_sec').value : '',
      ps_id: ME.role === 'ps' ? ME.ps_id : +($('#s_ps').value || 0), ps_letter_date: $('#s_ld').value, io_name: $('#s_io').value, remarks: $('#s_rem').value, platform_ref: id ? $('#s_pref').value : '',
      period_from: $('#s_pf_from').value, period_to: $('#s_pf_to').value, brief: $('#s_brief').value, identifiers: SMI.filter(x => x.value.trim()) };
    b.disabled = true;
    try { const x = id ? (await put('/api/sm/' + id, body), { id }) : await post('/api/sm', body); toast(id ? 'Notice updated' : 'Notice submitted'); location.hash = '#/sm/' + x.id; }
    catch (e) { toast(e.message, true); b.disabled = false; }
  };
}

async function pgSmList(q) {
  const res = await api('/api/sm?' + qs({ q: q.q }));
  $('#main').innerHTML = `<h2>Social media notices</h2><div class="card noprint"><form class="row" id="sf"><div class="grow"><label>Search (FIR / complaint no., platform, letter no., IO, platform ref., identifier)</label><input name="q" value="${esc(q.q || '')}" style="width:100%"></div>
    <button class="primary">Search</button><a href="#/sm"><button type="button">Reset</button></a><a href="#/smnew"><button type="button" class="primary">+ New notice</button></a></form></div>
  <div class="tw"><table><tr><th>Notice</th><th>Platform</th><th>FIR / Complaint</th><th>Police station</th><th>Letter no.</th><th>IO</th><th>Identifiers</th><th>Platform ref. no.</th></tr>
  ${res.items.map(r => `<tr class="click" data-act="open" data-id="${r.id}"><td class="nowrap">${esc(r.sm_no)}</td><td>${esc(r.platform_name)}</td><td>${esc(r.crime_no)}<div class="muted small">${esc(r.case_type)}</div></td><td>${esc(r.ps_name)}</td>
  <td>${esc(r.ps_letter_no)}<div class="muted small">${fmtD(r.ps_letter_date)}</div></td><td>${esc(r.io_name)}</td><td>${r.n_ids}</td><td>${esc(r.platform_ref) || '<span class="muted">-</span>'}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">No notices found.</td></tr>'}</table></div>`;
  $('#sf').onsubmit = e => { e.preventDefault(); location.hash = hashLink('sm', Object.fromEntries(new FormData(e.target)) ); };
  ACT.open = b => { location.hash = '#/sm/' + b.dataset.id; };
}

async function pgSmView(id) {
  const r = await api('/api/sm/' + id); let signer = 'sp', html_ = '';
  $('#main').innerHTML = `<div class="row noprint"><a href="#/sm"><button>&laquo; Notices</button></a><button class="primary" data-act="print">Print notice (A4)</button>${r.locked ? `<button disabled title="Locked: the platform reference number is saved">&#128274; Locked</button>` : `<a href="#/smedit/${id}"><button>Edit</button></a>`}${ME.role === 'admin' ? `<button data-act="togglelock">${r.locked ? 'Unlock (admin)' : 'Lock'}</button>` : ''}<a href="#/smcopy/${id}"><button>Edit as new / Submit as new</button></a><a href="#/smnew"><button>+ New notice</button></a>
    <span class="muted small">${esc(r.sm_no)} &middot; ${esc(r.platform_name)} &middot; ${r.identifiers.length} identifier(s)</span></div>
  <div class="card noprint"><div class="row" style="align-items:flex-end"><div><label>Notice to be signed by</label><select id="v_signer">${opts([['sp', 'Superintendent of Police (SP)'], ['cyber', 'Incharge, Cyber Cell']], 'sp')}</select></div>
    <div class="grow" style="max-width:360px"><label>Platform reference number (after the platform acknowledges)</label><input id="v_ref" maxlength="120" value="${esc(r.platform_ref || '')}" placeholder="e.g. case / ticket no. given by the platform"></div>
    <button type="button" data-act="saveref">Save reference no.</button></div></div>
  <div class="docview" id="v_doc" style="margin-top:8px"></div>`;
  const load = async () => { html_ = (await api(`/api/sm/${id}/notice?signer=${signer}`)).html; $('#v_doc').innerHTML = html_; };
  await load();
  $('#v_signer').onchange = e => { signer = e.target.value; load(); };
  ACT.print = () => printHtml(html_);
  ACT.togglelock = async () => { if (r.locked && !confirm('Unlock this notice for editing? The change is recorded in the activity log.')) return; try { await post(`/api/sm/${id}/lock`, { locked: !r.locked }); toast(r.locked ? 'Notice unlocked' : 'Notice locked'); route(); } catch (e) { toast(e.message, true); } };
  ACT.saveref = async b => { b.disabled = true; try { await put(`/api/sm/${id}/reference`, { platform_ref: $('#v_ref').value }); toast(r.locked ? 'Platform reference number saved' : 'Platform reference number saved - the notice is now locked for editing'); if (!r.locked && $('#v_ref').value.trim()) route(); } catch (e) { toast(e.message, true); } b.disabled = false; };
}

async function pgSmNotesheet(q) {
  const day = q.date || localDate(), n = await api('/api/sm-notesheet?date=' + day);
  const st = [['DRAFT', 'Draft'], ['PUT_UP', 'Put up to SP'], ['APPROVED', 'Approved by SP'], ['REJECTED', 'Not approved']];
  $('#main').innerHTML = `<h2>Notesheet - social media notices</h2><div class="card"><div class="row"><div><label>Date</label><input type="date" id="nd" value="${day}"></div><button data-act="load">Load</button><button class="primary" data-act="print">Print notesheet (A4 portrait)</button>
    <div style="margin-left:auto"><label>SP approval status</label><select id="ns_st">${opts(st, n.status)}</select></div><div class="grow"><label>Remark</label><input id="ns_rm" value="${esc(n.remark)}" style="width:100%"></div><button data-act="savest">Save status</button></div>
    <div class="muted small">Lists the Section 94 BNSS notices issued to social media platforms on the selected date, platform-wise and notice-wise. The layout is editable in Administration &gt; Print Templates.</div></div>
    <div class="docview" id="nsdoc">${n.html}</div>`;
  ACT.load = () => location.hash = hashLink('smnotesheet', { date: $('#nd').value });
  ACT.print = () => printHtml(n.html);
  ACT.savest = async () => { await post('/api/sm-notesheet/status', { date: day, status: $('#ns_st').value, remark: $('#ns_rm').value }); toast('Notesheet status saved'); };
}

boot();
