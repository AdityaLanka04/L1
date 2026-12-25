import { StudyPreview } from './ClassStudyDraft';
import { useEffect, useState } from 'react';
import { downloadInstitution, institution } from '../services/institutionService';

function ClassForm({ data, section, busy, onSave, onCancel }) {
  const [name, setName] = useState('');
  const [teacher, setTeacher] = useState(String(section?.instructor_id || ''));
  const [selected, setSelected] = useState([]);
  const [search, setSearch] = useState('');
  const active = data.members.filter(member => member.status === 'active');
  const teachers = active.filter(member => ['educator', 'owner'].includes(member.role));
  const students = active.filter(member => member.role === 'student');
  const enrolled = section?.student_ids || [];
  const visible = students.filter(({ user }) =>
    [user.display_name, user.email].some(value => value.toLowerCase().includes(search.trim().toLowerCase())));
  const changed = !section || Number(teacher) !== section.instructor_id || selected.length > 0;

  return <form className="b2b-form company-class-form" onSubmit={event => {
    event.preventDefault();
    onSave({ ...(section ? {} : { name: name.trim() }), instructor_id: Number(teacher), student_ids: selected });
  }}>
    <h2>{section ? section.name : 'New class'}</h2>
    {!section && <label>Class name
      <input required minLength={3} maxLength={80} value={name} onChange={event => setName(event.target.value)}
        placeholder="e.g. Class 10 Maths · Evening" />
    </label>}
    <label>Teacher
      <select aria-label="Teacher" required value={teacher} onChange={event => setTeacher(event.target.value)}>
        <option value="">Choose a teacher</option>
        {teachers.map(({ user, role }) => <option key={user.id} value={user.id}>
          {user.display_name}{role === 'owner' ? ' (owner)' : ''}
        </option>)}
      </select>
    </label>
    {section && teacher && Number(teacher) !== section.instructor_id &&
      <p>The new teacher will take over this class. The previous teacher will lose teaching access.</p>}
    <fieldset>
      <legend>Students · {enrolled.length + selected.length} in class</legend>
      {students.length > 5 && <label>Find students
        <input type="search" value={search} onChange={event => setSearch(event.target.value)} />
      </label>}
      <div className="company-students">
        {visible.map(({ user }) => {
          const existing = enrolled.includes(user.id);
          return <label key={user.id} className="b2b-check">
            <input type="checkbox" disabled={existing} checked={existing || selected.includes(user.id)}
              onChange={event => setSelected(event.target.checked
                ? [...selected, user.id] : selected.filter(id => id !== user.id))} />
            <span>{user.display_name}<small>{existing ? 'Already in class' : user.email}</small></span>
          </label>;
        })}
      </div>
      {!visible.length && <p>{students.length ? 'No matching students.' : 'Invite students to add them here.'}</p>}
    </fieldset>
    <div className="b2b-bar">
      <button className="ci-action ci-action--primary" disabled={busy || !changed || !teacher}>
        {busy ? 'Saving…' : section ? 'Save changes' : 'Create class'}
      </button>
      <button type="button" className="ci-action" disabled={busy} onClick={onCancel}>Cancel</button>
    </div>
  </form>;
}

function ClassWork({ path }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    institution(path + '/work').then(result => { if (active) setData(result); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [path]);
  const download = item => downloadInstitution(item.path, item.filename || item.title)
    .catch(() => setError('Could not download the file. Refresh and try again.'));
  return <>
    {error && <p role="alert" className="b2b-error">{error}</p>}
    {!data && !error && <p role="status">Loading class work…</p>}
    {data && <div className="company-work">
      <section><h3>Teacher resources · {data.resources.length}</h3>
        {!data.resources.length && <p>No published resources yet.</p>}
        {data.resources.map(item => <article className="b2b-row" key={item.id}>
          <strong>{item.title}</strong><small>{item.teacher}</small>
          {item.content && <details className="b2b-detail"><summary>View assigned content</summary><StudyPreview item={item}/></details>}
          {item.path ? <button className="ci-action" onClick={() => download(item)}>Download {item.filename}</button>
            : /^https?:\/\//i.test(item.url) && <a className="ci-action" href={item.url} target="_blank" rel="noreferrer">Open link</a>}
        </article>)}
      </section>
      <section><h3>Student work · {data.work.length}</h3>
        {!data.work.length && <p>No submitted work yet.</p>}
        {data.work.map(item => <details key={item.id} className="b2b-detail b2b-row">
          <summary>{item.student} · {item.title}</summary>
          {item.score != null && <small>Score {item.score} / {item.total}</small>}
          {item.text && <p>{item.text}</p>}
          {item.answers?.map((answer, index) => <p key={index}>{answer.prompt}<br />{answer.answer}</p>)}
          {item.path && <button className="ci-action" onClick={() => download(item)}>Download {item.filename}</button>}
        </details>)}
      </section>
    </div>}
  </>;
}

export default function CompanyClasses({ data, busy, act }) {
  const [editing, setEditing] = useState(null);
  const [opened, setOpened] = useState(null);
  const classes = data.sections.filter(section => section.status === 'active');
  const name = id => data.members.find(member => member.user.id === id)?.user.display_name || 'Unassigned';
  const path = '/companies/' + data.id;
  const save = (body, section) => act(async () => {
    const result = section
      ? await institution(path + '/sections/' + section.id + '/classroom', body, 'PATCH')
      : await institution(path + '/classes', body);
    setEditing(null);
    setOpened(section?.id || result.id);
  }, section ? 'Class updated.' : 'Class created.');

  return <>
    {editing === 'new' ? <section className="b2b-panel">
      <ClassForm data={data} busy={busy} onSave={save} onCancel={() => setEditing(null)} />
    </section> : <div className="b2b-bar">
      <h2>Your classes</h2><span className="b2b-spacer" />
      <button className="ci-action ci-action--primary" disabled={busy} onClick={() => setEditing('new')}>New class</button>
    </div>}
    {classes.map(section => <section key={section.id} className="b2b-panel company-class">
      <div className="ci-tile-texture" aria-hidden="true" />
      {editing === section.id ? <ClassForm data={data} section={section} busy={busy}
        onSave={body => save(body, section)} onCancel={() => setEditing(null)} /> : <>
        <div className="b2b-row-header">
          <div><h2>{section.name}</h2>
            <small>{name(section.instructor_id)} · {section.students} {section.students === 1 ? 'student' : 'students'}</small>
          </div>
          <div className="b2b-bar">
            <button className="ci-action" disabled={busy} onClick={() => setEditing(section.id)}>Teacher & students</button>
            <button className="ci-action" aria-expanded={opened === section.id}
              onClick={() => setOpened(opened === section.id ? null : section.id)}>
              {opened === section.id ? 'Hide work' : 'View work'}
            </button>
          </div>
        </div>
        {opened === section.id && <ClassWork path={path + '/sections/' + section.id} />}
      </>}
    </section>)}
  </>;
}
