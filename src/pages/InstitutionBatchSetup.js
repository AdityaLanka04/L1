import QuestionEditor from '../components/ClassQuestionEditor';
import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Copy } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import InstitutionPortalShell from '../components/InstitutionPortalShell';
import { apiRequest } from '../config/api';
import useScopedAccountDraft from '../hooks/useScopedAccountDraft';
import { institution, parseRoster } from '../services/institutionService';

const stages = ['Batch', 'Students', 'Resource', 'Practice'];
const emptyQuestion = () => ({ prompt: '', options: ['', '', '', ''], correct_index: 0, explanation: '', source: '' });
const newDraft = { step: 0, section: null, material: null, practice: null, published: null, key: null };
const blankPractice = { title: '', concept: '', due: '', questions: [emptyQuestion()], written: false, written_prompt: '', written_rubric: '' };

function InvitationLinks({ links }) {
  const [copied, setCopied] = useState('');
  const [error, setError] = useState('');
  const id = useId();
  if (!links.length) return null;
  return <section className="b2b-pilot-invitations" aria-labelledby={id}>
    <h3 id={id}>Invitation links</h3>
    <p>Share each link privately with its student. Each link works with the listed email and expires after seven days.</p>
    {links.map(({ email, path }) => {
      const url = new URL(path, window.location.origin).href;
      return <div key={email} className="b2b-pilot-invite">
        <label className="b2b-field">{email}<input readOnly value={url} onFocus={e => e.target.select()} /></label>
        <button type="button" className="ci-action" onClick={async () => {
          try { await navigator.clipboard.writeText(url); setError(''); setCopied(email); }
          catch { setError('Select and copy the link from the field above.'); }
        }}><Copy size={15} aria-hidden="true" />{copied === email ? 'Copied' : 'Copy link'}</button>
      </div>;
    })}
    {error && <p role="status">{error}</p>}
  </section>;
}

