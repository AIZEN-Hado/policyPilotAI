'use strict';

(() => {
  const canvas = document.getElementById('auth-canvas');
  const toggle = document.getElementById('auth-motion');
  const context = canvas?.getContext('2d');
  if (!context || !toggle) return;

  const preference = matchMedia('(prefers-reduced-motion: reduce)');
  let paused = false;
  let frame = null;
  let width = 0, height = 0;
  let phase = 0, last = 0, pointer = 0, offset = 0;
  const strands = 35;
  const samples = 62;

  function point(layer, along) {
    const depth = layer / (strands - 1);
    const envelope = Math.sin(Math.PI * (0.06 + along * .88));
    const bend = Math.sin(along * 5.4 + depth * 1.27 - phase) * .11;
    const folds = Math.sin(along * 9.2 - depth * 4.8 + phase * .7) * .036;
    return [
      width * (along * 1.27 - .15 + Math.sin(depth * 4 - phase * .55) * .045),
      height * (.34 + depth * .40 + envelope * (bend + folds) - along * .13 + offset * .038),
    ];
  }

  function draw() {
    context.clearRect(0, 0, width, height);
    const space = Math.max(28, Math.min(width, height) / 17);
    context.fillStyle = 'rgba(176, 230, 193, .19)';
    for (let x = space / 2; x < width; x += space) {
      for (let y = space / 2; y < height; y += space) context.fillRect(x, y, 1.1, 1.1);
    }

    for (let layer = 0; layer < strands; layer++) {
      context.beginPath();
      for (let step = 0; step <= samples; step++) {
        const [x, y] = point(layer, step / samples);
        if (step === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      }
      const accent = layer % 7 === 0;
      context.strokeStyle = accent ? 'rgba(179, 247, 195, .43)' : 'rgba(119, 209, 171, .23)';
      context.lineWidth = accent ? 1 : .65;
      context.stroke();
    }

    for (let i = 0; i < 9; i++) {
      const layer = (i * 11 + 7) % strands;
      const along = (i * .173 + phase * (.037 + (i % 3) * .007)) % 1;
      const [x, y] = point(layer, along);
      context.fillStyle = i % 3 ? 'rgba(201, 255, 212, .79)' : '#e0ffe4';
      context.beginPath();
      context.arc(x, y, (i % 3) + 1.15, 0, Math.PI * 2);
      context.fill();
    }
  }

  function tick(time) {
    phase += last ? Math.min(time - last, 50) * .00025 : 0;
    last = time;
    offset += (pointer - offset) * .045;
    draw();
    frame = requestAnimationFrame(tick);
  }

  function sync() {
    if (frame !== null) cancelAnimationFrame(frame);
    last = 0;
    frame = null;
    const inactive = preference.matches || paused;
    toggle.hidden = preference.matches;
    toggle.textContent = paused ? 'Resume animation' : 'Pause animation';
    if (!inactive && !document.hidden) frame = requestAnimationFrame(tick);
    else draw();
  }

  function resize() {
    ({ width, height } = canvas.getBoundingClientRect());
    const scale = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    context.setTransform(scale, 0, 0, scale, 0, 0);
    draw();
  }

  new ResizeObserver(resize).observe(canvas);
  canvas.parentElement.addEventListener('pointermove', event => {
    pointer = (event.clientY - canvas.getBoundingClientRect().top) / Math.max(height, 1) * 2 - 1;
  }, { passive: true });
  canvas.parentElement.addEventListener('pointerleave', () => { pointer = 0; });
  toggle.addEventListener('click', () => { paused = !paused; sync(); });
  preference.addEventListener('change', sync);
  document.addEventListener('visibilitychange', sync);
  resize();
  sync();
})();
