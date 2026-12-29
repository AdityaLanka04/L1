import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, Flag } from 'lucide-react';
import { apiRequest } from '../config/api';
import './PaperReview.css';

export function requestsPaperReview(message) {
  if (/\b(?:do not|don't|don’t|without|never)\b.{0,40}\b(?:sav|flag|record|track|updat)/i.test(message)) return false;
  return /\b(?:weak(?:est|ness(?:es)?)?|mistakes?|got wrong|lost marks)\b/i.test(message)
    && /\b(?:exams?|papers?|answers?|questions?|tests?|flag|my weak(?:est|ness(?:es)?)?)\b/i.test(message);
}

function Question({ item, onGrade, busy }) {
  const missed = item.credit !== null && item.credit < 1;
  const state = item.credit === null
    ? item.estimate ? `AI estimate · ${item.estimate}` : 'Ungraded'
    : missed ? 'Flagged' : 'Correct';
  return (
    <li>
      <div className="pr-line">
        <span>{item.filename}{item.number && ` · ${item.number}`}</span>
        <strong>{missed && <Flag size={13} aria-hidden="true" />} {state}</strong>
      </div>
      <p>{item.question}</p>
      {item.note && <small>Review note · {item.note}</small>}
      {item.student && <small>{item.student}</small>}
      {item.mark && <small>Recorded mark · {item.mark}</small>}
      {item.expected && <small>Suggested answer · {item.expected}</small>}
      {item.mistake && (missed || item.estimate === 'incorrect') && <small>Check · {item.mistake}</small>}
      {item.credit === null && (
        <div className="pr-actions">
          <button type="button" disabled={busy} onClick={() => onGrade('missed', item)}>Flag as missed</button>
          <button type="button" disabled={busy} onClick={() => onGrade('correct', item)}>Mark correct</button>
        </div>
      )}
    </li>
  );
}

export default function PaperReview({ review, messageId, onUpdate }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [confirming, setConfirming] = useState(false);
  const grade = async (action, item) => {
    setBusy(true);
    setError('');
    try {
      const result = await apiRequest(`/chat/paper-reviews/${messageId}/grade`, {
        method: 'POST', body: JSON.stringify({ action, paper_id: item?.paper_id, index: item?.index }),
      });
      onUpdate(result);
      setConfirming(false);
      if (!result.paper_review.estimates && filter === 'estimates') setFilter('all');
    } catch (err) {
      setError(err.message || 'Could not save this grade. Please retry.');
    } finally {
      setBusy(false);
    }
  };
  const query = search.trim().toLowerCase();
  const matches = q => filter === 'all' || (filter === 'estimates' ? q.estimate : q.credit !== null && q.credit < 1);
  const topics = review.topics.map(topic => ({
    ...topic,
    visible: topic.questions.filter(q => matches(q) && (!query ||
      [topic.topic, q.number, q.question, q.note, q.filename].some(text => text?.toLowerCase().includes(query)))),
  }));
  const count = topics.reduce((total, topic) => total + topic.visible.length, 0);
  return (
    <section className="ac-paper-report" aria-label="Question paper analysis" aria-busy={busy}>
      <header className="pr-line">
        <strong>{review.topics.length} {review.topics.length === 1 ? 'topic' : 'topics'} · {review.graded} of {review.total} graded</strong>
        {review.missed > 0 && <Link to="/weaknesses">Open Weak Areas</Link>}
      </header>
      {review.files.map((file, index) => file.warning && <small key={index}>{file.filename} · {file.warning}</small>)}
      {review.files.some(file => file.plan) ? (
        <p>Check each note against the paper before grading. A question range in the plan can include different marks. A circle alone does not show whether you attempted a question.</p>
      ) : !review.graded && !review.estimates && <p>Mark only the questions you attempted to identify weak areas.</p>}
      {review.estimates > 0 && <p>Estimated scores combine confirmed grades and AI estimates. Only confirmed grades count toward Weak Areas.</p>}
      {(review.estimates > 0 || review.graded > 0) && <small>Each question counts equally, including partial credit. Ungraded questions are excluded.</small>}
      {(review.estimates > 0 || review.missed > 0) && (
        <div className="pr-actions">
          <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>All questions</button>
          {review.missed > 0 && <button type="button" aria-pressed={filter === 'flagged'} onClick={() => setFilter('flagged')}>Flagged ({review.missed})</button>}
          {review.estimates > 0 && <button type="button" aria-pressed={filter === 'estimates'} onClick={() => setFilter('estimates')}>AI estimates ({review.estimates})</button>}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {review.total > 5 && <div className="pr-actions">
        <input type="search" aria-label="Search questions and review notes"
          placeholder="Find a question, topic or note" value={search} onChange={event => setSearch(event.target.value)} />
        {query && <small role="status">{count} {count === 1 ? 'match' : 'matches'}</small>}
      </div>}
      {topics.map(topic => {
        const { visible } = topic;
        if (!visible.length) return null;
        return (
          <details key={topic.topic}>
            <summary>
              <ChevronDown size={16} aria-hidden="true" />
              <span><strong>{topic.topic}</strong>
                <small>{visible.length !== topic.questions.length && `${visible.length} of `}{topic.questions.length} {topic.questions.length === 1 ? 'question' : 'questions'}
                  {topic.missed > 0 && ` · ${topic.missed} flagged in ${topic.papers_missed} ${topic.papers_missed === 1 ? 'paper' : 'papers'}`}
                  {topic.estimates > 0 && ` · ${topic.estimates} to confirm`}
                </small>
              </span>
              <strong>{topic.estimated_accuracy != null ? `Est. ${topic.estimated_accuracy}%`
                : topic.accuracy == null ? 'Ungraded' : `${topic.accuracy}%`}</strong>
            </summary>
            <div className="pr-line">
              <small>{topic.graded} graded{topic.recurring.length > 0 && ` · Repeated mistakes include ${topic.recurring.join(', ')}`}</small>
              <Link to="/weakness-practice" state={{ topic: topic.topic }}>Practice {topic.topic}</Link>
            </div>
            <ol>{visible.map(q => <Question key={`${q.paper_id}-${q.index}`} item={q} onGrade={grade} busy={busy} />)}</ol>
          </details>
        );
      })}
      {review.estimates > 0 && (
        <div className="pr-actions">
          {confirming ? <>
            <span>Save all {review.estimates} remaining estimates as grades and flag missed questions?</span>
            <button type="button" disabled={busy} onClick={() => grade('confirm_estimates')}>Confirm and save</button>
            <button type="button" disabled={busy} onClick={() => setConfirming(false)}>Cancel</button>
          </> : <button type="button" disabled={busy} onClick={() => setConfirming(true)}>Accept all AI estimates</button>}
        </div>
      )}
    </section>
  );
}