export default function InstitutionBatchSetup() {
  const [params] = useSearchParams();
  const fromSection = params.get('section');
  const [saved, setSaved] = useScopedAccountDraft(`coaching-batch-setup:${fromSection || 'new'}`, newDraft);
  const [setup, setSetup] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [classroom, setClassroom] = useState(null);
  const [invitations, setInvitations] = useState([]);
  const [mode, setMode] = useState(params.has('section') ? 'existing' : 'new');
  const [companyId, setCompanyId] = useState('');
  const [sectionId, setSectionId] = useState(params.get('section') || '');
  const [batch, setBatch] = useState({ name: '', title: '', code: '' });
  const [students, setStudents] = useState([]);
  const [emails, setEmails] = useState('');
  const [links, setLinks] = useState([]);
  const [resourceMode, setResourceMode] = useState('link');
  const [resource, setResource] = useState({ id: '', title: '', url: '' });
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const heading = useRef(null);

  const { section, step, material, published } = saved;
  const practice = saved.practice || blankPractice;
  const companies = setup?.companies || [];
  const company = companies.find(c => String(c.id) === (section?.companyId || companyId));
  const available = company?.students.filter(s => !classroom?.roster?.some(r => r.student.id === s.id)) || [];
  const classes = dashboard?.class_health || [];

  async function loadSetup() {
    setLoading(true);
    setError('');
    try {
      const [nextSetup, nextDashboard] = await Promise.all([
        institution('/educator/class-setup'), institution('/educator/dashboard'),
      ]);
      setSetup(nextSetup);
      setDashboard(nextDashboard);
      if (fromSection && params.get('start') === 'practice' && !saved.section) {
        const target = nextDashboard.class_health.find(row => String(row.section_id) === fromSection);
        if (target) {
          setSaved({ ...newDraft, step: 2, section: {
            id: target.section_id, name: target.section_name, companyId: String(target.organization_id),
          } });
        }
      }
      setCompanyId(id => id || String(nextSetup.companies[0]?.id || ''));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadSetup(); }, []);

  useEffect(() => {
    if (!section) return;
    let active = true;
    setClassroom(null);
    Promise.all([
      institution(`/sections/${section.id}/learning`),
      institution(`/educator/sections/${section.id}/invitations`),
      institution(`/sections/${section.id}`),
    ]).then(([data, invites, details]) => {
      if (!active) return;
      setClassroom({ ...data, roster: details.roster });
      setInvitations(invites);
      if (params.get('start') === 'practice' && data.sources.length) {
        setResourceMode('existing');
        setResource(current => ({ ...current, id: String(data.sources[0].id) }));
      }
    }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [section?.id]);

  useEffect(() => { heading.current?.focus(); }, [step, published]);

  async function run(action) {
    if (busy) return;
    setBusy(true);
    setError('');
    try { await action(); }
    catch (err) {
      const details = err.responseBody?.detail;
      setError(Array.isArray(details) ? details.map(detail => detail.msg).join(' ') : err.message);
    } finally { setBusy(false); }
  }

  function move(next) {
    setError('');
    setSaved(previous => ({ ...previous, step: next }));
  }

  function reset() {
    if (section) {
      setSectionId(String(section.id));
      setMode('existing');
    }
    setSaved(newDraft);
    setStudents([]);
    setEmails('');
    setLinks([]);
    setFile(null);
    setResource({ id: '', title: '', url: '' });
    setInvitations([]);
    setError('');
    loadSetup();
  }

  async function saveBatch() {
    if (mode === 'existing') {
      const selected = classes.find(row => String(row.section_id) === sectionId);
      const data = await institution(`/sections/${selected.section_id}/learning`);
      const company = companies.find(row => row.id === data.section.organization_id);
      setSaved(previous => ({ ...previous, step: 1, section: { id: selected.section_id, name: selected.section_name, companyId: String(company?.id || '') } }));
      return;
    }
    const created = await institution(`/companies/${companyId}/sections`, { ...batch, instructor_id: setup.instructor_id });
    setSaved(previous => ({ ...previous, step: 1, section: { id: created.id, name: batch.name.trim(), companyId } }));
  }

  async function saveRoster() {
    if (emails.trim() || students.length) {
      const result = await institution(`/educator/sections/${section.id}/roster`, {
        emails: emails.trim() ? parseRoster(emails.replace(/[,;]+/g, '\n')) : [],
        student_ids: students,
      });
      setLinks(previous => [...previous, ...result.invitations]);
      setEmails('');
      setStudents([]);
      const enrolled = await institution(`/sections/${section.id}/learning`).catch(() => null);
      if (enrolled) setClassroom(current => ({ ...current, ...enrolled }));
    }
    move(2);
  }

  async function saveResource() {
    let selected;
    if (resourceMode === 'existing') {
      selected = classroom?.sources.find(source => String(source.id) === resource.id);
      if (!selected) throw new Error('Choose a published resource.');
    } else if (resourceMode === 'upload') {
      const form = new FormData();
      form.append('title', resource.title);
      form.append('file', file);
      selected = await apiRequest(`/institution/educator/sections/${section.id}/materials/upload`, { method: 'POST', body: form });
    } else {
      selected = await institution(`/educator/sections/${section.id}/materials`, { title: resource.title, material_type: 'link', source_url: resource.url });
    }
    setSaved(previous => ({ ...previous, material: { id: selected.id, title: selected.title }, step: 3 }));
    setFile(null);
  }

  function updatePractice(field, value) {
    setSaved(previous => ({ ...previous, practice: { ...practice, [field]: value } }));
  }

  async function publish() {
    const key = saved.key || crypto.randomUUID();
    if (!saved.key) setSaved(previous => ({ ...previous, key }));
    const result = await institution(`/educator/sections/${section.id}/checkpoints?publish=true&launch_key=${key}`, {
      title: practice.title, concept: practice.concept, material_id: material.id,
      due_at: practice.due ? new Date(practice.due).toISOString() : null,
      questions: practice.questions.map(question => ({ ...question, options: question.options.map(option => option.trim()) })),
      written_prompt: practice.written ? practice.written_prompt : null,
      written_rubric: practice.written ? practice.written_rubric : null,
    });
    setSaved(previous => ({ ...previous, published: result.id }));
  }

  const submit = action => event => { event.preventDefault(); run(action); };
  const report = section && `/educator/learning?section=${section.id}&view=Batch+report`;

  return <InstitutionPortalShell active="/educator/batch-setup" user={dashboard?.user} company={company?.name}
    title={section ? section.name : 'Set up a batch'} subtitle={section ? 'Choose a resource and assign practice to this class.' : 'Invite your students, publish a chapter resource, and assign practice.'}
    actions={<Link className="ci-action" to={report || '/educator/learning'}>{report ? 'View batch report' : 'Learning studio'}</Link>}>
    {loading && <p role="status">Loading your teaching workspace…</p>}
    {error && <p role="alert" className="b2b-error">{error} {!setup && <button className="ci-action" onClick={loadSetup}>Try again</button>}</p>}
    {!loading && setup && !companies.length && <section className="b2b-panel">
      <h2>Connect a company workspace</h2><p>Create a coaching centre workspace or accept an educator invitation to set up a batch.</p>
      <Link className="ci-action ci-action--primary" to="/company">Open company workspace</Link>
    </section>}
    {!loading && !!companies.length && <section className="b2b-panel b2b-pilot-setup">
      <div className="ci-tile-texture" aria-hidden="true" />
      {!published && <ol className="b2b-pilot-steps" aria-label="Batch setup progress">
        {stages.map((stage, i) => <li key={stage} aria-current={i === step ? 'step' : undefined}>
          {i < step ? <Check size={16} aria-hidden="true" /> : <span>{i + 1}</span>}{stage}
        </li>)}
      </ol>}
      {!published && step === 2 && <InvitationLinks links={links} />}
      {published ? <>
        <h2 ref={heading} tabIndex={-1}>Practice assigned</h2>
        <p><strong>{practice.title}</strong> is available in <strong>{section.name}</strong>. Students can start from their learning plan as soon as they join.</p>
        <div className="b2b-bar"><Link className="ci-action ci-action--primary" to={report}>View batch report <ArrowRight size={16} /></Link>
          <button type="button" className="ci-action" onClick={reset}>Set up more practice</button></div>
      </> : step === 0 ? <>
        <h2 ref={heading} tabIndex={-1}>Choose a batch</h2>
        <form className="b2b-form" onSubmit={submit(saveBatch)}>
          <label>Batch setup<select value={mode} onChange={e => setMode(e.target.value)}>
            <option value="new">Create a new batch</option><option value="existing" disabled={!classes.length}>Use an existing batch</option>
          </select></label>
          {mode === 'existing' ? <label>Existing batch<select required value={sectionId} onChange={e => setSectionId(e.target.value)}>
            <option value="">Choose a batch</option>
            {classes.map(row => <option key={row.section_id} value={row.section_id}>{row.course_title} · {row.section_name} · {row.organization_name}</option>)}
          </select></label> : <>
            <label>Company<select required value={companyId} onChange={e => setCompanyId(e.target.value)}>{companies.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
            <div className="b2b-inline-fields">
              <label>Course title<input required minLength={3} maxLength={160} value={batch.title} onChange={e => setBatch({ ...batch, title: e.target.value })} placeholder="Class 11 Physics" /></label>
              <label>Course code<input required pattern="[A-Za-z0-9_\-]{2,30}" value={batch.code} onChange={e => setBatch({ ...batch, code: e.target.value })} placeholder="PHY11" /></label>
            </div>
            <label>Batch name<input required minLength={2} maxLength={80} value={batch.name} onChange={e => setBatch({ ...batch, name: e.target.value })} placeholder="Saturday mornings" /></label>
          </>}
          <button className="ci-action ci-action--primary" disabled={busy}>{mode === 'new' ? 'Create batch' : 'Continue with this batch'} <ArrowRight size={16} /></button>
        </form>
      </> : step === 1 ? <>
        <h2 ref={heading} tabIndex={-1}>Add students to {section.name}</h2>
        <p>Add students who already belong to your company or generate links for new students. You can also assign the chapter before students join.</p>
        <form className="b2b-form" onSubmit={submit(saveRoster)}>
          {!!available.length && <fieldset className="b2b-question"><legend>Existing company students</legend>
            {available.map(student => <label className="b2b-check" key={student.id}>
              <input type="checkbox" checked={students.includes(student.id)} onChange={e => setStudents(e.target.checked ? [...students, student.id] : students.filter(id => id !== student.id))} />
              {student.display_name || student.username}
            </label>)}
          </fieldset>}
          <label>New student emails<textarea rows={3} placeholder="One email per line" value={emails} onChange={e => setEmails(e.target.value)} /></label>
          {classroom && <small>{classroom.roster.length} students already enrolled</small>}
          <button className="ci-action ci-action--primary" disabled={busy}>{students.length || emails.trim() ? 'Save students and continue' : 'Continue to resource'} <ArrowRight size={16} /></button>
        </form>
        {invitations.filter(row => ['pending', 'expired'].includes(row.status)).map(row => <div className="b2b-row b2b-row-header" key={row.id}>
          <span>{row.email} · {row.status}</span>
          <button type="button" className="ci-action" disabled={busy} onClick={() => run(async () => {
            const result = await institution(`/educator/sections/${section.id}/invitations/${row.id}/replace`, {});
            setLinks(previous => [...previous.filter(link => link.email !== row.email), ...result.invitations]);
            setInvitations(previous => previous.filter(invite => invite.id !== row.id));
          })}>Generate replacement link</button>
        </div>)}
      </> : step === 2 ? <>
        <h2 ref={heading} tabIndex={-1}>{resourceMode === 'existing' ? 'Choose a class resource' : 'Publish a chapter resource'}</h2>
        <p>Students will open this resource from their feedback when they miss a question.</p>
        <form className="b2b-form" onSubmit={submit(saveResource)}>
          <label>Resource type<select value={resourceMode} onChange={e => setResourceMode(e.target.value)}>
            <option value="link">Link to a resource</option><option value="upload">Upload a file</option>
            <option value="existing" disabled={!classroom?.sources.length}>Use a published resource</option>
          </select></label>
          {resourceMode === 'existing' ? <label>Published resource<select required value={resource.id} onChange={e => setResource({ ...resource, id: e.target.value })}>
            <option value="">Choose a resource</option>
            {classroom?.sources.map(source => <option key={source.id} value={source.id}>{source.title}</option>)}
          </select></label> : <>
            <label>Resource title<input required minLength={3} maxLength={180} value={resource.title} onChange={e => setResource({ ...resource, title: e.target.value })} /></label>
            {resourceMode === 'upload'
              ? <label>Resource file <small>Maximum 50 MB</small><input type="file" required onChange={e => setFile(e.target.files[0])} /></label>
              : <label>Resource URL<input type="url" required maxLength={500} value={resource.url} onChange={e => setResource({ ...resource, url: e.target.value })} placeholder="https://" /></label>}
          </>}
          <div className="b2b-bar">
            <button className="ci-action ci-action--primary" disabled={busy}>{resourceMode === 'existing' ? 'Use this resource' : 'Publish resource'} <ArrowRight size={16} /></button>
            {material && <button type="button" disabled={busy} className="ci-action" onClick={() => move(3)}>Keep {material.title}</button>}
            <button type="button" disabled={busy} className="ci-action" onClick={() => move(1)}><ArrowLeft size={16} /> Students</button>
          </div>
        </form>
      </> : <>
        <h2 ref={heading} tabIndex={-1}>Assign chapter practice</h2>
        <p>Resource: <strong>{material?.title}</strong>. Add the correct options and point students to the page or section that explains each answer.</p>
        <form className="b2b-form" onSubmit={submit(publish)}>
          <div className="b2b-inline-fields">
            <label>Chapter<input required minLength={2} maxLength={120} value={practice.concept} onChange={e => updatePractice('concept', e.target.value)} /></label>
            <label>Assignment title<input required minLength={3} maxLength={180} value={practice.title} onChange={e => updatePractice('title', e.target.value)} /></label>
          </div>
          <label>Due date and time (optional)<input type="datetime-local" value={practice.due} onChange={e => updatePractice('due', e.target.value)} /></label>
          {practice.questions.map((question, i) => <QuestionEditor key={i} question={question} index={i}
            update={(field, value) => updatePractice('questions', practice.questions.map((row, j) => j === i ? { ...row, [field]: value } : row))}
            remove={practice.questions.length > 1 ? () => updatePractice('questions', practice.questions.filter((_, j) => i !== j)) : null} />)}
          <button type="button" className="ci-action" disabled={practice.questions.length >= 20} onClick={() => updatePractice('questions', [...practice.questions, emptyQuestion()])}>Add question</button>
          <label className="b2b-check"><input type="checkbox" checked={practice.written} onChange={e => updatePractice('written', e.target.checked)} />Include an optional written reflection with AI feedback</label>
          {practice.written && <>
            <label>Written prompt<textarea required minLength={10} maxLength={2000} value={practice.written_prompt} onChange={e => updatePractice('written_prompt', e.target.value)} /></label>
            <label>Rubric for the AI estimate<textarea required minLength={10} maxLength={3000} value={practice.written_rubric} onChange={e => updatePractice('written_rubric', e.target.value)} /></label>
          </>}
          <label className="b2b-check"><input type="checkbox" required />I reviewed the answer key, explanations and sources.</label>
          <div className="b2b-bar">
            <button className="ci-action ci-action--primary" disabled={busy || !material}>{busy ? 'Assigning…' : 'Publish and assign'} <ArrowRight size={16} /></button>
            <button type="button" className="ci-action" disabled={busy} onClick={() => move(2)}><ArrowLeft size={16} /> Resource</button>
          </div>
        </form>
      </>}
      {(published || step === 1 || step === 3) && <InvitationLinks links={links} />}
    </section>}
  </InstitutionPortalShell>;
}
