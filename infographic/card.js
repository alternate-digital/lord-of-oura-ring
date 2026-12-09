// Строит карточку из window.CARD (JSON ru.infographic). Текст — только textContent.
(function () {
  const A = window.AntVInfographic;
  const card = window.CARD;
  const root = document.getElementById('card');
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = String(text);
    return e;
  };
  const FORMAT = {
    int: v => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0'),
    num1: v => (Math.round(v * 10) / 10).toFixed(1).replace('.', ','),
  };
  const NS = 'http://www.w3.org/2000/svg';
  const sv = (tag, attrs, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, String(attrs[k]));
    if (text !== undefined) e.textContent = String(text);
    return e;
  };
  // Блок zones: шкала −100…+100, четыре зоны Oura, столбик на окно 5 мин, часы внизу.
  const ZONES = [
    {name: 'Стресс', lo: 55, hi: 100, bg: '#fdebe6', bar: '#e4572e'},
    {name: 'Напряжение', lo: 0, hi: 55, bg: '#fdf3e8', bar: '#f3a65a'},
    {name: 'Спокойствие', lo: -60, hi: 0, bg: '#edf7f2', bar: '#7fc8a9'},
    {name: 'Восстановление', lo: -100, hi: -60, bg: '#e3f2ef', bar: '#2a9d8f'},
  ];
  const zonesBlock = b => {
    const W = 900, L = 160, R = 24, T = 14, B = 36, H = b.height;
    const ph = H - T - B, pw = W - L - R;
    const y = s => T + (100 - Math.max(-100, Math.min(100, s))) / 200 * ph;
    const x = t => L + (t - b.t0) / (b.t1 - b.t0) * pw;
    const svg = sv('svg', {width: W, height: H, viewBox: `0 0 ${W} ${H}`});
    for (const z of ZONES) {
      svg.appendChild(sv('rect', {x: L, y: y(z.hi), width: pw, height: y(z.lo) - y(z.hi), fill: z.bg}));
      svg.appendChild(sv('text', {x: L - 10, y: (y(z.hi) + y(z.lo)) / 2 + 6, 'text-anchor': 'end',
        'font-size': 17, fill: z.bar}, z.name));
    }
    for (const k of b.ticks) {
      svg.appendChild(sv('line', {x1: x(k.t), x2: x(k.t), y1: T, y2: T + ph, stroke: '#d5d9de', 'stroke-width': 1}));
      svg.appendChild(sv('text', {x: x(k.t), y: H - 10, 'text-anchor': 'middle', 'font-size': 16,
        fill: '#5b6573'}, k.label));
    }
    const bw = Math.max(1, 300 / (b.t1 - b.t0) * pw - 1);
    const y0 = y(0);
    for (const w of b.windows) {
      const x0 = x(w.t) + 0.5;
      if (w.state !== 'ok' || w.s === null) {
        svg.appendChild(sv('rect', {x: x0, y: y0 - 3, width: bw, height: 6,
          fill: w.state === 'move' ? '#9aa3ad' : '#c9ced4'}));
        continue;
      }
      const z = ZONES[3 - w.zone];
      const ys = y(w.s);
      const top = Math.min(ys, y0), h = Math.max(2, Math.abs(ys - y0));
      svg.appendChild(sv('rect', {x: x0, y: top, width: bw, height: h, fill: z.bar}));
    }
    svg.appendChild(sv('line', {x1: L, x2: L + pw, y1: y0, y2: y0, stroke: '#5b6573', 'stroke-width': 1.5}));
    const box = el('div', 'blk zones');
    box.style.height = H + 'px';
    box.appendChild(svg);
    return box;
  };
  try {
    A.setDefaultFont('DejaVu Sans');
    const head = el('div', 'blk', card.title);
    head.id = 'head';
    root.appendChild(head);
    for (const b of card.blocks) {
      if (b.type === 'banner') {
        root.appendChild(el('div', 'blk banner', b.text));
      } else if (b.type === 'stats') {
        const s = el('div', 'blk stats');
        s.appendChild(el('h2', '', b.title));
        const row = el('div', 'row');
        for (const it of b.items) {
          const c = el('div', 'cell');
          c.appendChild(el('div', 'lbl', it.label));
          c.appendChild(el('div', 'val', it.value));
          c.appendChild(el('div', 'sub', it.sub || ''));
          row.appendChild(c);
        }
        s.appendChild(row);
        root.appendChild(s);
      } else if (b.type === 'text') {
        const t = el('div', 'blk text');
        t.style.height = (50 + 30 * b.lines.length) + 'px';
        t.appendChild(el('h2', '', b.title));
        for (const line of b.lines) t.appendChild(el('p', '', line));
        root.appendChild(t);
      } else if (b.type === 'zones') {
        root.appendChild(zonesBlock(b));
      } else if (b.type === 'antv') {
        const box = el('div', 'blk antv');
        box.style.height = b.height + 'px';
        root.appendChild(box);
        const opts = JSON.parse(JSON.stringify(b.options));
        const fmt = FORMAT[b.format] || FORMAT.int;
        for (const it of opts.design.items) it.valueFormatter = fmt;
        opts.design.structure.valueFormatter = fmt;
        // opts is a deep copy of the card config, not request input
        // nosemgrep: javascript.lang.security.insecure-object-assign.insecure-object-assign
        new A.Infographic(Object.assign({container: box, width: 900, height: b.height}, opts)).render();
      }
    }
  } catch (e) {
    const err = document.getElementById('err');
    err.style.display = 'block';
    err.textContent = 'ОШИБКА ' + (e && e.stack || e);
  }
})();
