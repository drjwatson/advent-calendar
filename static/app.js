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
let availability = {};
let selected;
let busy = false;

const now = new Date();
const today = now.getFullYear() === 2026 && now.getMonth() === 11 ? now.getDate() : 0;
const svg = (name) => `<svg aria-hidden="true"><use href="/icons.svg#${name}"/></svg>`;
const escapeHTML = (value) => String(value).replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const dayNumber = (day) => String(day).padStart(2, '0');
const sentenceCase = (value) => value.charAt(0).toUpperCase() + value.slice(1);
function durationLabel(minutes) {
  if (minutes < 60) return `${minutes} minutes`;
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return `${hours} ${hours === 1 ? 'hour' : 'hours'}${remainder ? ` ${remainder} min` : ''}`;
}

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

function nextDay() {
  for (let day = 1; day <= 25; day++) {
    if (!days[day]?.locked) return day;
  }
  return null;
}

function renderBoard() {
  let locked = 0;
  const next = nextDay();
  for (let day = 1; day <= 25; day++) {
    const entry = days[day];
    const button = $(`#day-${day}`);
    const isLocked = Boolean(entry?.locked);
    if (isLocked) locked++;
    const unavailable = !isLocked && day !== next;
    const state = isLocked ? 'Plan locked' : unavailable ? 'Sealed' : entry ? 'Preview ready' : 'Up next';
    button.disabled = unavailable;
    button.classList.toggle('opened', isLocked);
    button.classList.toggle('locked', isLocked);
    button.querySelector('.door-status').textContent = state;
    button.setAttribute('aria-label', unavailable ? `December ${day}, sealed until earlier plans are locked in` : `December ${day}, ${state}`);
  }
  $('#progress').value = locked;
  $('#progress-label').textContent = `${locked} / 25 plans locked in`;
  $('#sequence-note').textContent = next === null ? 'All 25 plans are locked in!' :
    `December ${next} is up next. Lock in each plan to unlock the following door.`;
}

function choices(name, legend, values, defaultValue) {
  return `<fieldset class="pick-group pick-${name}"><legend>${legend}</legend><div class="choices">
    ${values.map(([value, label, icon, palette]) => `<label class="gift-option ${palette}">
      <input type="radio" name="${name}" value="${value}" ${value === defaultValue ? 'checked' : ''}>
      <span class="gift-tag"><span class="gift-check" aria-hidden="true">✓</span>
        <span class="gift-illustration" aria-hidden="true">${svg(icon)}</span>
        <span class="gift-name">${label}</span></span></label>`).join('')}</div></fieldset>`;
}

function renderSetup() {
  content.innerHTML = `<h2 id="dialog-title" tabindex="-1">Set the scene.</h2>
    <p class="dialog-lede">Choose what fits December ${selected} to get a clue. The door stays sealed until you lock in a plan.</p>
    <form id="setup">
      ${choices('minutes', 'How much time?', [
        ['30', 'Up to 30 min', 'hourglass', 'mint'], ['60', '31–60 min', 'clock', 'peach'],
        ['120', '61–120 min', 'ornament', 'plum'],
      ], '60')}
      ${choices('budget', 'Budget', [
        ['free', 'Free', 'star', 'gold'], ['low', 'Low', 'candy', 'peach'],
        ['medium', 'Medium', 'ornament', 'mint'], ['high', 'High', 'gift', 'berry'],
      ], 'medium')}
      ${choices('energy', 'Energy', [
        ['low', 'Low', 'cocoa', 'peach'], ['medium', 'Medium', 'mitten', 'mint'],
        ['high', 'High', 'sled', 'plum'],
      ], 'medium')}
      <p class="small-note" id="match-note" role="status"></p>
      <button class="primary full-width" type="submit">✦ &nbsp; Preview activity</button>
    </form>`;
  const form = $('#setup');
  function updateMatches() {
    const {minutes, budget, energy} = Object.fromEntries(new FormData(form));
    const count = availability[minutes]?.[budget]?.[energy] ?? 0;
    form.querySelector('button[type="submit"]').disabled = count === 0;
    $('#match-note').textContent = count ? `${count} ${count === 1 ? 'card matches' : 'cards match'} your choices.` :
      'No cards match all three choices. Try changing the time, budget, or energy.';
  }
  form.addEventListener('change', updateMatches);
  updateMatches();
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    act('open', {...values, minutes: Number(values.minutes)});
  });
}

