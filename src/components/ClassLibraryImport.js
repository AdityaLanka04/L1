import { lazy, Suspense, useEffect, useState } from 'react';
import { institution } from '../services/institutionService';

const GraphRenderer = lazy(() => import('./GraphRenderer'));

/* A diagram (Mermaid source) or an https image attached to a checkpoint question. */
export function QuestionFigure({ figure }) {
  if (!figure?.content) return null;
  return <figure className="b2b-figure">
    {figure.kind === 'image'
      ? <img src={figure.content} alt={figure.alt || 'Figure for this question'} loading="lazy" referrerPolicy="no-referrer" />
      : <Suspense fallback={<p role="status">Loading diagram…</p>}><GraphRenderer language="mermaid" content={figure.content} compact /></Suspense>}
    {figure.alt && <figcaption>{figure.alt}</figcaption>}
  </figure>;
}

/* Editor controls for one question's figure. */
export function FigureEditor({ figure, onChange, index }) {
  const kind = figure?.kind || '';
  return <div className="b2b-figure-editor">
    <label>Figure for question {index + 1}<select value={kind} onChange={e => onChange(e.target.value ? { kind: e.target.value, content: figure?.content || '', alt: figure?.alt || '' } : null)}>
      <option value="">No figure</option><option value="image">Image link</option><option value="diagram">Diagram (Mermaid)</option>
    </select></label>
    {kind === 'image' && <><label>Image link (https)<input type="url" required pattern="https://.*" maxLength={1500} value={figure.content} onChange={e => onChange({ ...figure, content: e.target.value })} placeholder="https://…/circuit.png" /></label>
      <label>Describe the image for students who can't see it<input maxLength={300} value={figure.alt} onChange={e => onChange({ ...figure, alt: e.target.value })} /></label></>}
    {kind === 'diagram' && <label>Diagram source<textarea rows={4} required minLength={3} maxLength={8000} value={figure.content} onChange={e => onChange({ ...figure, content: e.target.value })} placeholder={'graph LR\n  A[Battery] --> B[Resistor]'} /></label>}
    {kind && figure?.content?.length >= 3 && <details className="b2b-detail"><summary>Preview figure</summary><QuestionFigure figure={figure} /></details>}
  </div>;
}

const SOURCES = [
  ['question_set', 'Question Bank set', 'question_sets', s => `${s.title} · ${s.choice} multiple-choice, ${s.written} written`],
  ['flashcard_set', 'Flashcard set', 'flashcard_sets', s => `${s.title} · ${s.cards} cards`],
  ['note', 'Note', 'notes', s => s.title],
  ['document', 'ContextHub document', 'documents', s => s.title],
  ['learning_path', 'Learning path', 'learning_paths', s => `${s.title} · ${s.steps} steps`],
  ['knowledge_map', 'Knowledge Map', 'knowledge_maps', s => `${s.title} · ${s.topics} topics`],
  ['slide_deck', 'Slide deck', 'slide_decks', s => s.title],
  ['study_file', 'Study Workspace file', 'study_files', s => s.title],
];

/* Teachers bring their own study material into the class as drafts they review first. */
export default function ClassLibraryImport({ section, onCheckpoint, onLesson, onNotice, onError, onSaved }) {
  const [library, setLibrary] = useState(null), [kind, setKind] = useState('question_set'), [item, setItem] = useState('');
  const [result, setResult] = useState(null), [busy, setBusy] = useState(false);
  const [materials, setMaterials] = useState([]), [material, setMaterial] = useState(''), [genKind, setGenKind] = useState('quiz');
  useEffect(() => { let live = true; setMaterial(''); institution(`/sections/${section}`).then(r => live && setMaterials((r.materials || []).filter(m => m.contexthub))).catch(() => live && setMaterials([])); return () => { live = false; }; }, [section]);
  async function generate(e) {
    e.preventDefault(); if (busy || !material) return;
    setBusy(true); onError(''); setResult(null);
    try { setResult(await institution(`/educator/sections/${section}/generate`, { material_id: Number(material), kind: genKind })); }
    catch (err) { onError(err.message); } finally { setBusy(false); }
  }
  useEffect(() => { let live = true; institution('/educator/library').then(r => live && setLibrary(r)).catch(e => live && onError(e.message)); return () => { live = false; }; }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setResult(null); }, [section]);
  const [, label, key, describe] = SOURCES.find(s => s[0] === kind);
  const items = library?.[key] || [];
  async function bring(e) {
    e.preventDefault(); if (busy || !item) return;
    setBusy(true); onError(''); setResult(null);
    try { setResult(await institution(`/educator/sections/${section}/library-import`, { source_type: kind, source_id: item })); }
    catch (err) { onError(err.message); } finally { setBusy(false); }
  }
  async function saveLessons() {
    if (busy) return; setBusy(true); onError('');
    let saved = 0;
    try {
      for (const lesson of result.lessons) { await institution(`/educator/sections/${section}/lessons`, { ...lesson, status: 'draft' }); saved += 1; }
      setResult({ ...result, lessons: null, lessonsSaved: saved });
      onNotice(`${saved} draft lessons added in order. Review each one, then publish.`);
      onSaved?.();
    } catch (err) { onError(`${saved} of ${result.lessons.length} lessons were added before an error: ${err.message}`); } finally { setBusy(false); }
  }
  async function saveWritten() {
    if (busy) return; setBusy(true); onError('');
    try {
      await institution('/educator/assignments', { ...result.assignment, section_id: Number(section) });
      setResult({ ...result, assignment: null, assignmentSaved: true });
      onNotice('Written questions saved as a draft assignment. Review the model answers, then publish it from Assignments.');
    } catch (err) { onError(err.message); } finally { setBusy(false); }
  }
  return <details className="b2b-detail b2b-library-import">
    <summary>Import from my library or generate from class material</summary>
    <p>Bring your Question Bank sets, flashcards, notes, ContextHub documents, learning paths, Knowledge Maps, slide decks or Study Workspace files into this class. You get editable drafts; students see nothing until you review and publish.</p>
    {!library ? <p role="status">Loading your library…</p> : <form className="b2b-form" onSubmit={bring}>
      <div className="b2b-inline-fields">
        <label>Type<select value={kind} onChange={e => { setKind(e.target.value); setItem(''); setResult(null); }}>{SOURCES.map(([k, l, listKey]) => <option key={k} value={k}>{l} ({(library[listKey] || []).length})</option>)}</select></label>
        <label>{label}<select required value={item} onChange={e => { setItem(e.target.value); setResult(null); }}><option value="">{items.length ? 'Choose an item' : 'Nothing saved yet'}</option>{items.map(s => <option key={s.id} value={s.id}>{describe(s)}</option>)}</select></label>
      </div>
      <button disabled={busy || !item} className="ci-action ci-action--primary">{busy ? 'Preparing drafts…' : 'Prepare drafts'}</button>
    </form>}
    <form className="b2b-form b2b-generate" onSubmit={generate}>
      <h4>Or generate from a class material</h4>
      <p className="b2b-note">AI drafts study material using only the text of the file or link you choose. Check every fact and answer key before publishing.</p>
      <div className="b2b-inline-fields">
        <label>Class material<select required value={material} onChange={e => { setMaterial(e.target.value); setResult(null); }}><option value="">{materials.length ? 'Choose a material' : 'No readable materials in this class'}</option>{materials.map(m => <option key={m.id} value={m.id}>{m.title}</option>)}</select></label>
        <label>Make<select value={genKind} onChange={e => { setGenKind(e.target.value); setResult(null); }}><option value="quiz">A quiz (checkpoint)</option><option value="notes">Study notes (lesson)</option><option value="flashcards">Flashcards (review lesson)</option><option value="path">A learning path (ordered lessons)</option></select></label>
      </div>
      <button disabled={busy || !material} className="ci-action ci-action--primary">{busy ? 'Generating…' : 'Generate draft'}</button>
    </form>
    {result && <div className="b2b-import-result" role="region" aria-label="Import drafts">
      {result.checkpoint && <div className="b2b-row b2b-row-header"><div><strong>Checkpoint · {result.checkpoint.questions.length} questions</strong><small>{result.checkpoint.questions.filter(q => q.figure).length ? `${result.checkpoint.questions.filter(q => q.figure).length} with diagrams or images kept` : 'Answer keys matched to options'}</small></div><button type="button" className="ci-action" onClick={() => { onCheckpoint(result.checkpoint); setResult({ ...result, checkpoint: null }); }}>Review checkpoint</button></div>}
      {result.assignment && <div className="b2b-row b2b-row-header"><div><strong>Written assignment · {result.assignment.description.split('\n').filter(l => /^\d+\. /.test(l)).length} questions</strong><small>Model answers go into the private rubric</small></div><button type="button" disabled={busy} className="ci-action" onClick={saveWritten}>Save as draft assignment</button></div>}
      {result.assignmentSaved && <p className="b2b-note">Written assignment saved as a draft.</p>}
      {result.lesson && <div className="b2b-row b2b-row-header"><div><strong>Lesson · {result.lesson.title}</strong><small>About {result.lesson.minutes} minutes of reading</small></div><button type="button" className="ci-action" onClick={() => { onLesson(result.lesson); setResult({ ...result, lesson: null }); }}>Review lesson</button></div>}
      {result.lessons && <div className="b2b-row b2b-row-header"><div><strong>{result.sequence_title} · {result.lessons.length} lessons in order</strong><small>{result.lessons.map(l => l.title).slice(0, 4).join(' → ')}{result.lessons.length > 4 ? ' → …' : ''}</small></div><button type="button" disabled={busy} className="ci-action" onClick={saveLessons}>Add as draft lessons</button></div>}
      {result.lessonsSaved > 0 && <p className="b2b-note">{result.lessonsSaved} draft lessons added. They stay hidden from students until you publish them.</p>}
      {result.skipped?.length > 0 && <details className="b2b-detail"><summary>Not imported ({result.skipped.length})</summary><ul className="b2b-people">{result.skipped.map((s, i) => <li key={i}><span className="b2b-person"><strong>{s.prompt}</strong><small>{s.reason}</small></span></li>)}</ul></details>}
    </div>}
  </details>;
}
