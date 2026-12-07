/* Arc-reactor canvas animation + audio-reactive visualiser. */

const TAU = Math.PI * 2;

export class Reactor {
  constructor(canvas, viz) {
    this.canvas = canvas;
    this.viz = viz;
    this.ctx = canvas.getContext("2d");
    this.vctx = viz ? viz.getContext("2d") : null;
    this.state = "standby";
    this.level = 0.18;
    this.target = 0.18;
    this.t = 0;
    this.audioLevel = 0;
    this.particles = Array.from({ length: 46 }, () => ({
      angle: Math.random() * TAU,
      radius: 0.42 + Math.random() * 0.5,
      speed: 0.0015 + Math.random() * 0.004,
      size: 0.6 + Math.random() * 1.7,
    }));
    this.bars = new Array(48).fill(0);
    this._loop = this._loop.bind(this);
    this.running = false;
  }

  start() {
    if (this.running) return;
    this.running = true;
    requestAnimationFrame(this._loop);
  }

  setState(state) { this.state = state; }
  setLevel(value) { this.target = Math.max(0.1, Math.min(1, value)); }
  setAudioLevel(value) { this.audioLevel = Math.max(0, Math.min(1, value || 0)); }

  _palette() {
    if (this.state === "listening") return { a: "#ff4d6d", b: "#ff9db0", c: "rgba(255,77,109," };
    if (this.state === "thinking") return { a: "#ffb547", b: "#ffe1a6", c: "rgba(255,181,71," };
    if (this.state === "speaking") return { a: "#48f2ff", b: "#c9fbff", c: "rgba(72,242,255," };
    return { a: "#2ea8ff", b: "#9fe4ff", c: "rgba(46,168,255," };
  }

  _loop(timestamp) {
    if (!this.running) return;
    this.t += 1;
    this.level += (this.target - this.level) * 0.07;
    this._drawCore();
    this._drawViz();
    requestAnimationFrame(this._loop);
  }

  _drawCore() {
    const ctx = this.ctx;
    const { width: w, height: h } = this.canvas;
    const cx = w / 2;
    const cy = h / 2;
    const base = Math.min(w, h) / 2 - 12;
    const pal = this._palette();
    const pulse = 1 + Math.sin(this.t * 0.03) * 0.02 + this.audioLevel * 0.09 + (this.level - 0.18) * 0.14;
    ctx.clearRect(0, 0, w, h);

    // outer rings
    const rings = [
      { r: 0.99, width: 1.2, dash: [2, 7], speed: 0.0022, alpha: 0.5 },
      { r: 0.9, width: 2.2, dash: [42, 16], speed: -0.004, alpha: 0.75 },
      { r: 0.79, width: 1, dash: [6, 10], speed: 0.006, alpha: 0.5 },
      { r: 0.68, width: 3.4, dash: [90, 26], speed: -0.0028, alpha: 0.85 },
      { r: 0.55, width: 1, dash: [3, 6], speed: 0.008, alpha: 0.55 },
    ];
    rings.forEach((ring) => {
      const radius = base * ring.r * pulse;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(this.t * ring.speed);
      ctx.beginPath();
      ctx.setLineDash(ring.dash);
      ctx.lineWidth = ring.width;
      ctx.strokeStyle = `${pal.c}${ring.alpha})`;
      ctx.shadowColor = pal.a;
      ctx.shadowBlur = 16;
      ctx.arc(0, 0, radius, 0, TAU);
      ctx.stroke();
      ctx.restore();
    });

    // tick marks
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(this.t * 0.0012);
    for (let i = 0; i < 60; i += 1) {
      const long = i % 5 === 0;
      const inner = base * 0.9;
      const outer = inner + (long ? 13 : 6);
      const angle = (i / 60) * TAU;
      ctx.beginPath();
      ctx.strokeStyle = `${pal.c}${long ? 0.6 : 0.24})`;
      ctx.lineWidth = long ? 1.6 : 1;
      ctx.moveTo(Math.cos(angle) * inner, Math.sin(angle) * inner);
      ctx.lineTo(Math.cos(angle) * outer, Math.sin(angle) * outer);
      ctx.stroke();
    }
    ctx.restore();

    // energy arcs
    const arcs = [
      { r: 0.84, from: 0.15, len: 0.5, speed: 0.01, width: 3 },
      { r: 0.72, from: 2.1, len: 0.35, speed: -0.014, width: 2.4 },
      { r: 0.62, from: 4.0, len: 0.22, speed: 0.02, width: 2 },
    ];
    arcs.forEach((arc) => {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.beginPath();
      ctx.lineWidth = arc.width;
      ctx.lineCap = "round";
      ctx.strokeStyle = pal.b;
      ctx.shadowColor = pal.a;
      ctx.shadowBlur = 22;
      ctx.globalAlpha = 0.85;
      const start = arc.from + this.t * arc.speed;
      ctx.arc(0, 0, base * arc.r * pulse, start, start + arc.len * TAU * 0.5);
      ctx.stroke();
      ctx.restore();
    });

    // orbiting particles
    this.particles.forEach((p) => {
      p.angle += p.speed * (1 + this.audioLevel * 3.4);
      const radius = base * p.radius * pulse;
      const x = cx + Math.cos(p.angle) * radius;
      const y = cy + Math.sin(p.angle) * radius;
      ctx.beginPath();
      ctx.fillStyle = pal.b;
      ctx.globalAlpha = 0.35 + Math.random() * 0.5;
      ctx.shadowColor = pal.a;
      ctx.shadowBlur = 10;
      ctx.arc(x, y, p.size, 0, TAU);
      ctx.fill();
      ctx.globalAlpha = 1;
    });

    // inner core
    const coreRadius = base * 0.3 * pulse;
    const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreRadius * 2.1);
    grad.addColorStop(0, "rgba(240,253,255,0.98)");
    grad.addColorStop(0.32, pal.b);
    grad.addColorStop(0.6, `${pal.c}0.55)`);
    grad.addColorStop(1, "rgba(4,8,18,0)");
    ctx.beginPath();
    ctx.fillStyle = grad;
    ctx.arc(cx, cy, coreRadius * 2.1, 0, TAU);
    ctx.fill();

