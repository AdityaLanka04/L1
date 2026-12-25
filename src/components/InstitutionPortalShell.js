/* THESIS: A continuation of Cerbyl Learn, with the next classroom task in reach.
OWN-WORLD: The existing Cerbyl graphite, gold, Inter, tile textures and control sizes.
STORY: Choose a company or cohort, complete one task, see its saved state.
FIRST VIEWPORT: Incumbent context bar and left rail; working content on the right.
FORM: Extension of the existing Cerbyl operating surface; no new visual identity. */
import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import InstitutionSidebar, { InstitutionMenuButton } from './InstitutionSidebar';
import useInstitutionSidebar from '../hooks/useInstitutionSidebar';
import useCerbylCardMotion, { INSTITUTION_CARDS } from '../hooks/useCerbylCardMotion';
import '../pages/DashboardCerbyl.css';
import '../pages/InstitutionalDashboard.css';
import '../pages/B2BPortal.css';

export default function InstitutionPortalShell({ role = 'educator', title, subtitle, children, company = 'Company learning', active, className = '', actions }) {
  const [sidebarOpen, setSidebarOpen] = useInstitutionSidebar();
  const cardMotion = useCerbylCardMotion(INSTITUTION_CARDS);
  const base = role === 'student' ? 'student' : 'educator';
  return <div className={`cbd-root ci-root b2b-root ${className}`} {...cardMotion}>
    <div className="ci-bg" aria-hidden="true"><div className="ci-bg-wash"/><div className="ci-bg-dots"/><div className="ci-bg-grain"/><div className="ci-bg-vignette"/></div>
    <header className="ci-topbar"><InstitutionMenuButton open={sidebarOpen} onOpenChange={setSidebarOpen} /><div className="ci-tagline"><span>LEARNING,</span> UNIFIED</div><div className="ci-context-meter"><span>{role === 'company' ? 'Company workspace' : `${base} workspace`}</span><strong>{company}</strong></div>{role !== "company" && active !== '/educator' && <Link className="ci-action" to={`/${base}`}><ArrowLeft size={14}/> My dashboard</Link>}</header>
    <div className={`cb-shell institution-shell ${sidebarOpen ? '' : 'cb-shell--collapsed'}`}>
      <InstitutionSidebar role={role} active={active} open={sidebarOpen} onOpenChange={setSidebarOpen} />
      <main className="ci-main b2b-main"><header className="b2b-heading"><div className="b2b-heading-copy"><span className="ci-kicker">{company}</span><h1>{title}<span>.</span></h1><p>{subtitle}</p></div>{actions&&<div className="b2b-heading-actions">{actions}</div>}</header>{children}</main></div>
  </div>;
}
