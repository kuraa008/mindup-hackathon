/* Настройка «Главная страница: показывать / скрыть» для EduLens.
 *
 * По умолчанию сайт открывается с главной, как раньше. Если в «Настройках» выбрать «Скрыть»,
 * пункт «Главная» пропадает из меню, а адрес главной (#/, логотип, пустой адрес) сразу ведёт в «Мои темы».
 * Выбор хранится в этом браузере (localStorage «edulens.home»), кнопка «Как было» возвращает главную.
 */
(function () {
  'use strict';
  var KEY = 'edulens.home';
  var START = '#/topics';             // куда открывать сайт без главной
  var on = true;
  try { on = localStorage.getItem(KEY) !== 'off'; } catch (e) { /* приватный режим */ }

  function isHome() { var h = location.hash; return h === '' || h === '#' || h === '#/'; }

  // файл подключён в <head>: меняем адрес до того, как сайт нарисует первую страницу
  if (!on) {
    document.documentElement.classList.add('no-home');
    if (isHome()) location.replace(START);
  }

  function fixPill() {                // как setNav в index.html: «таблетка» под текущим пунктом меню
    var nav = document.getElementById('nav'), pill = nav && nav.querySelector('.pill'), act = nav && nav.querySelector('a[aria-current="page"]');
    if (!pill || !act || !act.offsetWidth) return;
    pill.style.left = act.offsetLeft + 'px'; pill.style.width = act.offsetWidth + 'px';
    pill.style.top = act.offsetTop + 'px'; pill.style.height = act.offsetHeight + 'px';
  }

  function apply() {
    document.documentElement.classList.toggle('no-home', !on);
    if (!on && isHome()) location.replace(START);
    var opts = document.querySelectorAll('[data-set-home]');
    for (var i = 0; i < opts.length; i++) opts[i].setAttribute('aria-pressed', String((opts[i].getAttribute('data-set-home') === 'on') === on));
    requestAnimationFrame(fixPill);
  }

  function set(v) {
    on = !!v;
    try { if (on) localStorage.removeItem(KEY); else localStorage.setItem(KEY, 'off'); } catch (e) { /* ничего */ }
    apply();
  }

  function addSettings() {
    var dlg = document.getElementById('setdlg');
    if (!dlg || document.getElementById('set-home')) return;
    var sec = document.createElement('div');
    sec.className = 'set-sec';
    sec.innerHTML = '<b>Главная страница</b><div class="set-row home" id="set-home">' +
      '<button type="button" class="set-opt" data-set-home="on"><span class="hm">⌂</span>Показывать</button>' +
      '<button type="button" class="set-opt" data-set-home="off"><span class="hm off">⌂</span>Скрыть</button></div>' +
      '<small class="set-home-note">Если скрыть, сайт сразу открывает «Мои темы».</small>';
    var anchor = document.getElementById('set-note') || dlg.querySelector('.tdlg-f');
    anchor.parentNode.insertBefore(sec, anchor);
    sec.addEventListener('click', function (e) {
      var b = e.target.closest('[data-set-home]');
      if (b) set(b.getAttribute('data-set-home') === 'on');
    });
    var reset = document.getElementById('set-reset');
    if (reset) reset.addEventListener('click', function () { set(true); });

    var st = document.createElement('style');
    st.textContent = '.set-row.home{grid-template-columns:repeat(2,minmax(0,1fr))}' +
      '.set-opt .hm{display:grid;place-items:center;width:44px;height:28px;border-radius:8px;background:var(--bg);font-size:18px;line-height:1}' +
      '.set-opt .hm.off{opacity:.35;text-decoration:line-through}' +
      '.set-home-note{color:var(--muted);font-size:12px}' +
      '';
    document.head.appendChild(st);
  }

  // пункт «Главная» прячем сразу, ещё до отрисовки меню
  var early = document.createElement('style');
  early.textContent = 'html.no-home #nav a[data-nav="home"]{display:none}';
  document.head.appendChild(early);

  // во время «Краткого экскурса» (html.touring) главную не прячем: на ней шаги про план часов
  window.addEventListener('hashchange', function () {
    if (!on && isHome() && !document.documentElement.classList.contains('touring')) location.replace(START);
  });

  function start() { addSettings(); apply(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  window.EduLensHome = { set: set, get: function () { return on; } };
})();
