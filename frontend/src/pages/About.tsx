import { Link } from 'react-router-dom';
import { Boxes, Cpu, Globe, Mail, Phone, ScanLine } from 'lucide-react';
import { Logo, ThemeToggle } from '../app/theme';
import { useSession } from '../app/session';

// Content from the OMINISIGHT leaflet and project portfolio (Ominisight_brochure, Dec 2026).
const SERVICES = [
  { icon: <Cpu size={20} aria-hidden="true" />, title: 'Robotics, PLC & SCADA', text: 'Robot cells with FANUC, Yaskawa, ABB, Kawasaki and Mitsubishi; PLC, motion and SCADA.' },
  { icon: <ScanLine size={20} aria-hidden="true" />, title: 'AI vision inspection', text: 'Inline inspection and measurement at production speed, down to sub-10 µm in 3D.' },
  { icon: <Boxes size={20} aria-hidden="true" />, title: 'Line intelligence', text: 'MES, live Digital Twin and a local AI agent on one server in your plant. No data leaves the plant.' },
];

const PROJECTS: [string, string][] = [
  ['Live assembly verification, 4 stations merged into 1', 'Automotive · CNG systems'],
  ['High-speed optical sorting, 400 parts/min', 'Fasteners'],
  ['Sheet metal surface inspection at 400 m/min', 'Steel processing'],
  ['3D laser profiling, sub-10 µm thinning and cracks', 'Sheet metal'],
  ['360° piston inspection, 34 defect classes', 'Automotive components'],
  ['Spot-welded child parts, 300 per body', 'Automotive BIW'],
];

/** Public company page: what OMINISIGHT does, selected projects, contact. */
export default function About() {
  const { user } = useSession();
  return (
    <div className="ab-page">
      <header className="ab-top">
        <Logo height={28} />
        <div className="ab-top-right">
          <ThemeToggle />
          <Link className="o-btn o-btn-primary" to={user ? '/live' : '/?signin=1'}>{user ? 'Open ORSM' : 'Sign in to ORSM'}</Link>
        </div>
      </header>
      <main>
        <section className="ab-hero">
          <h1>All industrial automation. Under one roof.</h1>
          <p className="ab-lead">Robot cells, PLC, SCADA, AI vision, MES and a live Digital Twin for automotive Tier-1, 2 and 3 suppliers.</p>
          <p className="ab-lead"><strong>ORSM, OMINISIGHT Robotic System Monitoring</strong>: live robot twin, MES, alarm cause and fix, and a local AI assistant on one plant server.</p>
        </section>

        <section className="ab-section">
          <h2>What we do</h2>
          <div className="ab-cards">
            {SERVICES.map((s) => (
              <article key={s.title} className="ab-card">
                <div className="ab-card-icon">{s.icon}</div>
                <h3>{s.title}</h3>
                <p>{s.text}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="ab-section">
          <h2>Selected projects</h2>
          <ul className="ab-list">
            {PROJECTS.map(([title, industry]) => <li key={title}><span>{title}</span><span className="ab-tag">{industry}</span></li>)}
          </ul>
        </section>

        <section className="ab-section">
          <h2>Contact</h2>
          <ul className="ab-contact">
            <li><Globe size={18} aria-hidden="true" /> <a href="https://ominisight.in" target="_blank" rel="noreferrer">ominisight.in</a></li>
            <li><Mail size={18} aria-hidden="true" /> <a href="mailto:info@ominisight.in">info@ominisight.in</a> · <a href="mailto:sales@ominisight.in">sales@ominisight.in</a></li>
            <li><Phone size={18} aria-hidden="true" /> <a href="tel:+918989902143">+91 89899 02143</a> · <a href="tel:+919084999690">+91 90849 99690</a></li>
          </ul>
        </section>
      </main>
    </div>
  );
}