    ctx.beginPath();
    ctx.strokeStyle = "rgba(255,255,255,0.85)";
    ctx.lineWidth = 1.4;
    ctx.arc(cx, cy, coreRadius, 0, TAU);
    ctx.stroke();

    // rotating triangle (arc-reactor motif)
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(this.t * 0.006);
    ctx.beginPath();
    for (let i = 0; i < 3; i += 1) {
      const angle = (i / 3) * TAU - Math.PI / 2;
      const r = coreRadius * 1.42;
      const x = Math.cos(angle) * r;
      const y = Math.sin(angle) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.strokeStyle = `${pal.c}0.6)`;
    ctx.lineWidth = 1.6;
    ctx.shadowColor = pal.a;
    ctx.shadowBlur = 14;
    ctx.stroke();
    ctx.restore();
  }

  _drawViz() {
    const ctx = this.vctx;
    if (!ctx) return;
    const { width: w, height: h } = this.viz;
    ctx.clearRect(0, 0, w, h);
    const pal = this._palette();
    const count = this.bars.length;
    const gap = 3;
    const barWidth = (w - gap * (count - 1)) / count;
    for (let i = 0; i < count; i += 1) {
      const energy = this.audioLevel > 0.02
        ? this.audioLevel * (0.5 + Math.random() * 0.8)
        : (0.14 + 0.1 * Math.sin(this.t * 0.05 + i * 0.4)) * (0.6 + this.level);
      const target = Math.max(0.04, Math.min(1, energy));
      this.bars[i] += (target - this.bars[i]) * 0.25;
      const barHeight = Math.max(2, this.bars[i] * h);
      const x = i * (barWidth + gap);
      const y = h - barHeight;
      const grad = ctx.createLinearGradient(0, y, 0, h);
      grad.addColorStop(0, pal.b);
      grad.addColorStop(1, `${pal.c}0.15)`);
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, barWidth, barHeight);
    }
  }
}

export function startClock() {
  const timeEl = document.getElementById("clock-time");
  const dateEl = document.getElementById("clock-date");
  const tick = () => {
    const now = new Date();
    if (timeEl) timeEl.textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    if (dateEl) dateEl.textContent = now.toLocaleDateString([], { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
  };
  tick();
  return setInterval(tick, 1000);
}
