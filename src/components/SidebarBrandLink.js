import { Link, useLocation } from 'react-router-dom';
import { getActiveWorkspace, WORKSPACES } from '../utils/workspace';

export default function SidebarBrandLink({ children = 'cerbyl', onClick, to }) {
  const { pathname } = useLocation();
  const workspace = WORKSPACES[pathname.split('/')[1]] || WORKSPACES[getActiveWorkspace()] || WORKSPACES.learn;

  return (
    <Link className="sidebar-brand-link" to={to || workspace.route} onClick={onClick} aria-label="Cerbyl dashboard">
      {children}
    </Link>
  );
}
