import { useEffect, useRef, useState } from 'react';
import { ArrowRight, BookOpen, Check, RotateCcw } from 'lucide-react';
import { QuestionFigure } from './ClassLibraryImport';
import AnswerFeedback from './AnswerFeedback';
import useScopedAccountDraft from '../hooks/useScopedAccountDraft';
import { downloadInstitution, institution } from '../services/institutionService';

const confidenceLabels = ['Not sure yet', 'Getting there', 'Confident'];
const pendingStates = new Set(['queued', 'preparing', 'running', 'retrying']);

export function ResourceLink({ material }) {
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  if (!material) return null;
  if (material.path) return <div>
    <button type="button" className="ci-action" disabled={loading} onClick={async () => {
      setError('');
      setLoading(true);
      try { await downloadInstitution(material.path, material.filename || material.title); }
      catch { setError('The resource could not be opened. Try downloading it again.'); }
      finally { setLoading(false); }
    }}><BookOpen size={16} aria-hidden="true" /> {loading ? 'Opening resource…' : `Download ${material.title}`}</button>
    {error && <p role="alert" className="b2b-error">{error}</p>}
  </div>;
  if (!/^https?:\/\//i.test(material.url || '')) return null;
  return <a className="ci-action" href={material.url} target="_blank" rel="noreferrer"><BookOpen size={16} aria-hidden="true" /> {material.title} ↗</a>;
}

function Choices({ question, name, value, onChange }) {
  return <div className="b2b-pilot-choices">
    <QuestionFigure figure={question.figure} />
    {question.options.map((option, i) => <label key={i} className="b2b-check">
      <input type="radio" name={name} required value={i} checked={value === String(i)} onChange={e => onChange(e.target.value)} />
      {option}
    </label>)}
  </div>;
}

export default function CheckpointPractice({ checkpoint, busy, act, retryOnOpen, refresh }) {
  const { id, title, material, attempt, written_prompt: writtenPrompt } = checkpoint;
  const [answers, setAnswers] = useScopedAccountDraft(`checkpoint:${id}:answers`, {});
  const [confidence, setConfidence] = useScopedAccountDraft(`checkpoint:${id}:confidence`, {});
  const [written, setWritten] = useScopedAccountDraft(`checkpoint:${id}:written`, '');
  const [retryAnswers, setRetryAnswers] = useScopedAccountDraft(`checkpoint:${id}:retry`, {});
  const [showRetry, setShowRetry] = useState(retryOnOpen);
  const [focusResult, setFocusResult] = useState(false);
  const focusTarget = useRef(null);
  const estimate = attempt?.written_estimate;
  const pendingEstimate = pendingStates.has(estimate?.status);

  useEffect(() => {
    if (!pendingEstimate) return;
    const interval = setInterval(() => refresh().catch(() => {}), 4000);
    return () => clearInterval(interval);
  }, [pendingEstimate, refresh]);

  useEffect(() => {
    if (retryOnOpen) setShowRetry(true);
  }, [retryOnOpen]);

  useEffect(() => {
    if (focusResult) {
      focusTarget.current?.focus();
      setFocusResult(false);
    }
  }, [focusResult, attempt, showRetry]);

  if (!attempt) return <form className="b2b-form b2b-practice-form" onSubmit={async event => {
    event.preventDefault();
    const saved = await act(() => institution(`/student/checkpoints/${id}/submit`, {
      answers: checkpoint.questions.map((_, i) => Number(answers[i])),
      confidence: checkpoint.questions.map((_, i) => Number(confidence[i])),
      written_response: written.trim() || null,
    }), 'Practice submitted.');
    if (saved) setFocusResult(true);
  }}>
    <div><h3>{title}</h3><p className="b2b-practice-meta">{checkpoint.concept} · {checkpoint.questions.length} {checkpoint.questions.length === 1 ? 'question' : 'questions'}</p></div>
    <ResourceLink material={material} />
    {checkpoint.questions.map((question, i) => <fieldset className="b2b-question" key={i}>
      <legend>{i + 1}. {question.prompt}</legend>
      <Choices question={question} name={`checkpoint-${id}-${i}`} value={answers[i]} onChange={choice => setAnswers({ ...answers, [i]: choice })} />
      <label>How sure are you?<select required value={confidence[i] || ''} onChange={e => setConfidence({ ...confidence, [i]: e.target.value })}>
        <option value="">Choose confidence</option>{confidenceLabels.map((label, j) => <option key={label} value={j + 1}>{label}</option>)}
      </select></label>
    </fieldset>)}
    {writtenPrompt && <label>Optional written reflection <span>{writtenPrompt}</span>
      <textarea rows={4} minLength={10} maxLength={5000} value={written} onChange={e => setWritten(e.target.value)} />
    </label>}
    <button disabled={busy} className="ci-action ci-action--primary">{busy ? 'Checking…' : 'Submit practice'} <ArrowRight size={16} aria-hidden="true" /></button>
  </form>;

  const missed = attempt.results.map((result, i) => ({ ...result, i })).filter(result => !result.is_correct);
  const correct = attempt.results.map((result, i) => ({ ...result, i })).filter(result => result.is_correct);
  const canRetry = missed.length > 0 && checkpoint.status === 'published' && !attempt.retry;
  const retryCorrect = attempt.retry?.results.filter(result => result.is_correct).length;

  function review(result) {
    const retried = attempt.retry?.results.find(row => row.question_index === result.i);
    return <article className="b2b-pilot-review" key={result.i}>
      <h4>{result.i + 1}. {result.prompt}</h4>
      <QuestionFigure figure={result.figure} />
      <dl className="b2b-pilot-evidence">
        <div><dt>Your answer</dt><dd>{result.options[result.chosen_index]}</dd></div>
        {!result.is_correct && <div><dt>Correct answer</dt><dd>{result.options[result.correct_index]}</dd></div>}
        {retried && <div><dt>Retry {retried.is_correct ? '· correct' : '· review again'}</dt><dd>{result.options[retried.chosen_index]}</dd></div>}
      </dl>
      <p>{result.explanation}</p>
      <p className="b2b-source">{result.source}</p>
      <ResourceLink material={material} />
    </article>;
  }

  return <div className="b2b-practice-results">
    <h3 ref={showRetry && canRetry ? null : focusTarget} tabIndex={-1}>{title}</h3>
    <p className="b2b-practice-meta">First attempt · <strong>{correct.length} of {attempt.results.length} correct · {attempt.score_percent}%</strong></p>
    {attempt.retry && <p className="b2b-success" role="status"><Check size={15} aria-hidden="true" /> Retry complete · {retryCorrect} of {missed.length} missed questions corrected</p>}
    {missed.length ? <section aria-label="Review mistakes"><h4>Review what you missed</h4>{missed.map(review)}</section>
      : <p>Every answer matched your teacher’s key.</p>}
    {canRetry && !showRetry && <button type="button" className="ci-action ci-action--primary" onClick={() => { setShowRetry(true); setFocusResult(true); }}>
      <RotateCcw size={16} aria-hidden="true" /> Retry missed questions
    </button>}
    {canRetry && showRetry && <form className="b2b-form b2b-pilot-retry" onSubmit={async event => {
      event.preventDefault();
      const saved = await act(() => institution(`/student/checkpoints/${id}/retry`, { answers: missed.map(result => Number(retryAnswers[result.i])) }), 'Retry saved.');
      if (saved) { setShowRetry(false); setFocusResult(true); }
    }}>
      <h4 tabIndex={-1} ref={focusTarget}>Retry missed questions</h4>
      {missed.map(result => <fieldset className="b2b-question" key={result.i}><legend>{result.i + 1}. {result.prompt}</legend>
        <Choices question={result} name={`retry-${id}-${result.i}`} value={retryAnswers[result.i]} onChange={choice => setRetryAnswers({ ...retryAnswers, [result.i]: choice })} />
      </fieldset>)}
      <button className="ci-action ci-action--primary" disabled={busy}>Submit retry</button>
    </form>}
    {!!correct.length && <details className="b2b-detail"><summary>Review correct answers</summary>{correct.map(review)}</details>}
    {attempt.written_response && <section className="b2b-pilot-review" aria-label="Written reflection">
      <h4>Written reflection</h4>
      <p>{writtenPrompt}</p><p>{attempt.written_response}</p>
      {estimate?.result ? <div className="b2b-pilot-estimate">
        <strong>AI estimate · {estimate.result.score_percent}%</strong>
        <p>{estimate.result.feedback}</p>
      </div> : pendingEstimate ? <p role="status">Preparing your AI feedback…</p> : <>
        {estimate && <p role="status">AI feedback is currently unavailable. Your response is saved.</p>}
        {checkpoint.status === 'published' && <button className="ci-action" disabled={busy} onClick={() => act(
          () => institution(`/student/checkpoints/${id}/estimate`, {}), 'AI feedback requested.',
        )}>{estimate ? 'Try AI feedback again' : 'Get AI feedback'}</button>}
      </>}
    </section>}
    <AnswerFeedback resourceType="checkpoint_attempt" resourceId={attempt.id} sources={attempt.results.map(result => ({ source_label: result.source }))} />
  </div>;
}
