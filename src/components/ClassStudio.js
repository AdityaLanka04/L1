import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowRight, MessageCircle, Upload } from 'lucide-react';
import { apiRequest } from '../config/api';
import { institution } from '../services/institutionService';
import ClassStudyDraft, { blankDraft, kinds, StudyPreview } from './ClassStudyDraft';
import { ResourceLink } from './CheckpointPractice';
import MathRenderer from './MathRenderer';

function CourseTutor({ sources, busy, start }) {
  const [params] = useSearchParams();
  const [ids, setIds] = useState(() => sources.filter(s => String(s.id) === params.get('material')).map(s => s.id));
  return <section className="b2b-panel">
    <div className="ci-tile-texture" aria-hidden="true" />
    <h2>Course Tutor</h2>
    <p>Ask about published lessons, study assignments and readable class resources. Your chat stays private.</p>
    {!!sources.length && <div className="b2b-form">
      <details className="b2b-detail">
        <summary>{ids.length ? ids.length + ' selected' : 'Use all class sources'} · Choose resources</summary>
        {sources.map(s => <label className="b2b-check b2b-row" key={s.id}>
          <input type="checkbox" checked={ids.includes(s.id)} onChange={e => setIds(e.target.checked ? [...ids, s.id] : ids.filter(id => id !== s.id))} />{s.title}
        </label>)}
      </details>
    </div>}
    <button className="ci-action ci-action--primary" disabled={busy} onClick={() => start(ids)}><MessageCircle size={16}/> Start private chat</button>
  </section>;
}

