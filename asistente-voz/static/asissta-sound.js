/* ==========================================================================
   Asissta — Motor de Notificaciones Sonoras (6 opciones vía Web Audio API)
   Cada sonido cuenta con secuencia continua configurable de 1 a 120 segundos
   y control de volumen (0-100%).
   ========================================================================== */
(function () {
  const SOUNDS = [
    {
      id: 'campana',
      name: 'Campana de cocina',
      desc: 'Timbre metálico clásico repetido con eco brillante (hasta 120s)',
      icon: 'notifications_active'
    },
    {
      id: 'chime',
      name: 'Acorde suave',
      desc: 'Arpegio cálido ascendente en bucle melódico (hasta 120s)',
      icon: 'music_note'
    },
    {
      id: 'doble_tono',
      name: 'Doble timbre',
      desc: 'Llamado nítido de dos tonos repetidos (hasta 120s)',
      icon: 'ring_volume'
    },
    {
      id: 'marimba',
      name: 'Marimba alegre',
      desc: 'Secuencia percusiva alegre de cuatro notas (hasta 120s)',
      icon: 'graphic_eq'
    },
    {
      id: 'cristal',
      name: 'Eco de cristal',
      desc: 'Campanillas agudas y limpias con resonancia (hasta 120s)',
      icon: 'auto_awesome'
    },
    {
      id: 'alerta_rapida',
      name: 'Alerta rápida',
      desc: 'Pulsos enérgicos ideales para cocinas con ruido (hasta 120s)',
      icon: 'campaign'
    }
  ];

  let audioCtx = null;
  let activeMasterGain = null;
  let activeOscillators = [];
  let stopTimeoutId = null;

  function getContext() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioCtx) {
      audioCtx = new Ctx();
    }
    if (audioCtx.state === 'suspended') {
      try { audioCtx.resume(); } catch (e) {}
    }
    return audioCtx;
  }

  function unlock() {
    const ctx = getContext();
    if (!ctx) return;
    if (ctx.state === 'suspended') {
      try { ctx.resume(); } catch (e) {}
    }
  }

  ['pointerdown', 'keydown', 'touchstart'].forEach(ev => {
    window.addEventListener(ev, unlock, { once: true, passive: true });
  });

  function stop() {
    if (stopTimeoutId) {
      clearTimeout(stopTimeoutId);
      stopTimeoutId = null;
    }
    if (activeMasterGain && audioCtx) {
      try {
        const now = audioCtx.currentTime;
        activeMasterGain.gain.cancelScheduledValues(now);
        activeMasterGain.gain.setValueAtTime(Math.max(activeMasterGain.gain.value, 0.0001), now);
        activeMasterGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.04);
      } catch (e) {}
    }
    const oscs = activeOscillators.slice();
    activeOscillators = [];
    setTimeout(() => {
      oscs.forEach(o => {
        try { o.stop(); } catch (e) {}
        try { o.disconnect(); } catch (e) {}
      });
    }, 55);
    activeMasterGain = null;
  }

  function isPlaying() {
    return activeMasterGain !== null;
  }

  function scheduleTone(ctx, dest, freq, startOffset, duration, type, peakGain, maxEnd) {
    if (startOffset >= maxEnd) return;
    const clippedDur = Math.min(duration, Math.max(0.06, maxEnd - startOffset));
    const startTime = ctx.currentTime + startOffset;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type || 'sine';
    osc.frequency.setValueAtTime(freq, startTime);

    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.exponentialRampToValueAtTime(peakGain || 0.28, startTime + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, startTime + clippedDur);

    osc.connect(gain);
    gain.connect(dest);
    osc.start(startTime);
    osc.stop(startTime + clippedDur + 0.03);
    activeOscillators.push(osc);
  }

  function scheduleMotif(ctx, dest, soundId, cycleStart, maxEnd) {
    if (soundId === 'campana') {
      scheduleTone(ctx, dest, 1318.5, cycleStart + 0.00, 0.95, 'sine', 0.34, maxEnd);
      scheduleTone(ctx, dest, 2637.0, cycleStart + 0.00, 0.65, 'triangle', 0.14, maxEnd);
      scheduleTone(ctx, dest, 3951.1, cycleStart + 0.00, 0.40, 'sine', 0.07, maxEnd);
      scheduleTone(ctx, dest, 1318.5, cycleStart + 0.45, 0.95, 'sine', 0.26, maxEnd);
      return 1.55;
    }
    if (soundId === 'chime') {
      scheduleTone(ctx, dest, 523.25, cycleStart + 0.00, 0.45, 'sine', 0.26, maxEnd);
      scheduleTone(ctx, dest, 659.25, cycleStart + 0.16, 0.45, 'sine', 0.26, maxEnd);
      scheduleTone(ctx, dest, 783.99, cycleStart + 0.32, 0.55, 'sine', 0.28, maxEnd);
      scheduleTone(ctx, dest, 1046.5, cycleStart + 0.50, 0.72, 'sine', 0.24, maxEnd);
      return 1.50;
    }
    if (soundId === 'doble_tono') {
      scheduleTone(ctx, dest, 880.00, cycleStart + 0.00, 0.24, 'triangle', 0.30, maxEnd);
      scheduleTone(ctx, dest, 1174.66, cycleStart + 0.24, 0.40, 'triangle', 0.32, maxEnd);
      scheduleTone(ctx, dest, 880.00, cycleStart + 0.72, 0.24, 'triangle', 0.24, maxEnd);
      scheduleTone(ctx, dest, 1174.66, cycleStart + 0.96, 0.40, 'triangle', 0.26, maxEnd);
      return 1.65;
    }
    if (soundId === 'marimba') {
      scheduleTone(ctx, dest, 587.33, cycleStart + 0.00, 0.20, 'sine', 0.30, maxEnd);
      scheduleTone(ctx, dest, 739.99, cycleStart + 0.14, 0.20, 'sine', 0.28, maxEnd);
      scheduleTone(ctx, dest, 880.00, cycleStart + 0.28, 0.20, 'sine', 0.30, maxEnd);
      scheduleTone(ctx, dest, 1174.66, cycleStart + 0.42, 0.42, 'sine', 0.32, maxEnd);
      scheduleTone(ctx, dest, 880.00, cycleStart + 0.74, 0.22, 'sine', 0.24, maxEnd);
      scheduleTone(ctx, dest, 1174.66, cycleStart + 0.92, 0.42, 'sine', 0.28, maxEnd);
      return 1.55;
    }
    if (soundId === 'cristal') {
      scheduleTone(ctx, dest, 1567.98, cycleStart + 0.00, 0.72, 'sine', 0.24, maxEnd);
      scheduleTone(ctx, dest, 2093.00, cycleStart + 0.18, 0.76, 'sine', 0.22, maxEnd);
      scheduleTone(ctx, dest, 2637.02, cycleStart + 0.38, 0.80, 'sine', 0.18, maxEnd);
      return 1.45;
    }
    // alerta_rapida
    scheduleTone(ctx, dest, 987.77, cycleStart + 0.00, 0.14, 'square', 0.14, maxEnd);
    scheduleTone(ctx, dest, 987.77, cycleStart + 0.19, 0.14, 'square', 0.14, maxEnd);
    scheduleTone(ctx, dest, 1318.51, cycleStart + 0.38, 0.30, 'square', 0.16, maxEnd);
    return 1.15;
  }

  function play(soundId, opts) {
    stop();
    const ctx = getContext();
    if (!ctx) return false;

    const options = opts && typeof opts === 'object' ? opts : {};
    const volPct = typeof options.volume === 'number'
      ? Math.max(0, Math.min(100, options.volume))
      : 85;
    if (volPct <= 0) return false;

    const durationSec = typeof options.duration === 'number'
      ? Math.max(1, Math.min(120, options.duration))
      : 10;

    const id = (soundId || 'campana').toLowerCase();

    try {
      const master = ctx.createGain();
      const gainLevel = Math.max(0.01, (volPct / 100) * 1.15);
      const now = ctx.currentTime;
      master.gain.setValueAtTime(gainLevel, now);
      if (durationSec > 0.35) {
        master.gain.setValueAtTime(gainLevel, now + durationSec - 0.22);
        master.gain.exponentialRampToValueAtTime(0.0001, now + durationSec);
      }
      master.connect(ctx.destination);
      activeMasterGain = master;

      let cursor = 0;
      let guard = 0;
      const maxCycles = Math.ceil(durationSec / 0.5) + 10;
      while (cursor < durationSec - 0.05 && guard < maxCycles) {
        const step = scheduleMotif(ctx, master, id, cursor, durationSec);
        cursor += step;
        guard += 1;
      }

      stopTimeoutId = setTimeout(() => {
        activeMasterGain = null;
        activeOscillators = [];
        stopTimeoutId = null;
        if (typeof options.onEnd === 'function') {
          try { options.onEnd(); } catch (e) {}
        }
      }, Math.round(durationSec * 1000) + 80);

      return true;
    } catch (e) {
      return false;
    }
  }

  window.AsisstaSound = {
    SOUNDS,
    play,
    stop,
    unlock,
    isPlaying
  };
})();
