import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, X, FileText, ClipboardCheck, UsersRound, BarChart3, MessageCircle, BookOpenCheck } from 'lucide-react';
import InstitutionPortalShell from '../components/InstitutionPortalShell';
import SubmissionHistory from '../components/SubmissionHistory';
import ClassWorkspaceDialog from '../components/ClassWorkspaceDialog';
import useAccountDraft from '../hooks/useAccountDraft';
import { apiRequest } from '../config/api';
import { institutionDate } from '../utils/institutionDate';
import { downloadClassroomFile, isProtectedClassroomFile } from '../utils/classroomFiles';

function useDialogFocus(onClose) {
  const dialogRef = useRef(null);
  const returnFocusRef = useRef(document.activeElement);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const dialog = dialogRef.current;
    const focusableSelector = 'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), [href]';
    dialog?.querySelector(focusableSelector)?.focus();
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeRef.current();
        return;
      }
      if (event.key !== 'Tab' || !dialog) return;
      const focusable = [...dialog.querySelectorAll(focusableSelector)];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      returnFocusRef.current?.focus?.();
    };
  }, []);

  return dialogRef;
}

function LearnerEvidenceDialog({ student, sectionId, onClose, onReview }) {
  const dialogRef = useDialogFocus(onClose);
  const [state, setState] = useState({ loading: true, rows: [], error: '' });
  const load = async () => {
    setState(current => ({ ...current, loading: true, error: '' }));
    try {
      const section = await apiRequest(`/institution/sections/${sectionId}`);
      const groups = await Promise.all((section.assignments || []).map(async assignment => {
        const result = await apiRequest(`/institution/educator/assignments/${assignment.id || assignment.assignment_id}/submissions`);
        const submission = result.submissions.find(row => row.student.id === student.student_id);
        return { assignment, submission };
      }));
      setState({ loading: false, rows: groups, error: '' });
    } catch { setState(current => ({ ...current, loading: false, error: 'Student work could not be loaded.' })); }
  };
  useEffect(() => { load(); }, [student.student_id, sectionId]);
  return <div className="ci-modal-backdrop" onMouseDown={event => event.target === event.currentTarget && onClose()}>
    <section ref={dialogRef} className="ci-modal ci-modal--review" role="dialog" aria-modal="true" aria-labelledby="learner-evidence-title">
      <header><div><h2 id="learner-evidence-title">{student.student_name}</h2><p>{student.course_code} · {student.signal}</p></div><button onClick={onClose} aria-label="Close learner evidence"><X size={18}/></button></header>
      {student.mastery_percent != null && <p>Mastery {student.mastery_percent}% · Progress {student.progress_percent}%</p>}
      {student.last_active_at && <p>Last active: {institutionDate(student.last_active_at).toLocaleString()}</p>}
      {state.loading && <p role="status">Loading this learner’s work…</p>}
      {state.error && <p role="alert">{state.error} <button onClick={load}>Retry</button></p>}
      {!state.loading && !state.error && (state.rows.length ? state.rows.map(({ assignment, submission }) => <article key={assignment.id || assignment.assignment_id}>
        <h3>{assignment.title}</h3><p>{submission?.status?.replaceAll('_', ' ') || 'Not submitted'}{submission?.score != null ? ` · ${submission.score}/${assignment.points_possible}` : ''}</p>
        <p>{submission?.content_text || 'No written response.'}</p><p>{submission?.feedback || 'No feedback recorded.'}</p>
        <button className="ci-action" onClick={() => onReview({ ...assignment, assignment_id: assignment.id || assignment.assignment_id, student_id: student.student_id })}>Review work and give feedback</button>
      </article>) : <p>No published assignments in this class.</p>)}
    </section>
  </div>;
}

