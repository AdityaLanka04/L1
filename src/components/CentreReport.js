import { useEffect, useState } from 'react';
import { institution } from '../services/institutionService';
import { ReportDetails } from './BatchLearningReport';

function accuracy(row) {
  return row.answers ? Math.round((row.answers - row.wrong) * 100 / row.answers) + '% correct · ' + row.answers + ' answers' : 'No quiz attempts yet';
}

export default function CentreReport({ org }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(null);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    setData(null);
    setError('');
    institution('/companies/' + org + '/report').then(r => { if (active) setData(r); })
      .catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [org, refresh]);
  const row = data?.classes.find(c => c.id === selected);
  return <>
    <section className="b2b-panel">
      <div className="ci-tile-texture" aria-hidden="true"/>
      <div className="b2b-row-header">
        <h2>{row?.name || 'All active classes'}</h2>
        <div className="b2b-bar">
          {row && <button className="ci-action" onClick={() => setSelected(null)}>All classes</button>}
          <button className="ci-action" onClick={() => setRefresh(n => n + 1)}>Refresh report</button>
        </div>
      </div>
      {error && <p role="alert" className="b2b-error">{error}</p>}
      {!data && !error && <p role="status">Loading results…</p>}
      {data && !row && <>
        <p>{data.students} unique students · {data.completed} of {data.expected} assigned tasks completed</p>
        <p>First attempts across all quizzes · {accuracy(data)}. AI estimates are shown separately in each class.</p>
        {!data.classes.length && <p>Create a class to start tracking work.</p>}
        {data.classes.map(c => <article key={c.id} className="b2b-row b2b-row-header">
          <div><h3>{c.name}</h3><small>{c.teacher} · {c.students} enrolled · {c.title}</small>
            <p>{c.completed} of {c.expected} completed · {accuracy(c)}</p>
            {c.chapters.some(ch => ch.reteach) && <strong>Revisit {c.chapters.filter(ch => ch.reteach).map(ch => ch.chapter).join(', ')}</strong>}
          </div>
          <button className="ci-action" onClick={() => setSelected(c.id)} aria-label={'View results for ' + c.name}>View results</button>
        </article>)}
      </>}
    </section>
    {row && <ReportDetails report={row} sectionName={row.name}/>}
  </>;
}
