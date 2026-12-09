(() => {
  const tabs = Array.from(document.querySelectorAll('.pill-tab'));
  const panels = Array.from(document.querySelectorAll('.studio-panel'));
  const caption = document.getElementById('showcase-caption');
  const video = document.getElementById('demo-video');

  function ensureVideoLoop() {
    if (!video) return;
    video.muted = true;
    video.defaultMuted = true;
    video.volume = 0;
    video.loop = true;
    video.controls = false;
    video.removeAttribute('controls');
    const playPromise = video.play();
    if (playPromise && typeof playPromise.catch === 'function') {
      playPromise.catch(() => {});
    }
  }

  function activateTab(tabId) {
    tabs.forEach((btn) => {
      const isSelected = btn.dataset.tab === tabId;
      btn.classList.toggle('is-active', isSelected);
      btn.setAttribute('aria-selected', isSelected ? 'true' : 'false');
      if (isSelected && caption && btn.dataset.caption) {
        caption.textContent = btn.dataset.caption;
      }
    });

    panels.forEach((panel) => {
      const isMatch = panel.id === `panel-${tabId}`;
      panel.hidden = !isMatch;
      panel.classList.toggle('is-active', isMatch);
    });

    if (tabId === 'video') {
      ensureVideoLoop();
    }
  }

  tabs.forEach((btn) => {
    btn.addEventListener('click', () => activateTab(btn.dataset.tab));
  });

  if (video) {
    ensureVideoLoop();

    // Evitar menú contextual, audio o pausa accidental
    video.addEventListener('contextmenu', (e) => e.preventDefault());
    video.addEventListener('volumechange', () => {
      if (!video.muted || video.volume !== 0) {
        video.muted = true;
        video.volume = 0;
      }
    });
    video.addEventListener('pause', () => {
      const panelVideo = document.getElementById('panel-video');
      if (panelVideo && !panelVideo.hidden) {
        ensureVideoLoop();
      }
    });
    video.addEventListener('loadeddata', ensureVideoLoop);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) ensureVideoLoop();
    });
  }

  document.querySelectorAll('[data-play-demo="true"]').forEach((trigger) => {
    trigger.addEventListener('click', () => {
      activateTab('video');
      ensureVideoLoop();
    });
  });
})();