function CreateStudy({ section, data, busy, run, setDraft, uploaded, generate }) {
  const [mode, setMode] = useState('Class resource');
  const [kind, setKind] = useState('notes');
  const [source, setSource] = useState('');
  const [chapter, setChapter] = useState('');
  const [title, setTitle] = useState('');
  const [library, setLibrary] = useState(null);
  const [item, setItem] = useState('');
  const [file, setFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const material = data.sources.find(s => String(s.id) === source);
  const select = row => { setSource(String(row?.id || '')); setChapter((row?.title || '').slice(0, 120)); };
  async function submit(e) {
    e.preventDefault();
    if (mode === 'My library') {
      await run(async () => setDraft(await institution(`/sections/${section}/studio/library/${item}`)));
    } else if (mode === 'Write my own') {
      setDraft(blankDraft(kind, null, chapter));
    } else if (uploading) {
      await run(async () => {
        const body = new FormData();
        body.append('file', file);
        body.append('title', title);
        const result = await apiRequest(`/institution/educator/sections/${section}/materials/upload`, { method: 'POST', body });
        const row = { ...result, path: `/files/sections/${section}/materials/${result.id}`, filename: file.name };
        uploaded(row);
        select(row);
        setUploading(false);
        setFile(null);
        setTitle('');
      }, 'Resource published. Choose what to create from it.');
    } else {
      await generate({ kind, chapter, material_id: material.id });
    }
  }
  return <section className="b2b-panel">
    <div className="ci-tile-texture" aria-hidden="true" />
    <h2>Create a study assignment</h2>
    <nav className="b2b-learning-nav" aria-label="Start from">
      {['Class resource', 'My library', 'Write my own'].map(label => <button key={label} disabled={busy} aria-pressed={mode === label}
        onClick={() => {
          setMode(label);
          if (label === 'My library' && !library) run(async () => setLibrary(await institution(`/sections/${section}/studio/library`)));
        }}>{label}</button>)}
    </nav>
    <form className="b2b-form" onSubmit={submit}>
      {mode === 'My library' ? <>
        <p>Review a copy before sharing it. Later edits to your personal item stay private.</p>
        {library?.length ? <label>Personal item<select required value={item} onChange={e => setItem(e.target.value)}>
          <option value="">Choose an item</option>
          {[...new Set(library.map(row => row.label))].map(label => <optgroup key={label} label={label}>
            {library.filter(row => row.label === label).map(row => <option key={row.id} value={row.type + '/' + row.id}>{row.title}</option>)}
          </optgroup>)}
        </select></label> : library && <p>No saved items yet. <Link className="b2b-link" to="/educator/tools">Open personal tools</Link></p>}
      </> : <>
        {mode === 'Class resource' && <>
          {uploading ? <>
            <label>Resource title<input required minLength={3} maxLength={180} value={title} onChange={e => setTitle(e.target.value)}/></label>
            <label>Chapter file<input type="file" required accept=".pdf,.docx,.pptx,.txt,.md,.csv" onChange={e => {
              const next = e.target.files[0];
              setFile(next);
              if (!title && next) setTitle(next.name.replace(/\.[^.]+$/, '').slice(0, 180));
            }}/></label>
            <small>Students can open the resource as soon as you publish it. The assignment stays private until you review and assign it.</small>
          </> : <>
            {!!data.sources.length && <label>Published resource<select required value={source} onChange={e => select(data.sources.find(r => String(r.id) === e.target.value))}>
              <option value="">Choose a class resource</option>
              {data.sources.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}
            </select></label>}
            <div className="b2b-bar">
              <button type="button" className="ci-action" disabled={busy} onClick={() => setUploading(true)}><Upload size={16}/> Upload resource</button>
              <ResourceLink material={material}/>
            </div>
          </>}
        </>}
        {(mode === 'Write my own' || (!uploading && material)) && <div className="b2b-inline-fields">
          <label>Format<select value={kind} onChange={e => setKind(e.target.value)}>
            {Object.entries(kinds).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
          </select></label>
          <label>Chapter or topic<input required minLength={2} maxLength={120} value={chapter} onChange={e => setChapter(e.target.value)}/></label>
        </div>}
      </>}
      {mode === 'Class resource' && uploading ? <div className="b2b-bar">
        <button className="ci-action ci-action--primary" disabled={busy}>Publish resource</button>
        <button className="ci-action" type="button" disabled={busy} onClick={() => setUploading(false)}>Cancel</button>
      </div> : (mode === 'Write my own' || (mode === 'My library' ? !!library?.length : material)) &&
        <button className="ci-action ci-action--primary" disabled={busy}>
          {mode === 'Write my own' ? 'Start draft' : mode === 'My library' ? 'Open review copy' : 'Generate draft with AI'} <ArrowRight size={16}/>
        </button>}
    </form>
  </section>;
}

function StudyReader({ item, start, busy, run, base, update, refresh }) {
  const navigate = useNavigate();
  const items = item.content.cards || item.content.steps || [item.content.markdown];
  const [index, setIndex] = useState(item.completed ? 0 : item.steps);
  const [shown, setShown] = useState(false);
  const card = item.kind === 'flashcards';
  const step = items[index];
  const last = index === items.length - 1;
  const next = () => run(async () => {
    if (index === item.steps && !item.completed) {
      const result = await institution(base + '/' + item.id + '/progress', { step: index + 1 });
      update({ ...item, ...result });
      if (result.completed) await refresh();
    }
    if (!last) { setIndex(i => i + 1); setShown(false); }
  });
  return <section className="b2b-panel">
    <div className="ci-tile-texture" aria-hidden="true" />
    <div className="b2b-row-header"><small>{kinds[item.kind]} · {item.chapter}</small><span className="b2b-status">
      {item.completed ? 'Completed' : item.steps + ' of ' + items.length + ' completed'}</span></div>
    <h2>{item.title}</h2>
    <div className="class-study-preview b2b-row">
      {item.kind === 'notes' ? <MathRenderer content={step}/> : <>
        <small>{card ? 'Card' : 'Step'} {index + 1} of {items.length}</small>
        <h3>{card ? step.question : step.title}</h3>
        {card && !shown ? <button className="ci-action" onClick={() => setShown(true)}>Show answer</button>
          : <MathRenderer content={card ? step.answer : step.body}/>}
      </>}
    </div>
    <div className="b2b-bar">
      {index > 0 && <button disabled={busy} className="ci-action" onClick={() => { setIndex(index - 1); setShown(false); }}>Previous</button>}
      {item.completed && last ? <Link className="ci-action ci-action--primary" to="?view=My+plan">Back to my plan</Link>
        : (!card || shown) && <button className="ci-action ci-action--primary" disabled={busy} onClick={next}>
          {last ? 'Mark complete' : card ? 'Next card' : 'Complete step'} <ArrowRight size={16}/></button>}
    </div>
    <p>Only your progress and completion are shared with your teacher.</p>
    <div className="b2b-bar">
      <ResourceLink material={item.source}/>
      <button className="ci-action" disabled={busy} onClick={() => start(item.source ? [item.source.id] : [], item.id)}>Ask Course Tutor</button>
      <button className="ci-action" disabled={busy} onClick={() => run(async () => {
        const saved = await institution(base + '/' + item.id + '/copy', {});
        navigate(saved.url);
      })}>Save a private copy</button>
    </div>
  </section>;
}

export default function ClassStudio({ section, name, teacher, refresh }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const base = '/sections/' + section + '/studio';
  const [data, setData] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [reload, setReload] = useState(0);
  const [job, setJob] = useState(null);
  const top = useRef(null);
  const itemId = params.get('item');
  const isTutor = params.has('tutor');
  const route = `?section=${section}&view=Study`;
  const path = id => base + '/drafts/' + id;
  useEffect(() => {
    let active = true;
    institution(base).then(result => { if (active) setData(result); }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [base, reload]);
  useEffect(() => {
    if (!job) return;
    let active = true, timer;
    async function poll() {
      try {
        const result = await apiRequest('/study/jobs/' + job);
        if (!active) return;
        if (['failed', 'cancelled'].includes(result.status)) throw new Error(result.error || 'Generation stopped. Try again or write a draft.');
        if (result.status === 'completed') {
          const saved = await institution(base);
          if (!active) return;
          setData(saved);
          setDraft(saved.activities.find(a => a.id === result.result.draft_id) || null);
          setNotice('AI draft saved. Check the facts and source before assigning.');
          setJob(null);
        } else {
          setNotice('Preparing a private draft. ' + (result.message || ''));
          timer = setTimeout(poll, 1800);
        }
      } catch (e) { if (active) { setError(e.message); setNotice(''); setJob(null); } }
    }
    poll();
    return () => { active = false; clearTimeout(timer); };
  }, [base, job]);
  useEffect(() => {
    if (draft || itemId || isTutor) top.current?.scrollIntoView({ block: 'start' });
  }, [draft, itemId, isTutor, Boolean(data)]);
  const run = async (work, message = '') => {
    if (busy) return;
    setBusy(true); setNotice(''); setError('');
    try {
      const value = await work();
      if (message) setNotice(message);
      return value;
    } catch (e) {
      setError(e.responseBody?.detail?.[0]?.msg || e.message);
      if (!draft) top.current?.scrollIntoView({ block: 'start' });
    } finally { setBusy(false); }
  };
  const start = (material_ids, study_id = null) => run(async () => {
    const chat = await institution('/sections/' + section + '/tutor', { material_ids, study_id });
    // The numeric ID is available immediately, even before chat history loads.
    navigate('/ai-chat/' + chat.id);
  });
  const update = row => setData(prev => ({ ...prev, activities: [row, ...prev.activities.filter(a => a.id !== row.id)] }));
  const selected = data?.activities.find(a => String(a.id) === itemId);
  const save = ({ id, title, chapter, kind, content, material_id, revision, due_at }) => run(async () => {
    const row = await institution(id ? path(id) : base + '/drafts', { title, chapter, kind, content, material_id, revision, due_at }, id ? 'PUT' : 'POST');
    update(row);
    top.current?.scrollIntoView({ block: 'start' });
    return row;
  }, 'Draft saved privately.');
  const publish = row => run(async () => {
    const result = await institution(path(row.id) + '/publish', { reviewed: true, revision: row.revision });
    setDraft(null);
    setReload(r => r + 1);
    await refresh();
    top.current?.scrollIntoView({ block: 'start' });
    return result;
  }, 'Assigned to ' + name + '. Students can start from their plan.');
  if (!data) return error ? <p role="alert">{error} <button className="ci-action" onClick={() => { setError(''); setReload(n => n + 1); }}>Retry</button></p> : <p role="status">Loading assignments…</p>;
  return <div ref={top} className="class-study">
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {!draft && error && <p role="alert" className="b2b-error">{error}</p>}
    {draft ? <ClassStudyDraft initial={draft} name={name} sources={data.sources} busy={busy} error={error} save={save} publish={publish}
      close={() => { setDraft(null); setNotice(''); setError(''); }}/> : <>
      <div className="b2b-bar">
        {(itemId || isTutor) && <Link className="ci-action" to={route}>All study assignments</Link>}
        {!isTutor && !itemId && <Link className="ci-action" to={route + '&tutor=1'}><MessageCircle size={16}/> Course Tutor</Link>}
        {teacher && <Link className="ci-action" to={`?section=${section}&view=Batch+report`}>View class results</Link>}
      </div>
      {isTutor ? <CourseTutor sources={data.sources} start={start} busy={busy}/> : itemId && !teacher ?
        selected ? <StudyReader key={selected.id} item={selected} base={base} busy={busy} start={start} run={run} update={update} refresh={refresh}/> :
          <p>This assignment is no longer available.</p> : <>
        {teacher && <CreateStudy section={section} data={data} busy={busy || !!job} run={run} setDraft={setDraft}
          uploaded={row => setData(prev => ({ ...prev, sources: [row, ...prev.sources] }))}
          generate={payload => run(async () => setJob((await institution(base + '/generate', payload)).job_id))}/>}
        <section className="b2b-panel">
          <div className="ci-tile-texture" aria-hidden="true" />
          <h2>{teacher ? 'Drafts and assigned work' : 'Study assignments'}</h2>
          {!data.activities.length && <p>{teacher ? 'Saved drafts and assigned study materials appear here.' : 'Your teacher has not assigned notes, cards or a path yet.'}</p>}
          {data.activities.map(row => <article className="b2b-row" key={row.id}>
            <div className="b2b-row-header"><div>
              <h3>{row.title}</h3>
              <small>{kinds[row.kind]} · {row.chapter}{row.due_at && ' · Due ' + new Date(row.due_at).toLocaleString()}</small>
            </div>
            {teacher ? <span className="b2b-status">{row.status === 'draft' ? 'Private draft' : 'Assigned'}</span> :
              <Link className="ci-action" to={route + '&item=' + row.id}>{row.completed ? 'Review' : row.steps ? 'Continue' : 'Start'} <ArrowRight size={16}/></Link>}</div>
            {teacher && <>
              {row.status === 'published' && <details className="b2b-detail"><summary>View assigned version</summary><StudyPreview item={row}/></details>}
              <div className="b2b-actions">
                <button className="ci-action" disabled={busy || !!job} onClick={() => {
                  setNotice(''); setError('');
                  setDraft(row.status === 'draft' ? row : { ...row, id: undefined, revision: 0, due_at: null });
                }}>{row.status === 'draft' ? 'Open draft' : 'Create revised copy'}</button>
                <button className="ci-action" disabled={busy} onClick={() => {
                  if (window.confirm('Archive “' + row.title + '”? It will disappear from active work.')) run(async () => {
                    await institution(base + '/' + row.id + '/archive', {});
                    setReload(n => n + 1);
                  }, 'Archived.');
                }}>Archive</button>
              </div>
            </>}
          </article>)}
          <p>Assigned quizzes appear in <Link className="b2b-link" to={`?section=${section}&view=Checkpoints`}>{teacher ? 'Checkpoints' : 'Practice'}</Link>.</p>
        </section>
      </>}
    </>}
  </div>;
}