export function AssignmentDialog({ sections, onClose, onCreated }) {
  const dialogRef = useDialogFocus(() => { if (!status.saving) onClose(); });
  const [form, setForm, clearFormDraft] = useAccountDraft(sections.length === 1 ? 'assignment:' + sections[0].section_id : 'assignment', {
    section_id: sections[0]?.section_id || '',
    title: '',
    description: '',
    due_at: '',
    estimated_minutes: 30,
    points_possible: 100,
    assignment_type: 'practice',
    ai_policy: 'guided',
    rubric_text: '',
    weight_percent: 0,
    start_at: '',
    allow_resubmission: true,
    max_attempts: 3,
    status: 'published',
  });
  const [status, setStatus] = useState({ saving: false, error: '' });

  const submit = async (event) => {
    event.preventDefault();
    setStatus({ saving: true, error: '' });
    try {
      await apiRequest('/institution/educator/assignments', {
        method: 'POST',
        body: JSON.stringify({
          ...form,
          section_id: Number(form.section_id),
          estimated_minutes: Number(form.estimated_minutes),
          points_possible: Number(form.points_possible),
          weight_percent: Number(form.weight_percent),
          max_attempts: Number(form.max_attempts),
          due_at: form.due_at ? new Date(form.due_at).toISOString() : null,
          start_at: form.start_at ? new Date(form.start_at).toISOString() : null,
        }),
      });
      clearFormDraft();
      onCreated(form.status);
    } catch (error) {
      setStatus({ saving: false, error: error.message });
    }
  };

  return (
    <div className="ci-modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && !status.saving && onClose()}>
      <section ref={dialogRef} className="ci-modal ci-modal--assignment" role="dialog" aria-modal="true" aria-labelledby="assignment-dialog-title">
        <div className="ci-tile-texture" aria-hidden="true" />
        <header>
          <div><span>CREATE FOR A CLASS</span><h2 id="assignment-dialog-title">New assignment.</h2></div>
          <button type="button" aria-label="Close" onClick={() => { if (!status.saving) onClose(); }}><X size={18} /></button>
        </header>
        <form onSubmit={submit}>
          <div className="ci-assignment-body">
            <label>Class
              <select aria-label="Class" value={form.section_id} onChange={(event) => setForm({ ...form, section_id: event.target.value })} required>
                {sections.map((section) => <option value={section.section_id} key={section.section_id}>{section.section_name} · {section.course_title}</option>)}
              </select>
            </label>
            <label>Assignment title
              <input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} minLength={3} maxLength={180} required placeholder="e.g. Graph traversal checkpoint" />
            </label>
            <label>Instructions
              <textarea value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} rows={3} placeholder="What should students complete?" />
            </label>
            <div className="ci-form-grid">
              <label>Due date
                <input type="datetime-local" value={form.due_at} onChange={(event) => setForm({ ...form, due_at: event.target.value })} />
              </label>
              <label>Points
                <input type="number" min="1" max="1000" value={form.points_possible} onChange={(event) => setForm({ ...form, points_possible: event.target.value })} />
              </label>
            </div>
            <details open={sections.length > 1} className="b2b-detail teacher-options">
              <summary>Rubric, scheduling and grading options</summary>
            <label>Rubric and success criteria
              <textarea value={form.rubric_text} onChange={(event) => setForm({ ...form, rubric_text: event.target.value })} rows={3} placeholder="Describe what excellent, satisfactory, and incomplete work looks like." />
            </label>
            <div className="ci-form-grid">
              <label>Available from
                <input type="datetime-local" value={form.start_at} onChange={(event) => setForm({ ...form, start_at: event.target.value })} />
              </label>
            </div>
            <div className="ci-form-grid">
              <label>Estimated minutes
                <input type="number" min="5" max="600" value={form.estimated_minutes} onChange={(event) => setForm({ ...form, estimated_minutes: event.target.value })} />
              </label>
              <label>Activity type
                <select value={form.assignment_type} onChange={(event) => setForm({ ...form, assignment_type: event.target.value })}>
                  <option value="practice">Practice</option>
                  <option value="quiz">Quiz</option>
                  <option value="problem_set">Problem set</option>
                  <option value="reflection">Reflection</option>
                  <option value="writing">Writing</option>
                </select>
              </label>
            </div>
            <div className="ci-form-grid">
              <label>Grade weight %
                <input type="number" min="0" max="100" step="0.5" value={form.weight_percent} onChange={(event) => setForm({ ...form, weight_percent: event.target.value })} />
              </label>
            </div>
            <div className="ci-form-grid">
              <label>AI policy
                <select value={form.ai_policy} onChange={(event) => setForm({ ...form, ai_policy: event.target.value })}>
                  <option value="guided">Guided help</option>
                  <option value="open">Open use</option>
                  <option value="restricted">Restricted</option>
                </select>
              </label>
              <label>Attempts
                <input type="number" min="1" max="20" value={form.max_attempts} onChange={(event) => setForm({ ...form, max_attempts: event.target.value })} />
              </label>
            </div>
            <div className="ci-form-grid">
              <label>Publishing
                <select value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value })}>
                  <option value="published">Publish now</option>
                  <option value="draft">Save as draft</option>
                </select>
              </label>
              <label className="ci-checkbox-label">
                <input type="checkbox" checked={form.allow_resubmission} onChange={(event) => setForm({ ...form, allow_resubmission: event.target.checked })} />
                Allow resubmission
              </label>
            </div>
            </details>
          </div>
          {status.error && <p className="ci-form-error" role="alert">{status.error}</p>}
          <footer>
            <button className="ci-action" type="button" onClick={() => { if (!status.saving) onClose(); }}>Cancel</button>
            <button className="ci-action ci-action--primary" type="submit" disabled={status.saving || !sections.length}>
              {status.saving ? 'Saving…' : form.status === 'draft' ? 'Save draft' : 'Publish assignment'} <ArrowUpRight size={15} />
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}

