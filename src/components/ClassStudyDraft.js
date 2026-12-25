import { useState } from 'react';
import { ArrowLeft, ArrowRight } from 'lucide-react';
import MathRenderer from './MathRenderer';
import QuestionEditor from './ClassQuestionEditor';
import { ResourceLink } from './CheckpointPractice';

export const kinds = { notes: 'Notes', flashcards: 'Flashcards', quiz: 'Quiz', path: 'Learning path' };
const fields = { flashcards: 'cards', quiz: 'questions', path: 'steps' };
const labels = { flashcards: 'card', quiz: 'question', path: 'step' };
const limits = { flashcards: 80, quiz: 20, path: 50 };
const newItem = kind => ({
  flashcards: { question: '', answer: '' },
  quiz: { prompt: '', options: ['', '', '', ''], correct_index: 0, explanation: '', source: '' },
  path: { title: '', body: '' },
})[kind];

export function blankDraft(kind, material, chapter) {
  return {
    title: chapter ? chapter + ' · ' + kinds[kind] : '', chapter, kind, material_id: material || null,
    content: kind === 'notes' ? { markdown: '' } : { [fields[kind]]: [newItem(kind)] },
  };
}

export function StudyPreview({ item }) {
  const { markdown, cards, steps, questions } = item.content;
  return <div className="class-study-preview">
    {markdown && <MathRenderer content={markdown} />}
    {cards?.map((card, i) => <div className="b2b-row" key={i}>
      <strong>{i + 1}. {card.question}</strong><MathRenderer content={card.answer} />
    </div>)}
    {steps?.map((step, i) => <div className="b2b-row" key={i}>
      <h3>{i + 1}. {step.title}</h3><MathRenderer content={step.body} />
    </div>)}
    {questions?.map((q, i) => <article className="b2b-row" key={i}>
      <strong>{i + 1}. {q.prompt}</strong>
      <ol type="A">{q.options.map((option, j) => <li key={j}>{option}{j === q.correct_index && <b> · Correct answer</b>}</li>)}</ol>
      <MathRenderer content={q.explanation} /><small>{q.source}</small>
    </article>)}
  </div>;
}

function Items({ kind, content, onChange }) {
  if (kind === 'notes') return <label>Notes<textarea required minLength={10} maxLength={40000} rows={12}
    value={content.markdown} onChange={e => onChange({ markdown: e.target.value })} /></label>;
  const key = fields[kind], items = content[key];
  return <>
    {items.map((item, i) => {
      const update = (field, value) => onChange({ [key]: items.map((row, j) => i === j ? { ...row, [field]: value } : row) });
      const remove = items.length > 1 ? () => onChange({ [key]: items.filter((_, j) => i !== j) }) : null;
      if (kind === 'quiz') return <QuestionEditor key={i} question={item} index={i} update={update} remove={remove} />;
      const card = kind === 'flashcards', front = card ? 'question' : 'title', back = card ? 'answer' : 'body';
      return <fieldset key={i} className="b2b-question">
        <legend>{card ? 'Card' : 'Step'} {i + 1}</legend>
        <label>{card ? 'Question' : 'Step title'}<input required minLength={2} maxLength={card ? 2000 : 255}
          value={item[front]} onChange={e => update(front, e.target.value)} /></label>
        <label>{card ? 'Answer' : 'What to study'}<textarea required minLength={card ? 1 : 3} rows={card ? 2 : 5}
          maxLength={card ? 4000 : 8000} value={item[back]} onChange={e => update(back, e.target.value)} /></label>
        {remove && <button className="ci-action" type="button" onClick={remove}>Remove {labels[kind]} {i + 1}</button>}
      </fieldset>;
    })}
    {items.length < limits[kind] && <button type="button" className="ci-action"
      onClick={() => onChange({ [key]: [...items, newItem(kind)] })}>Add {labels[kind]}</button>}
  </>;
}

function localDate(value) {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export default function ClassStudyDraft({ initial, name, sources, busy, error, save, publish, close }) {
  const [draft, setDraft] = useState(initial);
  const [review, setReview] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const source = sources.find(s => s.id === draft.material_id);
  const update = patch => setDraft({ ...draft, ...patch });
  return <section className="b2b-panel">
    <div className="ci-tile-texture" aria-hidden="true" />
    <div className="b2b-row-header">
      <h2>{review ? 'Review before assigning' : kinds[draft.kind] + ' draft'}</h2>
      <button className="ci-action" disabled={busy} onClick={close}>Back to assignments</button>
    </div>
    {review ? <>
      <p>Students in {name} will receive this version. Your original stays in your library.</p>
      <h3>{draft.title}</h3>
      <p>{draft.chapter} · {draft.due_at ? 'Due ' + new Date(draft.due_at).toLocaleString() : 'No deadline'}</p>
      <ResourceLink material={source} />
      <StudyPreview item={draft} />
      <div className="b2b-form">
        <label className="b2b-check"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
          {draft.kind === 'quiz' ? 'I checked the answer keys, explanations and sources.' : 'I checked the content and it is ready for my class.'}</label>
        <div className="b2b-bar">
          <button className="ci-action" disabled={busy} onClick={() => { setReview(false); setConfirmed(false); }}><ArrowLeft size={16} /> Edit draft</button>
          <button className="ci-action ci-action--primary" disabled={busy || !confirmed} onClick={() => publish(draft)}>Assign to {name}</button>
        </div>
      </div>
    </> : <form className="b2b-form" onSubmit={async event => {
      event.preventDefault();
      const preview = event.nativeEvent.submitter?.value === 'review';
      const saved = await save(draft);
      if (saved) {
        setDraft(saved);
        if (preview) setReview(true);
      }
    }}>
      <small>Only you can see the draft. Save it before leaving this page.</small>
      {!!draft.omitted && <p role="status">{draft.omitted} {draft.kind === 'notes' ? 'characters' : 'items'} left out because of format or size limits. Check the selection before assigning.</p>}
      <div className="b2b-inline-fields">
        <label>Assignment title<input required minLength={3} maxLength={180} value={draft.title} onChange={e => update({ title: e.target.value })} /></label>
        <label>Chapter<input required minLength={2} maxLength={120} value={draft.chapter} onChange={e => update({ chapter: e.target.value })} /></label>
        <label>Class resource<select value={draft.material_id || ''} onChange={e => update({ material_id: Number(e.target.value) || null })}>
          <option value="">No linked resource</option>{sources.map(m => <option value={m.id} key={m.id}>{m.title}</option>)}
        </select></label>
        <label>Due date (optional)<input type="datetime-local" value={localDate(draft.due_at)}
          onChange={e => update({ due_at: e.target.value ? new Date(e.target.value).toISOString() : null })} /></label>
      </div>
      <Items kind={draft.kind} content={draft.content} onChange={content => update({ content })} />
      <div className="b2b-bar">
        <button className="ci-action" disabled={busy} value="save">Save draft</button>
        <button className="ci-action ci-action--primary" disabled={busy} value="review">Review assignment <ArrowRight size={16}/></button>
      </div>
    </form>}
    {error && <p role="alert" className="b2b-error">{error}</p>}
  </section>;
}
