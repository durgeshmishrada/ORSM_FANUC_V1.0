import { useEffect, useRef } from 'react';
import { useLive } from '../../app/live';

export const COLORS = ['#ff6b6b', '#f2a93b', '#4fc3b5', '#338ced', '#b388ff', '#f78c6b'];

/** Joint speeds of the last 30 s, drawn on a canvas ~15x per second from the shared history buffer. */
export default function SpeedChart({ axes }: { axes: string[] }) {
  const { historyRef } = useLive();
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const draw = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== w * dpr || canvas.height !== h * dpr) { canvas.width = w * dpr; canvas.height = h * dpr; }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const style = getComputedStyle(document.documentElement);
      const grid = style.getPropertyValue('--o-grid-line') || '#262D37';
      const muted = style.getPropertyValue('--o-faint') || '#8E99A6';
      const history = historyRef.current;
      let vmax = 50;
      for (const p of history) for (const v of p.qd) vmax = Math.max(vmax, Math.abs(v));
      vmax = Math.ceil(vmax / 50) * 50;
      const tEnd = history.length ? history[history.length - 1].t : 0;
      const x = (t: number) => ((t - (tEnd - 30)) / 30) * (w - 44) + 40;
      const y = (v: number) => h / 2 - (v / vmax) * (h / 2 - 10);
      ctx.font = '11px Inter, sans-serif';
      ctx.lineWidth = 1;
      [-vmax, -vmax / 2, 0, vmax / 2, vmax].forEach((v) => {
        ctx.strokeStyle = grid;
        ctx.beginPath(); ctx.moveTo(40, y(v)); ctx.lineTo(w, y(v)); ctx.stroke();
        ctx.fillStyle = muted;
        ctx.fillText(String(v), 2, y(v) + 4);
      });
      if (history.length < 2) return;
      for (let j = 0; j < axes.length; j += 1) {
        ctx.strokeStyle = COLORS[j];
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        history.forEach((p, k) => (k === 0 ? ctx.moveTo(x(p.t), y(p.qd[j])) : ctx.lineTo(x(p.t), y(p.qd[j]))));
        ctx.stroke();
      }
    };
    const id = window.setInterval(draw, 66);
    return () => window.clearInterval(id);
  }, [historyRef, axes]);

  return (
    <div className="tw-chart-body">
      <canvas ref={canvasRef} />
      <div className="tw-legend">{axes.map((a, i) => <span key={a} style={{ color: COLORS[i] }}>■ {a}</span>)}</div>
    </div>
  );
}