function AnnouncementDialog({ sections, onClose, onCreated }) {
  const dialogRef = useDialogFocus(() => { if (!status.saving) onClose(); });
  const [form, setForm, clearFormDraft] = useAccountDraft('announcement:' + sections[0].section_id, {
    section_id: sections[0]?.section_id || '',
    title: '',
    body: '',
  });
  const [status, setStatus] = useState({ saving: false, error: '' });

  const submit = async (event) => {
    event.preventDefault();
    setStatus({ saving: true, error: '' });
    try {
      await apiRequest('/institution/educator/announcements', {
        method: 'POST',
        body: JSON.stringify({ ...form, section_id: Number(form.section_id) }),
      });
      clearFormDraft();
      onCreated();
    } catch (error) {
      setStatus({ saving: false, error: error.message });
    }
  };

  return (
    <div className="ci-modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && !status.saving && onClose()}>
      <section ref={dialogRef} className="ci-modal" role="dialog" aria-modal="true" aria-labelledby="announcement-dialog-title">
        <div className="ci-tile-texture" />
        <header>
          <div><span>PUBLISH TO ENROLLED STUDENTS</span><h2 id="announcement-dialog-title">Class announcement.</h2></div>
          <button type="button" aria-label="Close announcement" onClick={() => { if (!status.saving) onClose(); }}><X size={18} /></button>
        </header>
        <form onSubmit={submit}>
          <label>Class
            <select value={form.section_id} onChange={(event) => setForm({ ...form, section_id: event.target.value })} required>
              {sections.map((section) => <option value={section.section_id} key={section.section_id}>{section.section_name} · {section.course_title}</option>)}
            </select>
          </label>
          <label>Headline
            <input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} minLength={3} maxLength={180} required placeholder="What should the class know?" />
          </label>
          <label>Message
            <textarea value={form.body} onChange={(event) => setForm({ ...form, body: event.target.value })} minLength={3} maxLength={5000} rows={5} required placeholder="Give students the context and next action…" />
          </label>
          {status.error && <p className="ci-form-error" role="alert">{status.error}</p>}
          <footer>
            <button className="ci-action" type="button" onClick={() => { if (!status.saving) onClose(); }}>Cancel</button>
            <button className="ci-action ci-action--primary" type="submit" disabled={status.saving || !sections.length}>
              {status.saving ? 'Publishing…' : 'Publish to class'} <ArrowUpRight size={15} />
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}

