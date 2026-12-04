import { useEffect, useRef } from 'react';
import { useTheme } from '../../app/theme';
import { EngineHologram } from './engineHologram';

/** The projector-and-engine hologram on the sign-in page (loaded on its own, after the form). Nothing is shown without WebGL. */
export default function HologramStage() {
  const { theme } = useTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let holo: EngineHologram;
    try {
      holo = new EngineHologram(canvas, theme === 'light' ? 'light' : 'dark', still);
    } catch {
      canvas.style.display = 'none';   // no WebGL on this computer: the page works without the showcase
      return;
    }
    const fit = () => holo.resize(canvas.clientWidth, canvas.clientHeight);
    const observer = new ResizeObserver(fit);
    observer.observe(canvas);
    fit();
    const onVisible = () => (document.hidden ? holo.stop() : holo.start());
    document.addEventListener('visibilitychange', onVisible);
    holo.start();
    canvas.dataset.ready = 'true';
    return () => {
      document.removeEventListener('visibilitychange', onVisible);
      observer.disconnect();
      holo.dispose();
      delete canvas.dataset.ready;
    };
  }, [theme]);

  return <canvas ref={canvasRef} className="login-holo" role="img" title="Augmented reality · V8 engine model"
    aria-label="Augmented reality · V8 engine model" />;
}