function activityTags(preview) {
  const tags = [
    ['clock', durationLabel(preview.minutes)],
    [{low: 'cocoa', medium: 'mitten', high: 'sled'}[preview.energy], `${sentenceCase(preview.energy)} energy`],
    ['star', preview.budget === 'free' ? 'Free' : `${sentenceCase(preview.budget)} budget`],
    ['gift', preview.needsSupplies ? 'Supplies needed' : 'No supplies'],
  ];
  return `<ul class="activity-tags" aria-label="Activity at a glance">${tags.map(([icon, label]) =>
    `<li>${svg(icon)}<span>${escapeHTML(label)}</span></li>`).join('')}</ul>`;
}

function missionCard(icon, name, mission) {
  return `<details class="mission-card"><summary>${svg(icon)}<span>${name}</span><span class="mission-toggle" aria-hidden="true"></span></summary>
    <p>${escapeHTML(mission)}</p></details>`;
}

function renderActivity(entry) {
  const {preview, activity, locked, rerollsLeft, hasAlternatives} = entry;
  const date = `December ${selected}`;
  const tags = activityTags(preview);
  if (!locked) {
    const noReroll = rerollsLeft === 0 || !hasAlternatives;
    content.innerHTML = `<section class="result preview">
      <div class="clue-envelope">
        <div class="clue-letter">
          <div class="wax-seal" aria-hidden="true">${svg('star')}</div>
          <h2 id="dialog-title" tabindex="-1" aria-label="Clue for ${date}: ${escapeHTML(preview.hint)}">${escapeHTML(preview.hint)}</h2>
          <time class="postmark" datetime="2026-12-${dayNumber(selected)}">${date}</time>
        </div>
      </div>
      <div class="result-body">
        ${tags}
        <p class="decision-note">Lock it in to punch out the door and reveal the plan. No rerolls after that!</p>
        <div class="actions"><button id="reroll" class="secondary" type="button" ${noReroll ? 'disabled' : ''}><span aria-hidden="true">↻</span> Reroll (${rerollsLeft} left)</button>
        <button id="lock" class="primary" type="button">${svg('star')} Lock it in</button></div>
        ${noReroll ? `<p class="small-note">${rerollsLeft ? 'No other cards match your choices.' : 'You’ve used all three rerolls.'}</p>` : ''}
      </div></section>`;
    $('#reroll').addEventListener('click', () => act('reroll', {rerollsLeft}));
    $('#lock').addEventListener('click', () => act('lock', {rerollsLeft}));
    return;
  }
  const a = activity;
  content.innerHTML = `<article class="result locked-plan">
    <header class="plan-cover">
      <div class="plan-art" aria-hidden="true">${svg('tree')}${svg('gift')}${svg('flake')}</div>
      <h2 id="dialog-title" tabindex="-1">${escapeHTML(a.title)}</h2>
      <p class="locked-note"><span aria-hidden="true">✓</span> Saved for <time datetime="2026-12-${dayNumber(selected)}">${date}</time></p>
    </header>
    <div class="result-body">
      ${tags}
      <p class="plan-story">${escapeHTML(a.description)}</p>
      <section class="supplies" aria-labelledby="supplies-title"><h3 id="supplies-title">${svg('gift')} What you’ll need</h3>
        ${a.supplies.length ? `<ul>${a.supplies.map((item) => `<li>${escapeHTML(item)}</li>`).join('')}</ul>` : '<p>Nothing but your family!</p>'}</section>
      <section class="missions" aria-labelledby="missions-title" aria-describedby="mission-rules"><h3 id="missions-title">Secret missions</h3>
        <p class="mission-rules" id="mission-rules">Read only your own mission, then close the card. Sneak your goofy tell into the activity. At the end, guess each other’s missions before revealing them.</p>
        <div class="mission-pair">${missionCard('mitten', 'For Mom &amp; Dad', a.parent)}${missionCard('candy', 'For Callie', a.child)}</div>
      </section>
    </div></article>`;
}