export function ReviewDialog({ assignment, onClose, onChanged }) {
  const dialogRef = useDialogFocus(onClose);
  const [state, setState] = useState({ status: 'loading', data: null, error: '' });
  const [drafts, setDrafts] = useAccountDraft(`grades:${assignment.assignment_id}`, {});
  const [savingId, setSavingId] = useState(null);
  const [savedId, setSavedId] = useState(null);

  const load = async () => {
    setState({ status: 'loading', data: null, error: '' });
    try {
      const data = await apiRequest(`/institution/educator/assignments/${assignment.assignment_id}/submissions`);
      setState({ status: 'ready', data, error: '' });

    } catch (error) {
      setState({ status: 'error', data: null, error: error.message });
    }
  };

  useEffect(() => {
    load();
  }, [assignment.assignment_id]);

  const saveGrade = async (row) => {
    const draft = drafts[row.student.id] || { score: row.score ?? '', feedback: row.feedback || '' };
    if (savingId) return;
    setSavingId(row.submission_id);
    try {
      await apiRequest(`/institution/educator/submissions/${row.submission_id}/grade`, {
        method: 'PATCH',
        body: JSON.stringify({ score: Number(draft.score), feedback: draft.feedback }),
      });
      setState(current => ({ ...current, data: { ...current.data, submissions: current.data.submissions.map(item => item.submission_id === row.submission_id ? { ...item, score: Number(draft.score), feedback: draft.feedback, status: 'graded' } : item) }, error: '' }));
      setDrafts(current => { const next = { ...current }; if (JSON.stringify(next[row.student.id]) === JSON.stringify(draft)) delete next[row.student.id]; return next; });
      setSavedId(row.submission_id);
      onChanged();
    } catch (error) {
      setState((current) => ({ ...current, error: error.message }));
    } finally {
      setSavingId(null);
    }
  };

  const openAttachment = (row) => {
    if (isProtectedClassroomFile(row.attachment_url)) {
      downloadClassroomFile(row.attachment_url, row.attachment_name || `${row.student.display_name}-submission`)
        .catch((error) => setState((current) => ({ ...current, error: error.message })));
      return;
    }
    window.open(row.attachment_url, '_blank', 'noopener,noreferrer');
  };

  return (
    <div className="ci-modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section ref={dialogRef} className="ci-modal ci-modal--review" role="dialog" aria-modal="true" aria-labelledby="review-dialog-title">
        <div className="ci-tile-texture" />
        <header>
          <div><span>{assignment.section_name || assignment.course_code} · SUBMISSION REVIEW</span><h2 id="review-dialog-title">{assignment.title}</h2></div>
          <button type="button" aria-label="Close review" onClick={onClose}><X size={18} /></button>
        </header>
        {state.status === 'loading' && <div className="ci-inline-state"><span className="ci-loader" /> Loading student work…</div>}
        {state.status === 'error' && !state.data && <div className="ci-inline-state ci-inline-state--error" role="alert">{state.error}<button className="ci-action" onClick={load}>Retry loading submissions</button></div>}
        {state.data && (
          <div className="ci-review-list">
            {state.data.submissions.filter(row => !assignment.student_id || row.student.id === assignment.student_id)
              .sort((a, b) => Number(b.status === 'submitted') - Number(a.status === 'submitted')).map((row) => {
              const draft = drafts[row.student.id] || { score: row.score ?? '', feedback: row.feedback || '' };
              const canGrade = Boolean(row.submission_id) && ['submitted', 'graded'].includes(row.status);
              return (
                <article key={row.student.id}>
                  <div className="ci-review-student">
                    <span className="ci-student-avatar">{row.student.display_name.split(' ').map((part) => part[0]).join('').slice(0, 2)}</span>
                    <span><strong>{row.student.display_name}</strong><small>{row.status.replace('_', ' ')}</small></span>
                  </div>
                  <p className="ci-review-response">{row.content_text || 'No work submitted yet.'}</p>
                  {row.attachment_url && (
                    <button
                      className="ci-action"
                      type="button"
                      onClick={() => openAttachment(row)}
                    >
                      Download {row.attachment_name || 'attachment'}
                    </button>
                  )}
                  <div className="ci-grade-fields">
                    <label>Score / {state.data.assignment.points_possible}
                      <input type="number" min="0" max={state.data.assignment.points_possible} value={draft.score} disabled={!canGrade} onChange={(event) => setDrafts({ ...drafts, [row.student.id]: { ...draft, score: event.target.value } })} />
                    </label>
                    <label>Feedback
                      <textarea rows={3} maxLength={5000} value={draft.feedback} disabled={!canGrade} onChange={(event) => setDrafts({ ...drafts, [row.student.id]: { ...draft, feedback: event.target.value } })} placeholder={canGrade ? 'What was correct? What needs work? Give one concrete next step.' : 'Available after submission'} />
                    </label>
                    {savedId === row.submission_id && <p role="status">Grade and feedback published.</p>}
                    {row.submission_id && <SubmissionHistory submissionId={row.submission_id} />}
                    <button className="ci-action ci-action--primary" type="button" disabled={!canGrade || savingId === row.submission_id || draft.score === '' || draft.feedback.trim().length < 3} onClick={() => saveGrade(row)}>
                      {row.submission_id && savingId === row.submission_id ? 'Saving…' : row.status === 'graded' ? 'Update grade' : 'Publish grade'}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
        {state.error && state.data && <p className="ci-form-error" role="alert">{state.error}</p>}
      </section>
    </div>
  );
}

function TeachingSchedule({ agenda, open, close }) {
  const ref = useDialogFocus(close);
  return <div className="ci-modal-backdrop" onMouseDown={event => event.target === event.currentTarget && close()}>
    <section className="ci-modal" role="dialog" aria-modal="true" aria-labelledby="schedule-title" ref={ref}>
      <header><h2 id="schedule-title">Teaching schedule</h2>
        <button type="button" aria-label="Close schedule" onClick={close}><X size={18}/></button></header>
      {!agenda.length && <p>No class times have been set yet.</p>}
      {agenda.map(item => <article key={item.id} className="b2b-row b2b-row-header">
        <div><h3>{item.title}</h3><strong>{item.time}</strong><p>{item.meta}</p></div>
        <button className="ci-action" onClick={() => open(item.id)}>Open class</button>
      </article>)}
    </section>
  </div>;
}

function TeachingClass({ section, open, review, evidence, students, showCompany }) {
  const sid = section.section_id;
  const query = '?section=' + sid;
  const pending = section.pending_reviews || [];
  const late = section.late_students || [];
  const needsAttention = students.filter(student => !late.some(row => row.student_id === student.student_id));
  return <section className="b2b-panel teaching-class" aria-label={section.section_name}>
    <div className="ci-tile-texture" aria-hidden="true" />
    <header className="b2b-row-header">
      <div>
        <h2>{section.section_name}</h2>
        <small>{[section.course_title !== section.section_name && section.course_title,
          showCompany && section.organization_name, section.students + (section.students === 1 ? ' student' : ' students')].filter(Boolean).join(' · ')}</small>
        {section.schedule && <p>{[section.schedule, section.room].filter(Boolean).join(' · ')}</p>}
      </div>
      <button className="ci-action" onClick={() => open('people')}><UsersRound size={16} /> Students</button>
    </header>
    <div className="teaching-actions">
      <button className="ci-action ci-action--primary" onClick={() => open('assignment')}><ClipboardCheck size={16} /> New assignment</button>
      <button className="ci-action" onClick={() => open('materials')}><FileText size={16} /> Share material</button>
      <Link className="ci-action" to={'/educator/batch-setup' + query + '&start=practice'}><BookOpenCheck size={16} /> Assign practice</Link>
      <Link className="ci-action" to={'/educator/learning' + query + '&view=Study'}><BookOpenCheck size={16} /> Study assignments</Link>
      <Link className="ci-action" to={'/educator/learning' + query}><BarChart3 size={16} /> Class report</Link>
    </div>
    {!!pending.length && <section className="teaching-queue">
      <h3>Ready to grade</h3>
      {pending.map(item => <div key={item.assignment_id} className="b2b-row-header">
        <div><strong>{item.title}</strong><small>{item.submitted} of {item.total_students} submitted</small></div>
        <button className="ci-action" onClick={() => review(item)}>Review {item.needs_review} {item.needs_review === 1 ? 'submission' : 'submissions'}</button>
      </div>)}
    </section>}
    {!!(late.length || needsAttention.length) && <details className="b2b-detail">
      <summary>Follow up with {late.length + needsAttention.length} {late.length + needsAttention.length === 1 ? 'student' : 'students'}</summary>
      {[...late, ...needsAttention].map(student => <div key={student.student_id} className="b2b-row-header b2b-row">
        <div><strong>{student.student_name}</strong><small>{student.missing ? student.missing + ' overdue' : student.signal}</small></div>
        <button className="ci-action" onClick={() => evidence(student)}>View work</button>
        <Link className="ci-action" to={'/educator/messages' + query + '&student=' + student.student_id}>Message</Link>
      </div>)}
    </details>}
    <div className="teaching-links">
      <button className="ci-action" onClick={() => open('work')}>Coursework</button>
      <button className="ci-action" onClick={() => open('overview')}>Attendance</button>
      <Link className="ci-action" to={'/educator/learning' + query + '&view=Lessons'}>Lessons</Link>
      <Link className="ci-action" to={'/educator/gradebook' + query}>Gradebook</Link>
      <Link className="ci-action" to={'/educator/messages' + query}><MessageCircle size={15} /> Messages</Link>
      <button className="ci-action" onClick={() => open('announcement')}>Announce</button>
    </div>
  </section>;
}

export default function EducatorDashboard() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [dialog, setDialog] = useState(null);
  const load = async () => {
    setError('');
    try {
      setData(await apiRequest('/institution/educator/dashboard'));
    } catch (err) {
      setError(err.message);
    }
  };
  useEffect(() => { load(); }, []);
  const sections = data?.class_health || [];
  const close = () => setDialog(null);
  const completed = message => {
    close();
    setNotice(message);
    load();
  };
  const open = (kind, section, item) => {
    setNotice('');
    setDialog({ kind, section, item });
  };
  const selected = dialog?.section;
  const assignment = dialog?.item;
  return <InstitutionPortalShell active="/educator" className="teacher-home" user={data?.user}
    company={data?.organization?.name || 'Teaching workspace'} title="My classes"
    subtitle={data ? [data.summary.active_students + (data.summary.active_students === 1 ? ' student' : ' students'),
      data.summary.submissions_to_review ? data.summary.submissions_to_review + ' to grade' : 'No grading due'].join(' · ') : ''}
    actions={data && <><button className="ci-action" onClick={() => open('schedule')}>Schedule</button><Link className="ci-action" to="/educator/batch-setup">Set up a batch</Link></>}>
    {error && <p className="b2b-error" role="alert">{error} <button className="ci-action" onClick={load}>Retry</button></p>}
    {notice && <p className="b2b-success" role="status">{notice}</p>}
    {!data && !error && <p role="status">Loading your classes…</p>}
    {data && !sections.length && <section className="b2b-panel">
      <h2>No classes yet</h2>
      <p>Ask your centre to assign a class, or set up a batch with your students.</p>
      <Link className="ci-action" to="/join-company">Accept an invitation</Link>
    </section>}
    {sections.map(section => <TeachingClass key={section.section_id} section={section} showCompany={section.organization_id !== data.organization?.id}
      students={(data.attention_queue || []).filter(student => student.section_id === section.section_id)}
      open={kind => open(kind, section)} review={item => open('review', section, item)}
      evidence={item => open('evidence', section, item)} />)}
    {dialog?.kind === 'schedule' && <TeachingSchedule agenda={data.agenda || []} close={close}
      open={id => open('overview', sections.find(s => s.section_id === id))} />}
    {dialog?.kind === 'assignment' && <AssignmentDialog sections={[selected]} onClose={close}
      onCreated={status => completed(status === 'draft' ? 'Draft saved.' : 'Assignment published to ' + selected.section_name + '.')} />}
    {dialog?.kind === 'announcement' && <AnnouncementDialog sections={[selected]} onClose={close}
      onCreated={() => completed('Announcement published to ' + selected.section_name + '.')} />}
    {dialog?.kind === 'review' && <ReviewDialog assignment={assignment} onClose={close} onChanged={load} />}
    {dialog?.kind === 'evidence' && <LearnerEvidenceDialog
      student={{ ...assignment, course_code: selected.section_name, signal: assignment.signal || 'Overdue work' }}
      sectionId={selected.section_id} onClose={close} onReview={item => open('review', selected, item)} />}
    {['work', 'overview', 'people', 'materials', 'activity'].includes(dialog?.kind) && <ClassWorkspaceDialog
      role="educator" sections={sections} onSectionChange={(id, tab) => open(tab, sections.find(s => s.section_id === id))}
      sectionId={selected.section_id} initialTab={dialog.kind} onClose={close}
      onReviewOpen={item => open('review', selected, item)} onChanged={load} />}
  </InstitutionPortalShell>;
}
