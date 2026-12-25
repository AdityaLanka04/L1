import { Link } from "react-router-dom";
import { ArrowUpRight, Clock3 } from "lucide-react";

const labels = {
  flashcards: "Flashcards", note: "Notes", path: "Learning path", quiz: "Quiz",
  map: "Knowledge map", chat: "Tutor chat",
};

export function studyResourceLabel(item, context) {
  const kind = labels[item.kind] || "Study tool";
  // Older chapter links were saved with the chapter name as the entire title.
  return item.title === context && labels[item.kind] ? `${kind} · ${context}` : item.title;
}

function WorkRow({ to, title, caption }) {
  return <Link className="study-work-row" to={to}>
    <span><strong>{title}</strong><small>{caption}</small></span>
    <ArrowUpRight size={16} aria-hidden="true" />
  </Link>;
}

export default function StudyRecentWork({ data, chapterTitle }) {
  const { resources, papers, attempts, sources = [], jobs = [] } = data;
  const latestAttempt = attempts.find(attempt => attempt.status === "in_progress" || attempt.status === "grading");
  const paper = papers.find(item => item.id === latestAttempt?.paper_id);
  const work = [
    ...resources.map(item => ({
      key: `tool-${item.id}`, to: item.url, title: studyResourceLabel(item, chapterTitle(item)),
      caption: [labels[item.kind], chapterTitle(item)].filter(Boolean).join(" · "), date: item.created_at,
    })),
    ...papers.map(item => ({
      key: `paper-${item.id}`, to: `/study/paper/${item.id}`, title: item.title,
      caption: `Practice paper · ${item.total_marks} marks`, date: item.created_at,
    })),
  ].sort((a, b) => (b.date || "").localeCompare(a.date || ""));
  if (!work.length && !sources.length && !jobs.length && !latestAttempt) return null;
  return <section className="study-work" aria-label="Your saved study work">
    <header className="study-section-heading"><h2>Pick up where you left off</h2></header>
    {latestAttempt && <Link className="study-resume" to={`/study/attempt/${latestAttempt.id}`}>
      <Clock3 size={18} aria-hidden="true" />
      <span><strong>{paper?.title || "Practice attempt"}</strong><small>{latestAttempt.status === "grading" ? "View grading progress" : latestAttempt.expired ? "Review saved answers" : "Resume timed attempt"}</small></span>
      <ArrowUpRight size={16} aria-hidden="true" />
    </Link>}
    {!!jobs.length && <ul className="study-job-list" aria-label="Study activity">
      {jobs.slice(0, 4).map(job => <li key={job.id}>
        <strong>{labels[job.kind] || "Practice paper"}</strong>
        <span>{job.status === "failed" ? job.error || "Needs a retry" : job.message || "Waiting to start"}</span>
        {job.status === "failed" && <Link to={job.kind === "paper" ? "/study/practice" : job.chapter_id ? `/study/subjects/${job.subject_id}/${job.chapter_id}` : job.subject_id ? `/study/subjects/${job.subject_id}` : "/study/subjects"}>
          {job.kind === "paper" ? "Open practice builder" : "Open study tools"}
        </Link>}
      </li>)}
    </ul>}
    <div className="study-columns study-work-columns">
      {!!work.length && <section className="study-panel"><h3>Recent study work</h3>
        {work.slice(0, 6).map(item => <WorkRow key={item.key} {...item} />)}
        {work.length > 6 && <details>
          <summary className="study-work-more">Show {work.length - 6} more saved items</summary>
          {work.slice(6).map(item => <WorkRow key={item.key} {...item} />)}
        </details>}
      </section>}
      {!!sources.length && <section className="study-panel"><h3>Linked sources</h3>
        {sources.slice(0, 4).map(source => <WorkRow key={source.id} to={source.url} title={source.title}
          caption={[chapterTitle(source), source.status === "ready" ? "ContextHub" : source.status].filter(Boolean).join(" · ")} />)}
        <Link className="study-work-more" to="/contexthub">Open ContextHub</Link>
      </section>}
    </div>
  </section>;
}