function showDay(day) {
  if (busy || (!days[day]?.locked && day !== nextDay())) return;
  selected = day;
  error.hidden = true;
  if (days[day]) renderActivity(days[day]);
  else renderSetup();
  dialog.showModal();
  close.focus({preventScroll: true});
}

async function punchOut(day) {
  const stage = document.createElement('div');
  const door = $(`#day-${day}`);
  stage.className = `punch-stage ${themes[(day - 1) % themes.length]}`;
  if (day === 25) stage.classList.add('gold', 'punch-finale');
  stage.setAttribute('aria-hidden', 'true');
  stage.innerHTML = `<div class="punch-board"><div class="punch-well"></div>
    <div class="punch-flap"><div class="punch-back"></div></div></div>`;
  const boardFace = stage.querySelector('.punch-board');
  const well = stage.querySelector('.punch-well');
  const flap = stage.querySelector('.punch-flap');
  well.append(door.querySelector('.door-inside').cloneNode(true));
  const print = door.querySelector('.door-paper').cloneNode(true);
  flap.append(print);
  dialog.scrollTop = 0;
  $('.dialog-inner').append(stage);
  const duration = 1400;
  const play = (element, frames) => element.animate(frames, {duration, fill: 'forwards'}).finished;
  try {
    // The bottom gives first; the top edge hinges inward until the last tabs tear.
    const animations = [
      play(boardFace, [
        {transform: 'none'}, {transform: 'translateY(3px) scale(.985)', offset: .24},
        {transform: 'translateY(-2px) scale(1.008)', offset: .36},
        {transform: 'none', offset: .52}, {transform: 'none'},
      ]),
      play(flap, [
        {transform: 'none', opacity: 1, easing: 'ease-in'},
        {transform: 'translateZ(-4px) rotateX(-12deg) skewX(-2deg)', opacity: 1, offset: .23},
        {transform: 'translateZ(-5px) rotateX(-69deg) rotateZ(-3deg)', opacity: 1, offset: .39, easing: 'ease-out'},
        {transform: 'translate3d(-4px, 15px, -20px) rotateX(-102deg) rotateZ(-8deg)', opacity: 1, offset: .55, easing: 'ease-in'},
        {transform: 'translate3d(-23px, 150px, -100px) rotateX(-153deg) rotateZ(-21deg)', opacity: 0, offset: .92},
        {transform: 'translate3d(-23px, 150px, -100px) rotateX(-153deg) rotateZ(-21deg)', opacity: 0},
      ]),
      play(print, [
        {filter: 'brightness(1)'}, {filter: 'brightness(.75)', offset: .25},
        {filter: 'brightness(.88)', offset: .43}, {filter: 'brightness(.62)'},
      ]),
    ];
    // Small fibers break loose from the side and bottom perforations, not from the center.
    for (const [x, y, dx, dy] of [[6, 52, -16, 20], [5, 76, -20, 27], [21, 95, -9, 26],
      [42, 95, -5, 36], [74, 95, 14, 32], [92, 82, 17, 23], [94, 55, 14, 24], [24, 5, -8, 17]]) {
      const fiber = document.createElement('i');
      fiber.className = 'punch-fiber';
      fiber.style.left = `${x}%`;
      fiber.style.top = `${y}%`;
      boardFace.append(fiber);
      const snap = y < 12 ? .52 : .31 + (100 - y) / 600;
      animations.push(play(fiber, [
        {opacity: 0, transform: 'none'}, {opacity: 0, transform: 'none', offset: snap},
        {opacity: 1, transform: 'translateY(-3px) rotate(24deg)', offset: snap + .04, easing: 'ease-in'},
        {opacity: 0, transform: `translate(${dx}px, ${dy}px) rotate(${dx * 8}deg)`, offset: .88},
        {opacity: 0, transform: `translate(${dx}px, ${dy}px) rotate(${dx * 8}deg)`},
      ]));
    }
    await Promise.allSettled(animations);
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
    if (action === 'lock' && entry.locked && !reducedMotion.matches) await punchOut(day);
    renderBoard();
    renderActivity(entry);
    if (!reducedMotion.matches) {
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
    [days, availability] = await Promise.all([api('/api/days'), api('/api/availability')]);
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