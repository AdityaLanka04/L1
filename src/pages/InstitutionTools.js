import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Search } from 'lucide-react';
import InstitutionPortalShell from '../components/InstitutionPortalShell';

export const toolGroups = [
  ['Study and create', [
    ['Study workspace', '/study'], ['AI Chat', '/ai-chat'], ['ContextHub', '/contexthub'],
    ['Notes', '/notes'], ['Flashcards', '/flashcards'], ['Question Bank', '/question-bank'],
    ['Knowledge Map', '/knowledge-map'], ['Learning Paths', '/learning-paths'],
    ['Slides', '/slide-explorer'], ['Search Hub', '/search-hub'], ['Canvas', '/canvas'],
    ['Playlists', '/playlists'],
  ]],
  ['Practice and progress', [
    ['Analytics', '/analytics'], ['Weak Areas', '/weaknesses'], ['Activity Timeline', '/activity-timeline'],
    ['XP Roadmap', '/xp-roadmap'], ['Learning Review', '/learning-review'], ['Statistics', '/statistics'],
    ['Quiz Hub', '/quiz-hub'], ['Solo Quiz', '/solo-quiz'], ['Games', '/games'],
  ]],
  ['Community', [
    ['Social Hub', '/social'], ['Friends', '/friends'], ['Shared with me', '/shared'],
    ['Activity Feed', '/activity-feed'], ['Quiz Battles', '/quiz-battles'],
    ['Challenges', '/challenges'], ['Leaderboards', '/leaderboards'],
  ]],
];

export default function InstitutionTools({ role }) {
  const [search, setSearch] = useState('');
  const groups = toolGroups.map(([heading, tools]) => [heading, tools.filter(([title]) =>
    title.toLowerCase().includes(search.trim().toLowerCase()))]).filter(([, tools]) => tools.length);
  return <InstitutionPortalShell role={role} title="All tools" active={'/' + role + '/tools'} company="Personal workspace"
    subtitle="Your personal drafts and chats stay private. Class assignments and community posts use the work you choose to share."
    actions={<Link className="ci-action" to={'/' + role + '/learning?view=Study'}>Study assignments</Link>}>
    <section className="b2b-panel institution-tools">
      <div className="ci-tile-texture" aria-hidden="true" />
      <label className="b2b-field"><span><Search size={14} /> Find a tool</span>
        <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search by name" /></label>
      {!groups.length && <p role="status">No matching tools. Try a shorter name.</p>}
      {groups.map(([heading, tools]) => <section key={heading}>
        <h2>{heading}</h2>
        <div>{tools.map(([title, path]) => <Link key={path} to={path}>{title}<ArrowUpRight size={16} aria-hidden="true"/></Link>)}</div>
      </section>)}
    </section>
  </InstitutionPortalShell>;
}
