import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { institution } from '../services/institutionService';

const dueDate = value => value ? new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`) : null;
const rate = value => value === null ? 'Awaiting attempts' : `${value}%`;

export default function BatchLearningReport({ section, sectionName }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    setReport(null);
    setError('');
    institution(`/educator/sections/${section}/pilot-report`).then(data => {
      if (active) setReport(data);
    }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [section, reload]);

  if (error) return <section className="b2b-panel"><p className="b2b-error" role="alert">{error}</p>
    <button className="ci-action" onClick={() => setReload(n => n + 1)}>Reload report</button></section>;
  if (!report) return <p role="status">Loading batch report…</p>;

  return <ReportDetails report={report} sectionName={sectionName} section={section} reload={() => setReload(n => n + 1)} />;
}

export function ReportDetails({ report, sectionName, section, reload }) {
  const submitted = report.assignments.reduce((count, assignment) => count + assignment.completed, 0);
  const expected = report.assignments.reduce((count, assignment) => count + assignment.students, 0);
  const reteach = report.chapters.filter(chapter => chapter.reteach);
  const sharedMistakes = report.mistakes.filter(mistake => mistake.wrong_count >= 2);

  return <div className="b2b-pilot-report">
    <section className="b2b-panel">
      <div className="ci-tile-texture" aria-hidden="true" />
      <div className="b2b-row-header">
        <div><h2>{sectionName} report</h2><p>{report.students} enrolled {report.students === 1 ? 'student' : 'students'} · {report.assignments.length} active assignments</p></div>
        {reload && <div className="b2b-bar">
          <button type="button" className="ci-action" onClick={reload}>Refresh report</button>
          <Link className="ci-action" to={`/educator/batch-setup?section=${section}`}>Set up practice <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>}
      </div>
      <div className="b2b-pilot-totals">
        <div><small>Work completed</small><strong>{submitted} / {expected}</strong></div>
        <div><small>Chapters to reteach</small><strong>{reteach.length}</strong></div>
        <div><small>Questions missed by multiple students</small><strong>{sharedMistakes.length}</strong></div>
      </div>
    </section>
    <section className="b2b-panel">
      <h2>Assignment completion</h2><p>Counts use the current active roster. Practice scores use the teacher’s answer key on first attempts. Reading, card and path progress is self-reported.</p>
      {!report.assignments.length && <p>Publish an assignment to track completion here.</p>}
      {report.assignments.map(assignment => {
        const due = dueDate(assignment.due_at);
        const percent = assignment.students ? Math.round(assignment.completed / assignment.students * 100) : 0;
        return <article className="b2b-row b2b-pilot-completion" key={`${assignment.kind}-${assignment.id}`}>
          <div><h3>{assignment.title}</h3><small>{assignment.chapter || 'Coursework'}{due ? ` · Due ${due.toLocaleDateString()}` : ''}</small></div>
          <div>
            <strong>{assignment.completed} of {assignment.students} completed</strong>
            {!!assignment.students && <progress max="100" value={percent} aria-label={`${assignment.title} completion`} />}
            {assignment.kind === 'practice' && <small>First-attempt accuracy · {rate(assignment.objective_percent)}</small>}
            {!!assignment.retried && <small>{assignment.retried} {assignment.retried === 1 ? 'student retried' : 'students retried'} · {assignment.retry_correct} of {assignment.retry_answers} missed answers corrected</small>}
            {!!assignment.progress?.length && <details className="b2b-detail">
              <summary>Student progress</summary>
              {assignment.progress.map((r, i) => <p key={i}>{r.student} · {r.steps} of {r.total} {assignment.kind === 'path' ? 'steps' : assignment.kind === 'flashcards' ? 'cards' : 'reading'}{r.completed_at && ' · Complete'}</p>)}
            </details>}
            {!!assignment.results?.length && <details className="b2b-detail">
              <summary>Student scores</summary>
              {assignment.results.map((r, i) => <p key={i}>{r.student} · {r.score}%</p>)}
            </details>}
            {!!assignment.waiting_for.length && <details className="b2b-detail">
              <summary>{assignment.waiting_for.length} still to finish</summary>
              <ul>{assignment.waiting_for.map((name, i) => <li key={i}>{name}</li>)}</ul>
            </details>}
          </div>
        </article>;
      })}
    </section>
    <section className="b2b-panel">
      <h2>Chapters to revisit</h2>
      <p>A chapter is marked for reteaching when at least two students missed an answer and at least 30% of first-attempt answers were incorrect.</p>
      {!report.chapters.length && <p>Chapter evidence appears after you assign practice.</p>}
      {report.chapters.map(chapter => <article className="b2b-row" key={chapter.chapter}>
        <div className="b2b-row-header"><h3>{chapter.chapter}</h3>
          <span className={`b2b-status${chapter.reteach ? ' b2b-pilot-status-emphasis' : ''}`}>{chapter.reteach ? 'Prioritize reteaching' : !chapter.answers ? 'Awaiting attempts' : chapter.students < 2 ? 'Limited evidence' : 'Monitor'}</span></div>
        {!!chapter.answers && <p>{chapter.wrong} of {chapter.answers} answers incorrect ({chapter.wrong_percent}%). {chapter.students_with_misses} of {chapter.students} participating students missed at least one.</p>}
      </article>)}
    </section>
    <section className="b2b-panel">
      <h2>Common mistakes</h2><p>Review the wrong choices students selected on their first attempts.</p>
      {!report.mistakes.length && <p>No missed answers have been recorded.</p>}
      {report.mistakes.map(mistake => <details className="b2b-detail b2b-pilot-mistake" key={`${mistake.checkpoint_id}-${mistake.question_index}`} open={mistake.wrong_count >= 2 ? true : undefined}>
        <summary><span>{mistake.question}</span> <small>{mistake.wrong_count} of {mistake.students_answered} missed · {mistake.chapter}</small></summary>
        <p><strong>Expected answer</strong> {mistake.expected}</p>
        <ul>{mistake.wrong_choices.map(choice => <li key={choice.answer}>{choice.answer} · {choice.count} {choice.count === 1 ? 'student' : 'students'}</li>)}</ul>
        <p className="b2b-source">{mistake.assignment} · {mistake.source}</p>
      </details>)}
    </section>
    <section className="b2b-panel b2b-pilot-estimates">
      <h2>AI estimates for written reflections</h2>
      <p>These provisional estimates apply to optional written responses. The completion and accuracy figures above come from submissions and teacher answer keys.</p>
      {!report.written_estimates.length && <p>No written prompts have been assigned to this batch.</p>}
      {report.written_estimates.map(estimate => <article className="b2b-row" key={estimate.id}>
        <h3>{estimate.title}</h3><p>{estimate.estimated} of {estimate.responses} written responses estimated{estimate.average_percent === null ? '' : ` · Average AI estimate ${estimate.average_percent}%`}</p>
      </article>)}
    </section>
  </div>;
}
