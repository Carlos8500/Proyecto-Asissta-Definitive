/* ==========================================================================
   Asissta — Controlador Global de 5 Temas de Color y Accesibilidad (WCAG)
   Funciona en login, registro, recuperar, panel de empleado y panel de dueño.
   Sincroniza con localStorage (instantáneo) y PostgreSQL (/api/preferencias).
   ========================================================================== */
(function () {
  const STORAGE_KEY = 'asissta_ui_prefs_v1';

  const THEMES = [
    { id: 'asissta',   name: 'Azul Asissta', desc: 'Luminoso y corporativo', swatch1: '#0057d9', swatch2: '#00b4d8', bg: '#f4f7fb' },
    { id: 'oscuro',    name: 'Modo Oscuro',  desc: 'Descanso visual nocturno', swatch1: '#38bdf8', swatch2: '#14b8a6', bg: '#0b1120' },
    { id: 'terracota', name: 'Terracota',    desc: 'Cálido estilo cocina',    swatch1: '#b8430b', swatch2: '#d97706', bg: '#fbf8f4' },
    { id: 'esmeralda', name: 'Esmeralda',    desc: 'Fresco y natural',        swatch1: '#047857', swatch2: '#0d9488', bg: '#f2faf6' },
    { id: 'violeta',   name: 'Amatista',     desc: 'Elegante y moderno',      swatch1: '#6d28d9', swatch2: '#9333ea', bg: '#f7f5fc' }
  ];

  const DEFAULT_PREFS = {
    tema_color: 'asissta',
    accesibilidad: {
      font_scale: 'normal',
      high_contrast: false,
      reduce_motion: false,
      dyslexia_font: false,
      focus_highlight: false
    }
  };

  function normalizePrefs(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const validIds = THEMES.map(t => t.id);
    const tema = validIds.includes(src.tema_color) ? src.tema_color : 'asissta';
    const a = src.accesibilidad && typeof src.accesibilidad === 'object' ? src.accesibilidad : {};
    const scale = ['normal', 'grande', 'muy_grande'].includes(a.font_scale) ? a.font_scale : 'normal';
    return {
      tema_color: tema,
      accesibilidad: {
        font_scale: scale,
        high_contrast: Boolean(a.high_contrast),
        reduce_motion: Boolean(a.reduce_motion),
        dyslexia_font: Boolean(a.dyslexia_font),
        focus_highlight: Boolean(a.focus_highlight)
      }
    };
  }

  function loadLocalPrefs() {
    try {
      const txt = localStorage.getItem(STORAGE_KEY);
      return txt ? normalizePrefs(JSON.parse(txt)) : normalizePrefs(DEFAULT_PREFS);
    } catch (e) {
      return normalizePrefs(DEFAULT_PREFS);
    }
  }

  function saveLocalPrefs(prefs) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch (e) {}
  }

  let currentPrefs = loadLocalPrefs();
  let saveTimer = null;
  let lastFocusedBeforeDrawer = null;

  function applyPrefsToDOM(prefs) {
    currentPrefs = normalizePrefs(prefs);
    const root = document.documentElement;
    root.setAttribute('data-theme', currentPrefs.tema_color);
    root.classList.toggle('dark', currentPrefs.tema_color === 'oscuro');

    const a = currentPrefs.accesibilidad;
    root.classList.toggle('a11y-font-grande', a.font_scale === 'grande');
    root.classList.toggle('a11y-font-muy_grande', a.font_scale === 'muy_grande');
    root.classList.toggle('a11y-high-contrast', a.high_contrast);
    root.classList.toggle('a11y-reduce-motion', a.reduce_motion);
    root.classList.toggle('a11y-dyslexia', a.dyslexia_font);
    root.classList.toggle('a11y-focus-highlight', a.focus_highlight);

    saveLocalPrefs(currentPrefs);
    syncDrawerUI();
  }

  // Aplicación inmediata antes del primer pintado para evitar parpadeo de color
  applyPrefsToDOM(currentPrefs);

  function announce(message) {
    const live = document.getElementById('asissta-live-region');
    if (!live || !message) return;
    live.textContent = '';
    setTimeout(() => { live.textContent = message; }, 30);
  }

  function persistToBackend() {
    if (!document.body || document.body.dataset.auth !== 'true') return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(async () => {
      try {
        await fetch('/api/preferencias', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(currentPrefs)
        });
      } catch (e) {}
    }, 180);
  }

  async function syncFromBackend() {
    if (!document.body || document.body.dataset.auth !== 'true') return;
    try {
      const res = await fetch('/api/preferencias');
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.tema_color) {
        applyPrefsToDOM(data);
      }
    } catch (e) {}
  }

  function syncDrawerUI() {
    const drawer = document.getElementById('asissta-prefs-drawer');
    if (!drawer) return;

    drawer.querySelectorAll('[data-select-theme]').forEach(btn => {
      const active = btn.dataset.selectTheme === currentPrefs.tema_color;
      btn.setAttribute('aria-checked', active ? 'true' : 'false');
      btn.classList.toggle('ring-2', active);
      btn.classList.toggle('ring-primary', active);
      btn.classList.toggle('bg-primary-fixed', active);
      btn.classList.toggle('bg-surface-container-low', !active);
      const check = btn.querySelector('.theme-check');
      if (check) check.classList.toggle('opacity-0', !active);
    });

    drawer.querySelectorAll('[data-font-scale]').forEach(btn => {
      const active = btn.dataset.fontScale === currentPrefs.accesibilidad.font_scale;
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      btn.classList.toggle('bg-primary', active);
      btn.classList.toggle('text-on-primary', active);
      btn.classList.toggle('bg-surface-container-low', !active);
      btn.classList.toggle('text-on-surface', !active);
    });

    const mapChk = {
      'a11y-high-contrast': currentPrefs.accesibilidad.high_contrast,
      'a11y-reduce-motion': currentPrefs.accesibilidad.reduce_motion,
      'a11y-dyslexia-font': currentPrefs.accesibilidad.dyslexia_font,
      'a11y-focus-highlight': currentPrefs.accesibilidad.focus_highlight
    };
    Object.keys(mapChk).forEach(id => {
      const el = document.getElementById(id);
      if (el) el.checked = Boolean(mapChk[id]);
    });
  }

  function openDrawer(mode) {
    const backdrop = document.getElementById('asissta-prefs-backdrop');
    const triggerTema = document.getElementById('btn-floating-tema');
    const triggerA11y = document.getElementById('btn-floating-accesibilidad');
    if (!backdrop) return;
    const viewMode = (mode === 'tema' || mode === 'accesibilidad') ? mode : 'all';

    const secTema = document.getElementById('prefs-section-tema');
    const secA11y = document.getElementById('prefs-section-accesibilidad');
    const titleEl = document.getElementById('asissta-prefs-title');
    const subtitleEl = document.getElementById('asissta-prefs-subtitle');
    const iconEl = document.getElementById('asissta-prefs-icon');

    if (secTema) secTema.classList.toggle('hidden', viewMode === 'accesibilidad');
    if (secA11y) {
      secA11y.classList.toggle('hidden', viewMode === 'tema');
      secA11y.classList.toggle('pt-4', viewMode === 'all');
      secA11y.classList.toggle('border-t', viewMode === 'all');
    }
    if (titleEl) {
      titleEl.textContent = viewMode === 'tema'
        ? 'Tema de color'
        : (viewMode === 'accesibilidad' ? 'Accesibilidad' : 'Tema y accesibilidad');
    }
    if (subtitleEl) {
      subtitleEl.textContent = viewMode === 'tema'
        ? 'Elige entre 5 paletas de color para todo el sistema'
        : (viewMode === 'accesibilidad'
          ? 'Personaliza lectura, contraste, animaciones y foco'
          : 'Personaliza el color y lectura en todo el sistema');
    }
    if (iconEl) {
      iconEl.textContent = viewMode === 'tema' ? 'palette' : 'accessibility_new';
    }

    lastFocusedBeforeDrawer = document.activeElement;
    syncDrawerUI();
    backdrop.classList.remove('hidden');
    backdrop.classList.add('flex');
    if (triggerTema) triggerTema.setAttribute('aria-expanded', viewMode === 'tema' ? 'true' : 'false');
    if (triggerA11y) triggerA11y.setAttribute('aria-expanded', viewMode === 'accesibilidad' ? 'true' : 'false');
    const closeBtn = document.getElementById('btn-close-asissta-prefs');
    if (closeBtn) closeBtn.focus();
    announce(viewMode === 'tema' ? 'Panel de tema de color abierto' : (viewMode === 'accesibilidad' ? 'Panel de accesibilidad abierto' : 'Panel de tema de color y accesibilidad abierto'));
  }

  function closeDrawer() {
    const backdrop = document.getElementById('asissta-prefs-backdrop');
    const triggerTema = document.getElementById('btn-floating-tema');
    const triggerA11y = document.getElementById('btn-floating-accesibilidad');
    if (!backdrop || backdrop.classList.contains('hidden')) return;
    backdrop.classList.add('hidden');
    backdrop.classList.remove('flex');
    if (triggerTema) triggerTema.setAttribute('aria-expanded', 'false');
    if (triggerA11y) triggerA11y.setAttribute('aria-expanded', 'false');
    if (lastFocusedBeforeDrawer && typeof lastFocusedBeforeDrawer.focus === 'function') {
      lastFocusedBeforeDrawer.focus();
    }
    announce('Panel de tema y accesibilidad cerrado');
  }

  function mountAccessibilityInfra() {
    // 1. Enlace "Saltar al contenido principal"
    const mainEl = document.querySelector('main');
    if (mainEl) {
      if (!mainEl.id) mainEl.id = 'main-content';
      if (!mainEl.hasAttribute('tabindex')) mainEl.setAttribute('tabindex', '-1');
      if (!document.querySelector('.asissta-skip-link')) {
        const skip = document.createElement('a');
        skip.href = '#' + mainEl.id;
        skip.className = 'asissta-skip-link';
        skip.textContent = 'Saltar al contenido principal';
        document.body.insertBefore(skip, document.body.firstChild);
      }
    }

    // 2. Región ARIA live para anuncios a lectores de pantalla
    if (!document.getElementById('asissta-live-region')) {
      const live = document.createElement('div');
      live.id = 'asissta-live-region';
      live.className = 'asissta-sr-only';
      live.setAttribute('role', 'status');
      live.setAttribute('aria-live', 'polite');
      live.setAttribute('aria-atomic', 'true');
      document.body.appendChild(live);
    }

    // 3. En pantallas autenticadas se usan los 2 botones del menú de perfil (Tema y Accesibilidad).
    //    En pantallas públicas (login, registro, recuperar) se muestran 2 botones flotantes separados: Tema y Accesibilidad.
    const isAuthPage = document.body && document.body.dataset.auth === 'true';
    const btnMenuTema = document.getElementById('btn-user-menu-tema');
    const btnMenuA11y = document.getElementById('btn-user-menu-accesibilidad');
    if (btnMenuTema && !btnMenuTema.dataset.prefsBound) {
      btnMenuTema.dataset.prefsBound = 'true';
      btnMenuTema.addEventListener('click', () => openDrawer('tema'));
    }
    if (btnMenuA11y && !btnMenuA11y.dataset.prefsBound) {
      btnMenuA11y.dataset.prefsBound = 'true';
      btnMenuA11y.addEventListener('click', () => openDrawer('accesibilidad'));
    }

    if (!isAuthPage && !document.getElementById('asissta-floating-prefs')) {
      const bar = document.createElement('div');
      bar.id = 'asissta-floating-prefs';
      bar.className = 'fixed top-3 right-3 sm:top-4 sm:right-4 z-40 inline-flex items-center gap-2';

      const btnTema = document.createElement('button');
      btnTema.id = 'btn-floating-tema';
      btnTema.type = 'button';
      btnTema.setAttribute('aria-label', 'Tema de color');
      btnTema.setAttribute('aria-haspopup', 'dialog');
      btnTema.setAttribute('aria-expanded', 'false');
      btnTema.setAttribute('aria-controls', 'asissta-prefs-drawer');
      btnTema.title = 'Tema de color';
      btnTema.className = 'min-h-[44px] px-3.5 rounded-full bg-surface-container-lowest/95 hover:bg-surface-container-low border border-outline-variant text-on-surface shadow-md inline-flex items-center justify-center gap-1.5 font-label-md text-label-md transition-colors cursor-pointer backdrop-blur-md';
      btnTema.innerHTML = '<span class="material-symbols-outlined text-[20px] text-primary" aria-hidden="true">palette</span><span class="hidden sm:inline">Tema</span>';
      btnTema.addEventListener('click', () => openDrawer('tema'));

      const btnA11y = document.createElement('button');
      btnA11y.id = 'btn-floating-accesibilidad';
      btnA11y.type = 'button';
      btnA11y.setAttribute('aria-label', 'Accesibilidad');
      btnA11y.setAttribute('aria-haspopup', 'dialog');
      btnA11y.setAttribute('aria-expanded', 'false');
      btnA11y.setAttribute('aria-controls', 'asissta-prefs-drawer');
      btnA11y.title = 'Accesibilidad';
      btnA11y.className = 'min-h-[44px] px-3.5 rounded-full bg-surface-container-lowest/95 hover:bg-surface-container-low border border-outline-variant text-on-surface shadow-md inline-flex items-center justify-center gap-1.5 font-label-md text-label-md transition-colors cursor-pointer backdrop-blur-md';
      btnA11y.innerHTML = '<span class="material-symbols-outlined text-[20px] text-primary" aria-hidden="true">accessibility_new</span><span class="hidden sm:inline">Accesibilidad</span>';
      btnA11y.addEventListener('click', () => openDrawer('accesibilidad'));

      bar.appendChild(btnTema);
      bar.appendChild(btnA11y);
      document.body.appendChild(bar);
    }

    // 4. Panel deslizable de Temas (5 opciones) y Accesibilidad
    if (!document.getElementById('asissta-prefs-backdrop')) {
      const themeCardsHtml = THEMES.map(t => `
        <button type="button" role="radio" aria-checked="false" data-select-theme="${t.id}"
          class="w-full min-h-[54px] p-2.5 rounded-xl border border-outline-variant/80 bg-surface-container-low hover:bg-surface-container text-left flex items-center justify-between gap-3 transition-all cursor-pointer">
          <div class="flex items-center gap-3 min-w-0">
            <span class="w-9 h-9 rounded-xl border border-outline-variant/70 flex items-center justify-center shrink-0 overflow-hidden shadow-xs" style="background:${t.bg}" aria-hidden="true">
              <span class="w-4 h-4 rounded-full -mr-1.5" style="background:${t.swatch1}"></span>
              <span class="w-4 h-4 rounded-full border border-white/70" style="background:${t.swatch2}"></span>
            </span>
            <div class="min-w-0">
              <span class="block font-label-lg text-label-lg text-on-surface truncate">${t.name}</span>
              <span class="block font-body-sm text-body-sm text-on-surface-variant truncate">${t.desc}</span>
            </div>
          </div>
          <span class="theme-check material-symbols-outlined text-[20px] text-primary opacity-0 transition-opacity shrink-0" aria-hidden="true">check_circle</span>
        </button>
      `).join('');

      const wrapper = document.createElement('div');
      wrapper.id = 'asissta-prefs-backdrop';
      wrapper.className = 'fixed inset-0 z-[70] hidden items-end sm:items-center justify-end bg-black/45 backdrop-blur-xs p-0 sm:p-4';
      wrapper.innerHTML = `
        <div id="asissta-prefs-drawer" role="dialog" aria-modal="true" aria-labelledby="asissta-prefs-title"
          class="bg-surface-container-lowest text-on-surface border border-outline-variant w-full sm:max-w-md max-h-[90dvh] rounded-t-2xl sm:rounded-2xl shadow-2xl flex flex-col overflow-hidden asissta-animate-in">
          <div class="px-5 py-4 border-b border-outline-variant flex items-center justify-between gap-3 shrink-0">
            <div class="flex items-center gap-2.5">
              <div class="w-9 h-9 rounded-xl bg-primary-fixed text-primary flex items-center justify-center shrink-0">
                <span id="asissta-prefs-icon" class="material-symbols-outlined text-[20px]" aria-hidden="true">accessibility_new</span>
              </div>
              <div>
                <h2 id="asissta-prefs-title" class="font-title-md text-title-md text-on-surface">Tema y accesibilidad</h2>
                <p id="asissta-prefs-subtitle" class="font-body-sm text-body-sm text-on-surface-variant">Personaliza el color y lectura en todo el sistema</p>
              </div>
            </div>
            <button id="btn-close-asissta-prefs" type="button" aria-label="Cerrar panel de preferencias"
              class="w-10 h-10 rounded-xl hover:bg-surface-container-low text-on-surface-variant hover:text-on-surface inline-flex items-center justify-center transition-colors cursor-pointer">
              <span class="material-symbols-outlined text-[22px]" aria-hidden="true">close</span>
            </button>
          </div>

          <div class="flex-1 overflow-y-auto p-5 flex flex-col gap-5">
            <section id="prefs-section-tema" aria-labelledby="prefs-theme-heading" class="flex flex-col gap-2.5">
              <div class="flex items-center justify-between">
                <h3 id="prefs-theme-heading" class="font-label-lg text-label-lg text-on-surface inline-flex items-center gap-1.5">
                  <span class="material-symbols-outlined text-[18px] text-primary" aria-hidden="true">palette</span>
                  <span>Tema de color (5 opciones)</span>
                </h3>
              </div>
              <div role="radiogroup" aria-labelledby="prefs-theme-heading" class="flex flex-col gap-2">
                ${themeCardsHtml}
              </div>
            </section>

            <section id="prefs-section-accesibilidad" aria-labelledby="prefs-a11y-heading" class="flex flex-col gap-3 pt-4 border-t border-outline-variant">
              <h3 id="prefs-a11y-heading" class="font-label-lg text-label-lg text-on-surface inline-flex items-center gap-1.5">
                <span class="material-symbols-outlined text-[18px] text-primary" aria-hidden="true">visibility</span>
                <span>Opciones de accesibilidad</span>
              </h3>

              <div class="flex flex-col gap-1.5">
                <span class="font-label-md text-label-md text-on-surface-variant">Tamaño de texto</span>
                <div class="grid grid-cols-3 gap-2" role="group" aria-label="Tamaño de texto">
                  <button type="button" data-font-scale="normal" class="min-h-[42px] px-2 rounded-xl border border-outline-variant font-label-md text-label-md transition-colors cursor-pointer">Normal</button>
                  <button type="button" data-font-scale="grande" class="min-h-[42px] px-2 rounded-xl border border-outline-variant font-label-md text-label-md transition-colors cursor-pointer">Grande</button>
                  <button type="button" data-font-scale="muy_grande" class="min-h-[42px] px-2 rounded-xl border border-outline-variant font-label-md text-label-md transition-colors cursor-pointer">Muy grande</button>
                </div>
              </div>

              <label class="min-h-[50px] py-1 flex items-center justify-between gap-3 cursor-pointer">
                <div>
                  <span class="block font-label-lg text-label-lg text-on-surface">Alto contraste</span>
                  <span class="block font-body-sm text-body-sm text-on-surface-variant">Bordes reforzados y contraste máximo de lectura.</span>
                </div>
                <input id="a11y-high-contrast" type="checkbox" class="asissta-switch">
              </label>

              <label class="min-h-[50px] py-1 flex items-center justify-between gap-3 cursor-pointer">
                <div>
                  <span class="block font-label-lg text-label-lg text-on-surface">Lectura fácil (espaciado amplio)</span>
                  <span class="block font-body-sm text-body-sm text-on-surface-variant">Aumenta espacio entre letras, palabras y líneas.</span>
                </div>
                <input id="a11y-dyslexia-font" type="checkbox" class="asissta-switch">
              </label>

              <label class="min-h-[50px] py-1 flex items-center justify-between gap-3 cursor-pointer">
                <div>
                  <span class="block font-label-lg text-label-lg text-on-surface">Reducir animaciones</span>
                  <span class="block font-body-sm text-body-sm text-on-surface-variant">Desactiva transiciones y efectos de movimiento.</span>
                </div>
                <input id="a11y-reduce-motion" type="checkbox" class="asissta-switch">
              </label>

              <label class="min-h-[50px] py-1 flex items-center justify-between gap-3 cursor-pointer">
                <div>
                  <span class="block font-label-lg text-label-lg text-on-surface">Resaltar foco de teclado</span>
                  <span class="block font-body-sm text-body-sm text-on-surface-variant">Borde visible al navegar con Tab y teclado.</span>
                </div>
                <input id="a11y-focus-highlight" type="checkbox" class="asissta-switch">
              </label>
            </section>
          </div>

          <div class="px-5 py-3.5 border-t border-outline-variant bg-surface-container-low flex items-center justify-between gap-3 shrink-0">
            <button id="btn-reset-asissta-prefs" type="button"
              class="min-h-[42px] px-3.5 rounded-xl bg-surface-container-lowest border border-outline-variant hover:bg-surface-container text-on-surface font-label-md text-label-md inline-flex items-center gap-1.5 transition-colors cursor-pointer">
              <span class="material-symbols-outlined text-[18px]" aria-hidden="true">restart_alt</span>
              <span>Restablecer</span>
            </button>
            <button id="btn-done-asissta-prefs" type="button"
              class="asissta-btn-gradient min-h-[42px] px-5 rounded-xl font-label-lg text-label-lg cursor-pointer">
              Listo
            </button>
          </div>
        </div>
      `;
      document.body.appendChild(wrapper);

      wrapper.addEventListener('click', (e) => {
        if (e.target === wrapper) closeDrawer();
      });
      document.getElementById('btn-close-asissta-prefs').addEventListener('click', closeDrawer);
      document.getElementById('btn-done-asissta-prefs').addEventListener('click', closeDrawer);

      wrapper.querySelectorAll('[data-select-theme]').forEach(btn => {
        btn.addEventListener('click', () => {
          const tema = btn.dataset.selectTheme;
          const themeObj = THEMES.find(t => t.id === tema);
          applyPrefsToDOM({ tema_color: tema, accesibilidad: currentPrefs.accesibilidad });
          persistToBackend();
          if (themeObj) announce('Tema cambiado a ' + themeObj.name);
        });
      });

      wrapper.querySelectorAll('[data-font-scale]').forEach(btn => {
        btn.addEventListener('click', () => {
          const next = Object.assign({}, currentPrefs.accesibilidad, { font_scale: btn.dataset.fontScale });
          applyPrefsToDOM({ tema_color: currentPrefs.tema_color, accesibilidad: next });
          persistToBackend();
          announce('Tamaño de texto ajustado');
        });
      });

      const bindSwitch = (id, key, label) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.addEventListener('change', () => {
          const next = Object.assign({}, currentPrefs.accesibilidad, { [key]: el.checked });
          applyPrefsToDOM({ tema_color: currentPrefs.tema_color, accesibilidad: next });
          persistToBackend();
          announce(label + (el.checked ? ' activado' : ' desactivado'));
        });
      };
      bindSwitch('a11y-high-contrast', 'high_contrast', 'Alto contraste');
      bindSwitch('a11y-dyslexia-font', 'dyslexia_font', 'Lectura fácil');
      bindSwitch('a11y-reduce-motion', 'reduce_motion', 'Reducir animaciones');
      bindSwitch('a11y-focus-highlight', 'focus_highlight', 'Resaltar foco de teclado');

      document.getElementById('btn-reset-asissta-prefs').addEventListener('click', () => {
        applyPrefsToDOM(DEFAULT_PREFS);
        persistToBackend();
        announce('Tema y opciones de accesibilidad restablecidos');
      });

      syncDrawerUI();
    }

    // 5. Atajo de teclado Escape para cerrar cualquier modal o panel abierto
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      const backdrop = document.getElementById('asissta-prefs-backdrop');
      if (backdrop && !backdrop.classList.contains('hidden')) {
        closeDrawer();
        return;
      }
      ['btn-close-order-modal', 'btn-cancel-delete', 'btn-close-menu-modal', 'btn-cancel-confirm', 'btn-close-edit-prod-modal', 'btn-close-reg-emp-modal', 'btn-close-corte-modal', 'btn-close-add-prod-modal', 'btn-close-add-cat-modal', 'btn-close-edit-nombre-modal', 'btn-close-edit-pass-modal'].forEach(btnId => {
        const btn = document.getElementById(btnId);
        if (btn && btn.offsetParent !== null) btn.click();
      });
    });

    syncFromBackend();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountAccessibilityInfra);
  } else {
    mountAccessibilityInfra();
  }

  window.AsisstaPrefs = {
    THEMES,
    apply: applyPrefsToDOM,
    announce,
    open: openDrawer,
    close: closeDrawer,
    get: () => currentPrefs
  };
})();
