'use strict';

const $ = (selector) => document.querySelector(selector);
const board = $('#doors');
const dialog = $('#day-dialog');
const content = $('#dialog-body');
const error = $('#dialog-error');
const close = $('.close');
const icons = ['tree', 'gift', 'mitten', 'flake', 'cocoa', 'candy', 'ornament', 'star'];
const themes = ['pine', 'berry', 'peach', 'gold', 'mint', 'plum'];
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
let days = {};
let selected;
let busy = false;

const now = new Date();
const today = now.getFullYear() === 2026 && now.getMonth() === 11 ? now.getDate() : 0;
const svg = (name) => `<svg aria-hidden="true"><use href="/icons.svg#${name}"/></svg>`;
const escapeHTML = (value) => String(value).replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const dayNumber = (day) => String(day).padStart(2, '0');

async function api(path, body) {
  const options = body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {};
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error('Could not reach the calendar. Check that it’s running and try again.');
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Something went wrong. Please try again.');
  return data;
}

function makeBoard() {
  for (let day = 1; day <= 25; day++) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `door ${day === 25 ? 'finale gold' : themes[(day - 1) % themes.length]}`;
    button.id = `day-${day}`;
    if (day === today) button.setAttribute('aria-current', 'date');
    button.innerHTML = `<span class="door-inside" aria-hidden="true">${svg(day === 25 ? 'gift' : 'star')}</span>
      <span class="door-paper" aria-hidden="true"><span class="door-number">${dayNumber(day)}</span>
      <span class="door-art">${svg(day === 25 ? 'gift' : icons[(day - 1) % icons.length])}</span>
      <span class="door-star">✦</span></span><span class="door-status" aria-hidden="true"></span>`;
    button.addEventListener('click', () => showDay(day));
    board.append(button);
  }
}

function renderBoard() {
  let locked = 0;
  for (let day = 1; day <= 25; day++) {
    const entry = days[day];
    const button = $(`#day-${day}`);
    if (entry?.locked) locked++;
    const state = entry?.locked ? 'Plan locked' : entry ? 'Opened' : day === today ? 'Today' : day === 25 ? 'Christmas Day' : '';
    button.classList.toggle('opened', Boolean(entry));
    button.classList.toggle('locked', Boolean(entry?.locked));
    button.querySelector('.door-status').textContent = state;
    button.setAttribute('aria-label', `December ${day}${state ? `, ${state}` : ', unopened'}`);
  }
  $('#progress').value = locked;
  $('#progress-label').textContent = `${locked} / 25 plans locked in`;
}

function choices(name, legend, values, defaultValue) {
  return `<fieldset><legend>${legend}</legend><div class="choices">
    ${values.map(([value, label]) => `<label><input type="radio" name="${name}" value="${value}" ${value === defaultValue ? 'checked' : ''}>
      <span>${label}</span></label>`).join('')}</div></fieldset>`;
}

function renderSetup() {
  $('#door-tag').textContent = `✦  DECEMBER ${dayNumber(selected)}  /  SEALED`;
  content.innerHTML = `<h2 id="dialog-title" tabindex="-1">Set the scene.</h2>
    <p class="dialog-lede">Choose what fits your day, then punch out the door for a surprise.</p>
    <form id="setup">
      ${choices('minutes', 'How much time?', [['30', '30 minutes'], ['60', '1 hour']], '60')}
      ${choices('budget', 'Budget limit', [['free', 'Free'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']], 'medium')}
      ${choices('energy', 'Energy limit', [['low', 'Low'], ['medium', 'Medium'], ['high', 'High']], 'high')}
      <p class="small-note">These are maximums. A quicker, cheaper, or calmer activity can still be picked.</p>
      <button class="primary punch" type="submit">✦ &nbsp; Punch out the door</button>
    </form>`;
  $('#setup').addEventListener('submit', (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    act('open', {...values, minutes: Number(values.minutes)});
  });
}

