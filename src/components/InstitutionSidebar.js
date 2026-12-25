import { useNavigate } from 'react-router-dom';
import {
  LayoutGrid, BarChart2, Bell, BookOpen, ClipboardList, GraduationCap, Layers, Library,
  LogOut, Menu, MessageSquare, PlusCircle, User, Users,
} from 'lucide-react';
import { signOutAppSession } from '../utils/authSession';
import CerbylSidebar from './CerbylSidebar';

const destinations = {
  company: [
    ['/company', 'Classes', GraduationCap],
  ],
  educator: [
    ['/educator', 'My classes', GraduationCap],
    ['/educator/assignments', 'Assignments', ClipboardList],
    ['/educator/messages', 'Messages', MessageSquare],
    ['/educator/learning', 'Learning studio', BookOpen],
    ['/educator/tools', 'All tools', LayoutGrid],
    ['/educator/classes', 'Classes & materials', Library],
    ['/educator/batch-setup', 'Batch setup', PlusCircle],
    ['/educator/gradebook', 'Gradebook', BarChart2],
    ['/educator/notifications', 'Updates', Bell],
    ['/company', 'Company workspace', Layers],
  ],
  student: [
    ['/student', 'My day', GraduationCap],
    ['/student/learning', 'My learning', BookOpen],
    ['/student/tools', 'All tools', LayoutGrid],
    ['/student/classes', 'My classes', Users],
    ['/student/library', 'Study Library', Library],
    ['/student/assignments', 'Assignments', ClipboardList],
    ['/student/messages', 'Ask my teacher', MessageSquare],
    ['/student/notifications', 'Updates', Bell],
  ],
};

export function InstitutionMenuButton({ open, onOpenChange }) {
  return <button type="button" className="institution-menu-toggle ci-round-button"
    aria-label={open ? 'Close dashboard sidebar' : 'Expand dashboard sidebar'}
    aria-expanded={open} onClick={() => onOpenChange(!open)}>
    <Menu size={18} />
  </button>;
}

export default function InstitutionSidebar({ role, active, open, onOpenChange, tools, isProfile = false }) {
  const navigate = useNavigate();
  const profile = role === 'company' ? '/educator/profile' : `/${role}/profile`;
  const links = tools || destinations[role].map(([to, label, Icon]) => ({
    to, label, icon: <Icon size={16} />, active: active === to,
  }));
  return <>
    {open && <button type="button" className="institution-menu-backdrop" tabIndex={-1}
      aria-label="Dismiss classroom navigation" onClick={() => onOpenChange(false)} />}
    <CerbylSidebar
      open={open} onOpenChange={onOpenChange} brandKicker="Learning, Unified"
      brandTo={`/${role}`} navigationLabel="Classroom navigation"
      links={[
        ...links,
        ...(!isProfile ? [{ to: profile, label: 'My profile', icon: <User size={16} />, active: active === profile }] : []),
        { to: '/join-company', label: 'Join a company', icon: <Users size={16} />, active: active === '/join-company' },
        { label: 'Sign out', icon: <LogOut size={16} />, onClick: async () => {
          await signOutAppSession();
          navigate('/login', { replace: true });
        } },
      ]}
    />
  </>;
}