function renderActivity(entry) {
  const a = entry.activity;
  $('#door-tag').textContent = `✦  DECEMBER ${dayNumber(selected)}  /  ${entry.locked ? 'PLAN LOCKED' : 'DOOR OPEN'}`;
  const noReroll = entry.rerollsLeft === 0 || !entry.hasAlternatives;
  content.innerHTML = `<section class="preview" aria-label="Activity preview"><p class="eyebrow">THE WINTER CLUE</p>
      <p class="clue">${escapeHTML(a.hint)}</p><ul class="chips">
        <li>${a.minutes} min</li><li>${escapeHTML(a.energy)} energy</li><li>${escapeHTML(a.budget)}${a.budget === 'free' ? '' : ' budget'}</li>
        <li>${a.supplies.length ? 'Supplies needed' : 'No supplies'}</li>
      </ul></section>
    <h2 id="dialog-title" tabindex="-1">${escapeHTML(a.title)}</h2>
    <p class="dialog-lede">${escapeHTML(a.description)}</p>
    <section class="supplies" aria-labelledby="supplies-title"><h3 id="supplies-title">What you’ll need</h3>
      ${a.supplies.length ? `<ul>${a.supplies.map((item) => `<li>${escapeHTML(item)}</li>`).join('')}</ul>` : '<p>Nothing but your family!</p>'}</section>
    <div class="missions"><h3>Secret missions <span>NO PEEKING!</span></h3>
      <details><summary>For Mom &amp; Dad</summary><p>${escapeHTML(a.parent)}</p></details>
      <details><summary>For Callie</summary><p>${escapeHTML(a.child)}</p></details>
    </div>
    ${entry.locked ? `<p class="locked-note">✦ &nbsp; It’s official! This plan is saved for December ${selected}.</p>` :
      `<div class="actions"><button id="reroll" class="secondary" type="button" ${noReroll ? 'disabled' : ''}>↻ &nbsp; Reroll (${entry.rerollsLeft} left)</button>
      <button id="lock" class="primary" type="button">✓ &nbsp; Lock it in</button></div>
      <p class="small-note">${noReroll && entry.rerollsLeft ? 'No other activities fit these limits.' : 'Locking makes this your final plan for the day.'}</p>`}`;
  $('#reroll')?.addEventListener('click', () => act('reroll', {activityId: a.id}));
  $('#lock')?.addEventListener('click', () => act('lock', {activityId: a.id}));
}

function showDay(day) {
  if (busy) return;
  selected = day;
  error.hidden = true;
  if (days[day]) renderActivity(days[day]);
  else renderSetup();
  dialog.showModal();
  close.focus({preventScroll: true});
}

async function punchOut(day) {
  const stage = document.createElement('div');
  stage.className = 'punch-stage';
  stage.setAttribute('aria-hidden', 'true');
  const art = $(`#day-${day}`).cloneNode(true);
  art.removeAttribute('id');
  art.removeAttribute('aria-current');
  art.disabled = true;
  art.tabIndex = -1;
  stage.append(art);
  const flash = document.createElement('span');
  flash.className = 'punch-flash';
  flash.textContent = '✧ ✦ ✧';
  stage.append(flash);
  $('.dialog-inner').append(stage);
  try {
    await Promise.all([
      art.querySelector('.door-paper').animate([
        {transform: 'none', opacity: 1},
        {transform: 'scale(.88) rotate(-7deg)', opacity: 1, offset: .28},
        {transform: 'translate(-55%, 50%) scale(.46) rotate(-33deg)', opacity: 0},
      ], {duration: 470, easing: 'ease-in-out', fill: 'forwards'}).finished,
      flash.animate([{transform: 'scale(.25)', opacity: 0}, {transform: 'scale(1.25)', opacity: 1, offset: .62},
        {transform: 'scale(1.6)', opacity: 0}], {duration: 470}).finished,
    ]);
  } finally {
    stage.remove();
  }
}

async function act(action, body) {
  if (busy) return;
  const day = selected;
  busy = true;
  error.hidden = true;
  const controls = [...dialog.querySelectorAll('button:not(:disabled), input:not(:disabled)')];
  controls.forEach((control) => { control.disabled = true; });
  dialog.setAttribute('aria-busy', 'true');
  try {
    const entry = await api(`/api/days/${day}/${action}`, body);
    days[day] = entry;
    if (action === 'open' && !reducedMotion.matches) await punchOut(day);
    renderBoard();
    renderActivity(entry);
    if (action !== 'lock' && !reducedMotion.matches) {
      content.animate([{opacity: 0, transform: 'translateY(12px)'}, {opacity: 1, transform: 'translateY(0)'}],
        {duration: 340, easing: 'ease-out'});
    }
    $('#dialog-title').focus({preventScroll: true});
    dialog.scrollTop = 0;
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
    error.scrollIntoView({block: 'nearest'});
    if (problem.message.includes('another tab')) {
      try { days = await api('/api/days'); renderBoard(); } catch { /* Keep the current view if offline. */ }
    }
  } finally {
    controls.forEach((control) => { control.disabled = false; });
    dialog.removeAttribute('aria-busy');
    busy = false;
  }
}

async function load() {
  const status = $('#load-status');
  $('#retry').hidden = true;
  status.textContent = 'Loading the calendar…';
  try {
    days = await api('/api/days');
    makeBoard();
    renderBoard();
    status.hidden = true;
  } catch (problem) {
    status.textContent = problem.message;
    $('#retry').hidden = false;
  }
}

close.addEventListener('click', () => { if (!busy) dialog.close(); });
dialog.addEventListener('cancel', (event) => { if (busy) event.preventDefault(); });
dialog.addEventListener('click', (event) => { if (event.target === dialog && !busy) dialog.close(); });
dialog.addEventListener('close', () => $(`#day-${selected}`)?.focus({preventScroll: true}));
$('#retry').addEventListener('click', load);
for (let n = 0; n < 24; n++) $('.snow').append(document.createElement('i'));
load();