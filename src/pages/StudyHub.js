// Direction: one chapter connects private sources, practice and the existing tools.
// Extend Cerbyl's graphite/gold workspace; a clear reading column, visible context,
// and a compact mobile navigation follow the supplied screen structure.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronRight,
  Clock3,
  FileText,
  Home,
  Layers,
  MessageSquare,
  Plus,
  Route,
  Upload,
  User,
  X,
} from "lucide-react";
import StudySources from "../components/StudySources";
import StudySourcePage from "../components/StudySourcePage";
import StudyRecentWork, { studyResourceLabel } from "../components/StudyRecentWork";
import SocialHubChrome from "../components/SocialHubChrome";
import { API_URL, apiRequest } from "../config/api";
import "./StudyHub.css";

const request = (path, body, method = "POST") =>
  apiRequest(`study/${path}`, {
    method,
    ...(body !== undefined && {
      body: body instanceof FormData ? body : JSON.stringify(body),
    }),
  });
const get = (path) => apiRequest(`study/${path}`);
const titleFor = (subject, id) =>
  subject?.chapters.find((c) => c.id === id)?.title || id;
const NAV = [
  ["home", "Home", Home],
  ["subjects", "Subjects", BookOpen],
  ["papers", "Papers", FileText],
  ["practice", "Practice", Layers],
  ["me", "My syllabus", User],
];
const external = (url, label) =>
  url ? (
    <a href={url} target="_blank" rel="noreferrer">
      {label} <ArrowUpRight size={13} />
    </a>
  ) : null;
const Blank = ({ children }) => <div className="study-blank">{children}</div>;

const exactMarks = (marks, target) => {
  const totals = new Set([0]);
  for (const mark of marks) {
    for (const previous of [...totals]) if (previous + mark <= target) totals.add(previous + mark);
    if (totals.has(target)) return true;
  }
  return false;
};

const resultBreakdown = (result, paper) => {
  const totals = { objective: { earned: 0, marks: 0 }, estimated: { earned: 0, marks: 0 }, pending: 0 };
  for (const row of result.rows) {
    const q = paper.questions[row.index];
    if (row.earned == null || q?.key_needs_review) {
      totals.pending += row.marks;
      continue;
    }
    if (row.method === "unanswered" && q?.type !== "mcq") {
      totals.pending += row.marks;
      continue;
    }
    const group = row.method === "ai_estimate" || (row.method === "unanswered" && /ai_estimate/.test(q?.answer_source || ""))
      ? totals.estimated : totals.objective;
    group.earned += row.earned;
    group.marks += row.marks;
  }
  return totals;
};

const describeResult = result => {
  if (!result) return "See results";
  const estimated = result.rows?.some(row => row.method === "ai_estimate");
  return estimated ? "Includes AI estimates · View results" : `${result.earned}/${result.graded_marks} graded marks`;
};

export default function StudyHub() {
  const navigate = useNavigate(),
    location = useLocation();
  const workspaceScroll = useRef(null);
  const bits = location.pathname.split("/").filter(Boolean),
    view = bits[1] || "home";
  const [mobile, setMobile] = useState(() => window.innerWidth <= 720);
  useEffect(() => {
    const media = window.matchMedia("(max-width:720px)");
    const update = () => setMobile(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const [data, setData] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState("");
  const [detailState, setDetailState] = useState(null);
  const setDetail = useCallback(
    (d) =>
      setDetailState(
        d
          ? {
              ...d,
              __path: location.pathname,
              __clockOffset: d.server_now
                ? Date.parse(d.server_now) - Date.now()
                : 0,
            }
          : null,
      ),
    [location.pathname],
  );
  const detail = detailState?.__path === location.pathname ? detailState : null;
  const [reviewDuration, setReviewDuration] = useState("");
  const [submitPending, setSubmitPending] = useState(false);
  const submitConfirmation = useRef(null);
  useEffect(() => {
    if (submitPending) submitConfirmation.current?.focus();
  }, [submitPending]);
  const [buildMode, setBuildMode] = useState("chapter");
  const [buildMarks, setBuildMarks] = useState(20);
  const [aiFill, setAiFill] = useState(false);
  const [review, setReview] = useState([]),
    [answers, setAnswers] = useState({}),
    [saved, setSaved] = useState("");
  const [now, setNow] = useState(Date.now()),
    [job, setJob] = useState(null),
    [tab, setTab] = useState("learn");
  const [selectedSubject, setSelectedSubject] = useState(""),
    [selectedChapters, setSelectedChapters] = useState([]);
  const [materialKind, setMaterialKind] = useState("paper");
  const [questions, setQuestions] = useState([]),
    [questionType, setQuestionType] = useState("");
  const [customSubjects, setCustomSubjects] = useState([
    { title: "", chapters: "" },
  ]);
  const mounted = useRef(true),
    autoSubmitted = useRef(null);
  const load = useCallback(async () => {
    const d = await get("bootstrap");
    if (mounted.current) setData(d);
    return d;
  }, []);
  useEffect(() => {
    mounted.current = true;
    load().catch((e) => setError(e.message));
    return () => {
      mounted.current = false;
    };
  }, [load]);
  const requestedSyllabus =
    Number(new URLSearchParams(location.search).get("syllabus")) ||
    detail?.syllabus_id ||
    detail?.paper?.syllabus_id;
  const switchingSyllabus = Boolean(
    data && requestedSyllabus && requestedSyllabus !== data.active?.id,
  );
  useEffect(() => {
    if (!switchingSyllabus) return;
    let cancel = false;
    request(
      "profile",
      {
        syllabus_id: requestedSyllabus,
      },
      "PUT",
    )
      .then(() => {
        if (!cancel) return load();
      })
      .catch((e) => {
        if (!cancel) setError(e.message);
      });
    return () => {
      cancel = true;
    };
  }, [requestedSyllabus, switchingSyllabus, load]);
  const active = data?.active,
    subject = active?.subjects.find((s) => s.id === bits[2]),
    chapter = subject?.chapters.find((c) => c.id === bits[3]);
  const formSubject =
    active?.subjects.find((s) => s.id === selectedSubject) ||
    active?.subjects[0];
  useEffect(() => {
    let cancel = false;
    setQuestions([]);
    if (chapter && tab === "questions")
      get(
        `questions?syllabus_id=${active.id}&subject_id=${subject.id}&chapter_id=${chapter.id}&kind=${questionType}`,
      )
        .then((q) => {
          if (!cancel) setQuestions(q);
        })
        .catch((e) => {
          if (!cancel) setError(e.message);
        });
    return () => {
      cancel = true;
    };
  }, [active?.id, subject?.id, chapter?.id, tab, questionType]);
  useEffect(() => {
    if (active) {
      setSelectedSubject(
        new URLSearchParams(location.search).get("subject") ||
          active.subjects[0]?.id ||
          "",
      );
      setSelectedChapters(new URLSearchParams(location.search).getAll("chapter"));
    }
  }, [active?.id, location.search]);
  useEffect(() => {
    setError("");
    setNotice("");
    setDetail(null);
    workspaceScroll.current?.closest(".shc-main")?.scrollTo({ top: 0 });
    setSaved("");
    setSubmitPending(false);
    setTab(
      new URLSearchParams(location.search).get("tab") === "material"
        ? "my material"
        : "learn",
    );
    let cancelled = false;
    const path =
      view === "review"
        ? `materials/${bits[2]}`
        : view === "paper"
          ? `papers/${bits[2]}?solutions=true`
          : view === "attempt"
            ? `attempts/${bits[2]}`
            : null;
    if (path)
      get(path)
        .then((d) => {
          if (!cancelled) {
            setDetail(d);
            setReviewDuration(d.suggested_duration || "");
            setReview(d.review || []);
            setAnswers(d.answers || {});
          }
        })
        .catch((e) => {
          if (!cancelled) setError(e.message);
        });
    return () => {
      cancelled = true;
    };
  }, [location.pathname]);
  useEffect(() => {
    if (!data?.materials.some((m) => m.status === "queued") && !data?.jobs?.some(work => work.status !== "failed")) return;
    const id = setInterval(() => load().catch(() => {}), 3000);
    return () => clearInterval(id);
  }, [data, load]);
  useEffect(() => {
    if (!job) return;
    let cancel = false;
    const id = setInterval(async () => {
      try {
        const j = await get(`jobs/${job}`);
        if (cancel) return;
        if (j.status === "failed") {
          setError(j.error || "Processing failed. Please retry.");
          setJob(null);
          setBusy(false);
        } else if (j.status === "completed") {
          setJob(null);
          setBusy(false);
          await load();
          if (j.result?.paper_id) navigate(`/study/paper/${j.result.paper_id}`);
          else if (j.result?.url) navigate(j.result.url);
        }
      } catch (e) {
        if (!cancel) {
          setError(e.message);
          setBusy(false);
          setJob(null);
        }
      }
    }, 2000);
    return () => {
      cancel = true;
      clearInterval(id);
    };
  }, [job, load, navigate]);
  useEffect(() => {
    if (view !== "attempt" || detail?.status !== "grading") return;
    const id = setInterval(
      () =>
        get(`attempts/${bits[2]}`)
          .then(setDetail)
          .catch((e) => setError(e.message)),
      2500,
    );
    return () => clearInterval(id);
  }, [view, bits[2], detail?.status]);
  useEffect(() => {
    if (view !== "attempt" || detail?.status !== "in_progress") return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [view, detail?.id, detail?.status]);
  const run = async (fn) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      return await fn();
    } catch (e) {
      setError(e.message || "Something went wrong. Please retry.");
      return null;
    } finally {
      setBusy(false);
    }
  };
  const go = (url) => navigate(url);
  const switchSyllabus = (id) =>
    run(async () => {
      await request("profile", { syllabus_id: id }, "PUT");
      await load();
      if (location.pathname !== "/study/home" || location.search)
        go("/study/home");
    });
  const syllabusOptions = data?.syllabuses.map((sy) => (
    <option key={sy.id} value={sy.id}>
      {sy.title}
      {sy.custom ? " · Custom" : ` · ${sy.academic_year}`}
    </option>
  ));
  const resource = async (kind, c = chapter, sub = subject, attemptId = null) =>
    run(async () => {
      const r = await request("resources", {
        syllabus_id: active.id,
        subject_id: sub?.id || "",
        chapter_id: c?.id || null,
        kind,
        attempt_id: attemptId,
      });
      await load();
      go(r.url);
    });
  const generateArtifact = (kind, sub = subject, c = chapter) =>
    run(async () => {
      const result = await request("artifacts", {
        syllabus_id: active.id,
        subject_id: sub?.id || "",
        chapter_id: c?.id || null,
        kind,
      });
      setJob(result.job_id);
    });
  const openStudyTool = (tool, sub = subject, c = chapter) => {
    const studyScope = {
      syllabus_id: active.id,
      subject_id: sub.id,
      chapter_id: c?.id || "",
    };
    const topic = c?.title || sub.title;
    if (tool === "quiz") {
      navigate("/question-bank", {
        state: {
          topic,
          studyScope,
          autoGenerateFromContext: true,
          openView: "custom",
        },
      });
    } else {
      navigate("/knowledge-map", {
        state: {
          sourceSummary: topic,
          studyScope,
          autoCreateFromContext: true,
        },
      });
    }
  };
  const sourceUrl = (sub, c) => {
    const params = new URLSearchParams({
      syllabus: active.id,
      subject: sub.id,
    });
    if (c) params.set("chapter", c.id);
    return `/contexthub?${params}`;
  };
  const startPaper = (pid) =>
    run(async () => {
      const r = await request(`papers/${pid}/attempts`);
      go(`/study/attempt/${r.attempt_id}`);
    });
  const submitAttempt = () =>
    run(async () => {
      const r = await request(`attempts/${detail.id}/submit`, {
        answers,
        ai_grade: false,
      });
      setDetail(r);
      await load();
    });
  const timeRemaining = detail?.deadline
    ? Math.max(
        0,
        Math.ceil(
          (Date.parse(detail.deadline) - (now + (detail.__clockOffset || 0))) /
            1000,
        ),
      )
    : 0;
  useEffect(() => {
    if (
      view === "attempt" &&
      detail?.status === "in_progress" &&
      timeRemaining === 0 &&
      autoSubmitted.current !== detail.id
    ) {
      autoSubmitted.current = detail.id;
      submitAttempt();
    }
  }, [view, detail?.id, detail?.status, timeRemaining]); // server rejects edits after its deadline
  useEffect(() => {
    if (view !== "attempt" || detail?.status !== "in_progress") return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        await apiRequest(`study/attempts/${detail.id}/answers`, {
          method: "PUT",
          body: JSON.stringify({ answers }),
          signal: controller.signal,
        });
        if (!controller.signal.aborted) setSaved("Answers saved");
      } catch (e) {
        if (!controller.signal.aborted) {
          setSaved("Not saved — please retry");
          setError(e.message);
        }
      }
    }, 800);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [answers, detail?.id, detail?.status, view]);
  useEffect(() => {
    if (view !== "attempt" || detail?.status !== "in_progress") return;
    const warn = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [view, detail?.status]);
  const download = (pid) =>
    run(async () => {
      const res = await fetch(`${API_URL}/study/papers/${pid}/pdf`, {
        headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
      });
      if (!res.ok) {
        const error = await res.json().catch(() => null);
        throw new Error(error?.detail || "Could not export this paper. Please retry.");
      }
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `cerbyl-paper-${pid}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  const chapterUrl = (sub, c) => `/study/subjects/${sub.id}/${c.id}`;
  const starter = () => run(async () => {
    const paper = await request("papers/starter", { syllabus_id: active.id });
    await load();
    go(`/study/paper/${paper.paper_id}`);
  });
  const starterHere = data?.starter_available && subject?.id === "mathematics" && chapter?.id === "probability";
  const chapterTitleFor = item => {
    const sub = active?.subjects.find(subject => subject.id === item.subject_id);
    return sub?.chapters.find(chapter => chapter.id === item.chapter_id)?.title || sub?.title || "";
  };
  const score = (sub, c) => data?.scores[`${sub.id}:${c.id}`];
  const weak =
    active?.subjects
      .flatMap((sub) =>
        sub.chapters.map((c) => ({ sub, c, score: score(sub, c) })),
      )
      .filter((x) => x.score?.percent != null && x.score.percent < 70)
      .sort((a, b) => a.score.percent - b.score.percent) || [];
  const action = (label, fn, Icon = ChevronRight, primary = false) => (
    <button
      type="button"
      className={primary ? "study-primary" : ""}
      onClick={fn}
      disabled={busy || Boolean(job)}
    >
      {label}
      <Icon size={16} />
    </button>
  );
  const chapterRows = (sub) =>
    sub.chapters.map((c, i) => {
      const sc = score(sub, c);
      return (
        <Link className="study-chapter-row" key={c.id} to={chapterUrl(sub, c)}>
          <span className="study-index">{String(i + 1).padStart(2, "0")}</span>
          <span>
            <strong>{c.title}</strong>
            <small>
              {c.unit}
              {c.unit_marks ? ` · ${c.unit_marks} marks across this unit` : ""}
            </small>
          </span>
          <span className="study-score">
            {sc?.percent != null ? `${sc.percent}%` : "Not practised"}
          </span>
          <ChevronRight size={16} />
        </Link>
      );
    });
  const paperRows = (papers) =>
    papers.length ? (
      papers.map((p) => (
        <div className="study-paper-row" key={p.id}>
          <FileText size={20} />
          <div>
            <Link to={`/study/paper/${p.id}`}>{p.title}</Link>
            <small>
              {p.total_marks} marks · {p.duration_minutes} min ·{" "}
              {p.source === "private_upload"
                ? "Your private upload"
                : "Practice paper"}
            </small>
          </div>
          {action("Attempt", () => startPaper(p.id))}
        </div>
      ))
    ) : (
      <Blank>
        Your papers will appear here after you upload and review them.
      </Blank>
    );
  const materialRows = (materials) =>
    materials.length ? (
      materials.map((m) => (
        <div className="study-paper-row" key={m.id}>
          <FileText size={18} />
          <div>
            <strong>{m.title}</strong>
            <small>
              {m.status === "queued"
                ? m.progress || "Extracting · you can leave this page"
                : m.status === "review"
                  ? "Ready for your review"
                  : m.status === "failed"
                    ? "Could not process this upload"
                    : m.kind === "notes"
                      ? "Private chapter notes"
                      : "Added to your private bank"}
            </small>
            {m.error && <p className="study-error">{m.error}</p>}
          </div>
          {m.status === "review" &&
            action("Review tags", () => go(`/study/review/${m.id}`))}
          {m.status === "ready" &&
            action("Read notes", () => go(`/study/review/${m.id}`))}
          {m.status === "failed" &&
            action("Retry", () =>
              run(async () => {
                await request(`materials/${m.id}/retry`);
                await load();
              }),
            )}
        </div>
      ))
    ) : (
      <Blank>No material yet. Add a school paper or your chapter notes.</Blank>
    );

  let content;
  if (switchingSyllabus) content = <Blank>Opening this syllabus…</Blank>;
  else if (!data)
    content = (
      <Blank>
        {error
          ? "The study workspace could not load."
          : "Loading your study workspace…"}
        {error && action("Retry", () => run(load))}
      </Blank>
    );
  else if (!active && view !== "me") {
    content = (
      <section className="study-panel">
        <h1>Choose your syllabus</h1>
        <p>Select a class or exam to see its subjects and start studying.</p>
        <div className="study-actions">
          <Link to="/ai-chat">Ask AI a question</Link>
          <Link to="/study/me">Create a custom syllabus</Link>
        </div>
      </section>
    );
  } else if (view === "home") {
    const days = data.profile.exam_date
      ? Math.ceil(
          (Date.parse(data.profile.exam_date + "T00:00:00+05:30") - now) /
            86400000,
        )
      : null;
    const last = data.profile.last_chapter?.split("/");
    const ls = active.subjects.find((s) => s.id === last?.[0]);
    const lc = ls?.chapters.find((c) => c.id === last?.[1]);
    content = (
      <>
        <div className="study-workspace-head">
          <div>
            <h1 className="plain-page-title">Study workspace</h1>
            <p>
              {active.title} · {active.academic_year}
            </p>
          </div>
          <div className="study-exam">
            <Clock3 size={22} />
            <span>
              {days == null
                ? "Your next milestone"
                : days >= 0
                  ? "Days to your exam"
                  : "Exam date has passed"}
            </span>
            <strong>
              {days == null ? "Set a date" : days >= 0 ? days : "—"}
            </strong>
            <Link to="/study/me">
              {days == null ? "Add your exam date" : "Manage syllabus & date"}{" "}
              <ArrowUpRight size={14} />
            </Link>
          </div>
        </div>
        <div className="study-actions study-workspace-actions">
          {action(
            "Ask AI tutor",
            () => resource("chat", null, null),
            MessageSquare,
            true,
          )}
          {action("Upload a paper", () => go("/study/upload"), Upload)}
          {action("ContextHub", () => go("/contexthub"), Layers)}
          {action("Weak Areas", () => go("/weaknesses"), BookOpen)}
        </div>
        <StudyRecentWork data={data} chapterTitle={chapterTitleFor} />
        {data.starter_available && !data.attempts.length && !data.papers.length && (
          <section className="study-panel study-starter">
            <div><h2>Try a reviewed starter paper</h2><p>Practice Class 10 Probability and get feedback on your first attempt.</p></div>
            {action("Open Probability starter paper", starter, BookOpen)}
          </section>
        )}
        <div className="study-section-heading">
          <h2>Your subjects</h2>
          <span>
            {active.title} · {active.subjects.length} subjects
          </span>
        </div>
        <div className="study-subject-grid">
          {active.subjects.map((sub) => (
            <Link
              to={`/study/subjects/${sub.id}`}
              className="study-subject-tile"
              key={sub.id}
            >
              <h3>{sub.title}</h3>
              <span>
                {sub.chapters.length} chapters <ChevronRight size={16} />
              </span>
            </Link>
          ))}
        </div>
        <div className="study-columns">
          <section className="study-panel">
            <p className="study-eyebrow">PICK UP WHERE YOU LEFT OFF</p>
            <h2>{lc?.title || "Start with one chapter"}</h2>
            <p>
              {lc
                ? ls.title
                : "Open a chapter to connect your notes, AI tutor and learning path."}
            </p>
            {action(
              lc ? "Continue learning" : "Choose a chapter",
              () => go(lc ? chapterUrl(ls, lc) : "/study/subjects"),
              Route,
            )}
          </section>
          <section className="study-panel">
            <p className="study-eyebrow">BASED ON YOUR PRACTICE</p>
            <h2>Where to focus next</h2>
            {weak.length ? (
              weak.slice(0, 3).map(({ sub, c, score: sc }) => (
                <Link
                  className="study-focus"
                  key={sub.id + c.id}
                  to={chapterUrl(sub, c)}
                >
                  <span>{c.title}<small className="study-evidence-text">{sc.graded_questions ?? sc.graded ?? 0} graded questions · {sc.source === "quiz" ? "Quiz" : "Paper"}{sc.estimated ? " · Includes estimates" : ""}</small></span>
                  <strong>
                    {sc.percent}% <ChevronRight size={14} />
                  </strong>
                </Link>
              ))
            ) : (
              <p>
                {data.attempts.some(a => a.status === "completed")
                  ? "No chapter is currently flagged from your graded work."
                  : "Complete a practice paper to see which chapters need another look."}
              </p>
            )}
          </section>
        </div>
        <div className="study-section-heading">
          <h2>Recent uploads</h2>
          <Link to="/study/upload">
            Add material <Plus size={14} />
          </Link>
        </div>
        {materialRows(data.materials.slice(0, 4))}
      </>
    );
  } else if (view === "subjects" && !chapter) {
    content = (
      <>
        <p className="study-eyebrow">
          {active.title} / {active.academic_year}
        </p>
        <h1>{subject?.title || "Your subjects"}</h1>
        {subject ? (
          <>
            <div className="study-actions">
              {action(
                "Ask AI tutor",
                () => resource("chat", null, subject),
                MessageSquare,
                true,
              )}
              {action(
                "Generate notes",
                () => generateArtifact("note"),
                FileText,
              )}
              {action(
                "Generate flashcards",
                () => generateArtifact("flashcards"),
                Layers,
              )}
            </div>
            <details className="study-more-tools">
              <summary>More subject tools</summary>
              <div className="study-actions">
                {action("Create quiz", () => openStudyTool("quiz"), FileText)}
                {action(
                  "Create knowledge map",
                  () => openStudyTool("map"),
                  Route,
                )}
                {action(
                  "Upload a paper",
                  () => go(`/study/upload?subject=${subject.id}`),
                  Upload,
                )}
                {external(subject.source_url, "Official curriculum")}
                {external(subject.sample_url, "Official sample papers")}
              </div>
            </details>
            <StudySources
              syllabusId={active.id}
              subjectId={subject.id}
              contextUrl={sourceUrl(subject)}
            />
            {data.resources
              .filter(
                (item) => item.subject_id === subject.id && !item.chapter_id,
              )
              .map((item) => (
                <Link className="study-focus" to={item.url} key={item.id}>
                  {item.title} <ArrowUpRight size={16} aria-hidden="true" />
                </Link>
              ))}
            <h2>Chapters</h2>
            <div className="study-ledger">{chapterRows(subject)}</div>
          </>
        ) : (
          active.subjects.map((sub) => (
            <section key={sub.id} className="study-subject-section">
              <h2>
                <Link to={`/study/subjects/${sub.id}`}>
                  {sub.title} <ArrowUpRight size={17} />
                </Link>
              </h2>
              <div className="study-ledger">{chapterRows(sub)}</div>
            </section>
          ))
        )}
      </>
    );
  } else if (chapter) {
    const resources = data.resources.filter(
      (r) => r.subject_id === subject.id && r.chapter_id === chapter.id,
    );
    content = (
      <>
        <nav className="study-breadcrumb">
          <Link to="/study/subjects">{active.title}</Link>
          <ChevronRight size={12} />
          <Link to={`/study/subjects/${subject.id}`}>{subject.title}</Link>
        </nav>
        <div className="study-title-row">
          <div>
            <p className="study-eyebrow">{chapter.unit}</p>
            <h1>{chapter.title}</h1>
          </div>
          {action("Ask AI tutor", () => resource("chat"), MessageSquare, true)}
        </div>
        <p className="study-muted">{chapter.assessment_note}</p>
        <div className="study-chapter-actions">
          <Link to={sourceUrl(subject, chapter)}>Manage sources in ContextHub</Link>
          <details className="study-more-tools">
            <summary>Study tools</summary>
            <div className="study-actions">
              {action("Generate notes", () => generateArtifact("note"), FileText)}
              {action("Generate flashcards", () => generateArtifact("flashcards"), Layers)}
              {action("Create quiz", () => openStudyTool("quiz"), FileText)}
              {action("Create knowledge map", () => openStudyTool("map"), Route)}
            </div>
          </details>
        </div>
        <div className="study-tabs">
          {["learn", "questions", "my material", "practice"].map((t) => (
            <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
              {t}
            </button>
          ))}
        </div>
        {tab === "learn" && (
          <div className="study-columns">
            <section className="study-panel">
              <p className="study-eyebrow">YOUR CHAPTER CHECKLIST</p>
              <h2>What you’ll work on</h2>
              <ul className="study-topic-list">
                {chapter.topics.map((t) => (
                  <li key={t}>
                    <BookOpen size={17} />
                    {t}
                  </li>
                ))}
              </ul>
              {external(subject.source_url, "Read the official syllabus")}
              <div className="study-actions">
                {action("Create learning path", () => resource("path"), Route)}
                {action(
                  "Start chapter notes",
                  () => resource("note"),
                  FileText,
                )}
              </div>
            </section>
            <section className="study-panel">
              <h2>Continue studying</h2>
              {resources.length ? (
                resources.map((r) => (
                  <Link className="study-focus" to={r.url} key={r.id}>
                    <span>{studyResourceLabel(r, chapter.title)}</span>
                    <ArrowUpRight size={16} />
                  </Link>
                ))
              ) : (
                <p className="study-muted">
                  Your chapter tools will appear here as you use them.
                </p>
              )}
            </section>
          </div>
        )}
        {tab === "questions" && (
          <>
            <label>
              Question type
              <select
                value={questionType}
                onChange={(e) => setQuestionType(e.target.value)}
              >
                <option value="">All types</option>
                {["mcq", "short", "long", "case"].map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </label>
            {questions.length ? (
              questions.map((q) => (
                <section className="study-panel" key={q.id}>
                  <div className="study-question-heading">
                    <strong>
                      {q.type.toUpperCase()} · PRIVATE QUESTION BANK
                    </strong>
                    <span>{q.marks} marks</span>
                  </div>
                  <p className="study-question-text">{q.text}</p>
                  <details>
                    <summary>Marking key</summary>
                    <p>{q.answer || "No marking key supplied."}</p>
                    <p>{q.explanation}</p>
                  </details>
                </section>
              ))
            ) : (
              <Blank>
                <span>No reviewed questions in this chapter yet.</span>
                {starterHere
                  ? action("Open Probability starter paper", starter, BookOpen, true)
                  : <Link to={`/study/upload?subject=${subject.id}&chapter=${chapter.id}`}>Upload a paper for review</Link>}
              </Blank>
            )}
          </>
        )}
        {tab === "my material" && (
          <>
            <StudySources
              syllabusId={active.id}
              subjectId={subject.id}
              chapterId={chapter.id}
              contextUrl={sourceUrl(subject, chapter)}
            />
            {action(
              "Upload chapter material",
              () =>
                go(`/study/upload?subject=${subject.id}&chapter=${chapter.id}`),
              Upload,
              true,
            )}
            {materialRows(
              data.materials.filter(
                (m) =>
                  m.subject_id === subject.id && m.chapter_id === chapter.id,
              ),
            )}
          </>
        )}
        {tab === "practice" && (
          <section className="study-panel">
            <h2>Turn understanding into practice</h2>
            <p>
              Build a chapter test from your reviewed questions. Your results
              will guide what to revisit.
            </p>
            {action(
              "Build a chapter test",
              () => {
                setBuildMode("chapter");
                go(`/study/practice?subject=${subject.id}&chapter=${chapter.id}`);
              },
              Layers,
              true,
            )}
            {starterHere && action("Open Probability starter paper", starter, BookOpen)}
            {resources
              .filter((r) => r.kind === "flashcards")
              .map((r) => (
                <Link className="study-focus" key={r.id} to={r.url}>
                  Review mistake flashcards <ArrowUpRight size={16} />
                </Link>
              ))}
          </section>
        )}
      </>
    );
  } else if (view === "papers") {
    content = (
      <>
        <div className="study-title-row">
          <div>
            <p className="study-eyebrow">YOUR PRIVATE QUESTION BANK</p>
            <h1>Paper library</h1>
          </div>
          {action("Upload a paper", () => go("/study/upload"), Upload, true)}
        </div>
        <div className="study-actions">
          {external(
            active.sample_url,
            "Official sample papers & marking schemes",
          )}
          {action(
            "Build a practice paper",
            () => go("/study/practice"),
            Layers,
          )}
        </div>
        {paperRows(data.papers)}
        <h2>Uploads & processing</h2>
        {materialRows(data.materials.filter((m) => m.kind === "paper"))}
      </>
    );
  } else if (view === "upload") {
    const params = new URLSearchParams(location.search);
    const sub =
      active.subjects.find(
        (s) => s.id === (selectedSubject || params.get("subject")),
      ) || formSubject;
    content = (
      <>
        <p className="study-eyebrow">ADD → REVIEW → PRACTISE</p>
        <h1>Bring your material in.</h1>
        <p className="study-intro">
          Upload a school paper or chapter notes. Your material stays private to
          your account.
        </p>
        <form
          className="study-panel study-form"
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            form.set("syllabus_id", active.id);
            if (!form.get("file")?.size) form.delete("file");
            run(async () => {
              const r = await request("materials", form);
              await load();
              go(
                r.kind === "notes"
                  ? `/study/subjects/${r.subject_id}/${r.chapter_id}?tab=material`
                  : r.status === "review"
                    ? `/study/review/${r.id}`
                    : "/study/papers",
              );
            });
          }}
        >
          <label>
            Title
            <input
              name="title"
              required
              maxLength={200}
              placeholder="e.g. Mathematics pre-board, December"
            />
          </label>
          <div className="study-form-grid">
            <label>
              Subject
              <select
                name="subject_id"
                value={sub?.id}
                onChange={(e) => setSelectedSubject(e.target.value)}
              >
                {active.subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Chapter
              <select
                key={sub?.id}
                name="chapter_id"
                required={materialKind === "notes"}
                defaultValue={params.get("chapter") || ""}
              >
                <option value="">
                  {materialKind === "notes"
                    ? "Choose a chapter"
                    : "Whole subject / choose in review"}
                </option>
                {sub?.chapters.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            Material type
            <select
              name="kind"
              value={materialKind}
              onChange={(e) => setMaterialKind(e.target.value)}
            >
              <option value="paper">Question paper</option>
              <option value="notes">Chapter notes</option>
            </select>
          </label>
          <label className="study-drop">
            <Upload size={26} />
            <strong>Choose a paper or photo</strong>
            <span>PDF, JPEG, PNG, text or question JSON · up to 8 MB</span>
            <input
              name="file"
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.txt,.json,.md"
            />
          </label>
          <label>
            Or paste the paper / notes
            <textarea
              name="text"
              rows={6}
              maxLength={120000}
              placeholder="Include the marking key if you have it. Missing answers stay ungraded."
            />
          </label>
          <p className="study-muted">
            You’ll review extracted text, marks, answers and chapter tags before
            questions enter your bank.
          </p>
          <button className="study-primary" disabled={busy}>
            {busy ? "Uploading…" : "Upload for review"}{" "}
            <ArrowUpRight size={16} />
          </button>
        </form>
      </>
    );
  } else if (view === "review") {
    const sub = active.subjects.find((x) => x.id === detail?.subject_id);
    content = !detail ? (
      <Blank>Loading material…</Blank>
    ) : (
      <>
        <p className="study-eyebrow">
          PRIVATE UPLOAD /{" "}
          {detail.kind === "notes" ? "CHAPTER NOTES" : "REVIEW BEFORE SAVING"}
        </p>
        <h1>{detail.title}</h1>
        {detail.kind === "notes" ? (
          <article className="study-panel study-notes">{detail.text}</article>
        ) : (
          <>
            <p className="study-intro">
              Check every question and chapter tag. Keep the answer blank if no
              marking key is available.
            </p>
            <div className="study-review-settings study-form-grid">
              <label>
                Time limit (minutes)
                <input type="number" min="5" max="300" value={reviewDuration}
                  placeholder="Based on marks if left blank" onChange={e => setReviewDuration(e.target.value)} />
              </label>
              {detail.suggested_duration && <p className="study-muted">Original paper suggests {detail.suggested_duration} minutes. Adjust this if you are saving an excerpt.</p>}
            </div>
            {review.map((q, i) => (
              <section className="study-panel study-review" key={q.source_number ? `source-${q.source_number}` : i}>
                <div className="study-section-heading">
                  <h2>Question {i + 1}</h2>
                  <span className={q.confidence < 0.8 ? "study-attention" : ""}>
                    {q.needs_review || q.confidence < 0.8
                      ? "Needs a closer look"
                      : "Review extracted content"}
                  </span>
                </div>
                {q.needs_review && <p className="study-muted">Compare with the original page. Check the question, alternatives, options and chapter before saving.</p>}
                {!q.chapter_id && <p className="study-attention">Choose a chapter for this question.</p>}
                {q.type === "mcq" && new Set(q.options.map(value => value.trim())).size !== q.options.length &&
                  <p className="study-attention">Repeated options detected. Check the original page and correct the choices.</p>}
                <label>
                  Question text
                  <textarea
                    value={q.text}
                    rows={3}
                    onChange={(e) =>
                      setReview(
                        review.map((x, j) =>
                          j === i ? { ...x, text: e.target.value } : x,
                        ),
                      )
                    }
                  />
                </label>
                <div className="study-form-grid">
                  <label>
                    Chapter
                    <select
                      value={q.chapter_id}
                      onChange={(e) =>
                        setReview(
                          review.map((x, j) =>
                            j === i ? { ...x, chapter_id: e.target.value } : x,
                          ),
                        )
                      }
                    >
                      <option value="">Choose chapter</option>
                      {sub?.chapters.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.title}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Marks
                    <input
                      type="number"
                      min="1"
                      max="10"
                      value={q.marks}
                      onChange={(e) =>
                        setReview(
                          review.map((x, j) =>
                            j === i
                              ? { ...x, marks: Number(e.target.value) }
                              : x,
                          ),
                        )
                      }
                    />
                  </label>
                  <label>
                    Question type
                    <select
                      value={q.type}
                      onChange={(e) =>
                        setReview(
                          review.map((x, j) =>
                            j === i ? { ...x, type: e.target.value } : x,
                          ),
                        )
                      }
                    >
                      {["mcq", "short", "long", "case"].map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                  </label>
                </div>
                {q.type === "mcq" && (
                  <label>
                    Options (one per line)
                    <textarea
                      rows={4}
                      value={q.options.join("\n")}
                      onChange={(e) =>
                        setReview(
                          review.map((x, j) =>
                            j === i
                              ? { ...x, options: e.target.value.split("\n") }
                              : x,
                          ),
                        )
                      }
                    />
                  </label>
                )}
                <label>
                  Reviewed answer / marking key
                  <textarea
                    value={q.answer}
                    rows={2}
                    onChange={(e) =>
                      setReview(
                        review.map((x, j) =>
                          j === i ? { ...x, answer: e.target.value } : x,
                        ),
                      )
                    }
                  />
                </label>
                <label>
                  Explanation
                  <textarea
                    value={q.explanation}
                    rows={2}
                    onChange={(e) =>
                      setReview(
                        review.map((x, j) =>
                          j === i ? { ...x, explanation: e.target.value } : x,
                        ),
                      )
                    }
                  />
                </label>
                {!!detail.source_pages && <>
                  <div className="study-form-grid">
                    <label>Original page
                      <input type="number" min="1" max={Math.min(detail.source_pages, 120)}
                        value={q.source_page || ""} onChange={e => setReview(review.map((x, j) =>
                          j === i ? { ...x, source_page: Number(e.target.value) || null } : x))} />
                    </label>
                    <label className="study-check">
                      <input type="checkbox" checked={!!q.requires_figure}
                        onChange={e => setReview(review.map((x, j) => j === i ? { ...x, requires_figure: e.target.checked } : x))} />
                      A figure is needed to answer
                    </label>
                  </div>
                  <StudySourcePage key={`${q.source_page}-${q.requires_figure}`} materialId={detail.id} page={q.source_page} required={q.requires_figure} />
                </>}
                <button
                  onClick={() => setReview(review.filter((_, j) => j !== i))}
                >
                  <X size={14} /> Remove question
                </button>
              </section>
            ))}
            <div className="study-sticky-actions">
              <span>
                {review.length} questions ·{" "}
                {review.reduce((n, q) => n + (q.marks || 0), 0)} marks
              </span>
              {action(
                "Confirm & save paper",
                () =>
                  run(async () => {
                    const missing = review.findIndex(q => !q.chapter_id);
                    if (missing >= 0) {
                      const field = document.querySelectorAll(".study-review")[missing]?.querySelector("select");
                      field?.focus();
                      throw new Error(`Choose a chapter for question ${missing + 1} before saving.`);
                    }
                    if (reviewDuration && (!Number.isInteger(Number(reviewDuration)) || Number(reviewDuration) < 5 || Number(reviewDuration) > 300))
                      throw new Error("Choose a time limit from 5 to 300 minutes.");
                    const r = await request(`materials/${detail.id}/confirm`, {
                      questions: review, duration_minutes: reviewDuration ? Number(reviewDuration) : null,
                    });
                    await load();
                    go(`/study/paper/${r.paper_id}`);
                  }),
                Check,
                true,
              )}
            </div>
          </>
        )}
      </>
    );
  } else if (view === "practice") {
    const unitMode = buildMode === "unit_weighted" && formSubject?.unit_weighting;
    const selected = selectedChapters.length && !unitMode
      ? formSubject?.chapters.filter(ch => selectedChapters.includes(ch.id)) : formSubject?.chapters || [];
    const units = new Map();
    for (const ch of selected) {
      const unit = unitMode ? ch.unit : "Selected chapters";
      const info = units.get(unit) || { target: unitMode ? ch.unit_marks : buildMarks, marks: [] };
      info.marks.push(...(data.bank_marks?.[`${formSubject.id}:${ch.id}`] || []));
      units.set(unit, info);
    }
    const incomplete = [...units.entries()].filter(([, item]) => !exactMarks(item.marks, item.target));
    content = (
      <>
        <p className="study-eyebrow">PRACTISE WITH PURPOSE</p>
        <h1>Build your next paper.</h1>
        <p className="study-intro">
          Use your reviewed questions, focus on weaker chapters, or fill gaps
          with original AI questions.
        </p>
        <form
          className="study-panel study-form"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            run(async () => {
              const r = await request("papers/build", {
                syllabus_id: active.id,
                subject_id: formSubject.id,
                chapter_ids: selected.map(c => c.id),
                marks: unitMode ? 80 : buildMarks,
                duration_minutes: Number(f.get("duration")),
                mode: unitMode ? "unit_weighted" : buildMode,
                ai_fill: aiFill,
              });
              if (r.job_id) {
                setJob(r.job_id);
                setNotice("Building your paper. This may take a minute.");
              } else {
                await load();
                go(`/study/paper/${r.paper_id}`);
              }
            });
          }}
        >
          <div className="study-form-grid">
            <label>
              Subject
              <select
                value={formSubject?.id}
                onChange={(e) => {
                  setSelectedSubject(e.target.value);
                  setSelectedChapters([]);
                  setBuildMode("chapter");
                }}
              >
                {active.subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Practice mode
              <select name="mode" value={buildMode} onChange={e => {
                setBuildMode(e.target.value);
                if (e.target.value === "unit_weighted") setBuildMarks(80);
              }}>
                <option value="chapter">Chapter test</option>
                <option value="weak">Weak chapters first</option>
                {formSubject?.unit_weighting && (
                  <option value="unit_weighted">
                    80-mark unit-weighted practice
                  </option>
                )}
              </select>
            </label>
            <label>
              Total marks
              <select name="marks" value={unitMode ? 80 : buildMarks}
                disabled={!!unitMode} onChange={e => setBuildMarks(Number(e.target.value))}>
                <option>20</option>
                <option>40</option>
                <option>80</option>
              </select>
            </label>
            <label>
              Time limit (minutes)
              <input
                name="duration"
                type="number"
                min="5"
                max="300"
                key={unitMode ? "unit-duration" : "chapter-duration"}
                defaultValue={unitMode ? 180 : 40}
                required
              />
            </label>
          </div>
          {!unitMode && <fieldset>
            <legend>
              Chapters <span>(none selected = all chapters)</span>
            </legend>
            <div className="study-check-grid">
              {formSubject?.chapters.map((c) => (
                <label key={c.id}>
                  <input
                    type="checkbox"
                    checked={selectedChapters.includes(c.id)}
                    onChange={(e) =>
                      setSelectedChapters(
                        e.target.checked
                          ? [...selectedChapters, c.id]
                          : selectedChapters.filter((x) => x !== c.id),
                      )
                    }
                  />
                  {c.title}
                </label>
              ))}
            </div>
          </fieldset>}
          {!!incomplete.length && <div className="study-build-availability">
            <p>{aiFill ? "Missing marks will be filled with new AI-checked questions." : "Your reviewed bank cannot yet fill this paper exactly."}</p>
            {unitMode && <ul>{incomplete.map(([unit, info]) => <li key={unit}>{unit} · {info.marks.reduce((a, b) => a + b, 0)} marks available / {info.target} needed</li>)}</ul>}
            {!aiFill && data.starter_available && formSubject?.id === "mathematics" && action("Open Probability starter paper", starter, BookOpen)}
          </div>}
          <label className="study-check">
            <input name="ai_fill" type="checkbox" checked={aiFill} onChange={e => setAiFill(e.target.checked)} />
            Allow AI to fill missing questions using my daily allowance
          </label>
          <p className="study-muted">
            {formSubject?.unit_weighting &&
              "Unit-weighted practice uses the official unit totals. "}
            AI answers are labelled estimates.
          </p>
          <button className="study-primary" disabled={busy || !!job || (!!incomplete.length && !aiFill)}>
            {busy || job ? "Building…" : "Build paper"}
            <Layers size={16} />
          </button>
        </form>
        <h2>Recent attempts</h2>
        {data.attempts.length ? (
          data.attempts.map((a) => (
            <Link
              className="study-focus"
              to={`/study/attempt/${a.id}`}
              key={a.id}
            >
              <span>
                {data.papers.find((p) => p.id === a.paper_id)?.title ||
                  "Practice paper"}
              </span>
              <span>
                {a.status === "completed"
                  ? describeResult(a.result)
                  : a.status === "grading"
                    ? "Grading"
                    : "Resume attempt"}{" "}
                <ChevronRight size={16} />
              </span>
            </Link>
          ))
        ) : (
          <Blank>Your practice history will appear here.</Blank>
        )}
      </>
    );
  } else if (view === "paper") {
    content = !detail ? (
      <Blank>Loading paper…</Blank>
    ) : (
      <>
        <p className="study-eyebrow">
          {detail.source === "private_upload"
            ? "YOUR REVIEWED PAPER"
            : detail.source === "starter" ? "REVIEWED STARTER PAPER" : "YOUR PRACTICE PAPER"}
        </p>
        <h1>{detail.title}</h1>
        <p className="study-intro">
          {detail.questions.length} questions · {detail.total_marks} marks ·{" "}
          {detail.duration_minutes} minutes
        </p>
        <div className="study-actions">
          {action(
            "Start timed attempt",
            () => startPaper(detail.id),
            Clock3,
            true,
          )}
          {action("Download PDF", () => download(detail.id), FileText)}
        </div>
        {detail.questions.map((q, i) => (
          <section className="study-panel" key={i}>
            <div className="study-question-heading">
              <strong>QUESTION {i + 1}</strong>
              <span>{q.marks} marks</span>
            </div>
            <p className="study-question-text">{q.text}</p>
            <StudySourcePage materialId={q.source_material_id} page={q.source_page} required={q.requires_figure} />
            {q.options?.map((opt, j) => (
              <p key={j}>
                {String.fromCharCode(65 + j)}. {opt}
              </p>
            ))}
            <details>
              <summary>
                View marking key
                {q.answer_source === "ai_estimate" ? " · AI estimate" : ""}
              </summary>
              <p>{q.key_needs_review ? "This key is inconsistent and needs review." : q.answer || "No marking key supplied."}</p>
              <p>{q.explanation}</p>
            </details>
          </section>
        ))}
      </>
    );
  } else if (view === "attempt") {
    if (!detail) content = <Blank>Loading attempt…</Blank>;
    else if (detail.status === "grading")
      content = (
        <section className="study-panel">
          <h1>Reviewing written answers</h1>
          <p>
            {detail.grading_error ||
              "Your answers are saved. You can leave this page and return later."}
          </p>
          {detail.grading_error &&
            action("Retry AI grading", () =>
              run(async () =>
                setDetail(await request(`attempts/${detail.id}/grade`)),
              ),
            )}
        </section>
      );
    else if (detail.status === "completed") {
      const grades = resultBreakdown(detail.result, detail.paper);
      content = (
        <>
          <p className="study-eyebrow">PRACTICE COMPLETE</p>
          <div className="study-result-hero">
            <div>
              <h1>Know what to do next.</h1>
              <p>{detail.paper.title}</p>
              <p>
                {detail.result.estimated
                  ? "Includes AI-estimated marks."
                  : "Objective questions checked against your reviewed key."}
              </p>
            </div>
            <dl className="study-result-score study-grade-breakdown">
              <div><dt>Objective marks</dt><dd>{grades.objective.marks ? `${grades.objective.earned} / ${grades.objective.marks}` : "—"}</dd></div>
              <div><dt>AI-estimated marks</dt><dd>{grades.estimated.marks ? `${grades.estimated.earned} / ${grades.estimated.marks}` : "—"}</dd></div>
              <div><dt>Pending or ungraded</dt><dd>{grades.pending}</dd></div>
            </dl>
          </div>
          {detail.can_estimate && (
            <div className="study-panel">
              <p>Compare submitted written answers with your marking key or request an AI estimate.</p>
              {action("Estimate written answers with AI", () =>
                run(async () => setDetail(await request(`attempts/${detail.id}/grade`))))}
            </div>
          )}
          <h2>Your next steps, by chapter</h2>
          {detail.result.chapters.map((c) => {
            const sub = active.subjects.find((x) => x.id === c.subject_id),
              ch = sub?.chapters.find((x) => x.id === c.chapter_id);
            if (!ch) return null;
            return (
              <section className="study-panel" key={c.chapter_id}>
                <div className="study-section-heading">
                  <h2>{ch.title}</h2>
                  <strong>
                    {c.percent == null ? "Not graded" : `${c.percent}%`}
                    {c.estimated ? " · includes estimates" : ""}
                  </strong>
                </div>
                <p className="study-evidence-text">{c.graded_questions ?? detail.result.rows.filter(r => r.chapter_id === c.chapter_id && r.earned != null).length} graded questions in this attempt</p>
                <p>
                  {c.percent == null
                    ? "Review your answers with the marking key."
                    : c.percent < 70
                      ? "Revisit this chapter, then try a fresh set of questions."
                      : "A strong start. Keep practising to check your understanding."}
                </p>
                <div className="study-actions">
                  {action(
                    "Ask AI tutor",
                    () => resource("chat", ch, sub, detail.id),
                    MessageSquare,
                  )}
                  {action(
                    "Create learning path",
                    () => resource("path", ch, sub, detail.id),
                    Route,
                  )}
                  {c.earned < c.graded_marks &&
                    action(
                      "Mistakes to flashcards",
                      () => resource("flashcards", ch, sub, detail.id),
                      Layers,
                    )}
                </div>
              </section>
            );
          })}
          <h2>Answer review</h2>
          {detail.result.rows.map((r) => {
            const q = detail.paper.questions[r.index];
            return (
              <section className="study-panel" key={r.index}>
                <div className="study-question-heading">
                  <strong>QUESTION {r.index + 1}</strong>
                  <span>
                    {r.earned ?? "—"} / {r.marks}{" "}
                    {r.method === "ai_estimate" ? "· estimated" : ""}
                  </span>
                </div>
                <p>{q.text}</p>
                <StudySourcePage materialId={q.source_material_id} page={q.source_page} />
                <p>
                  <strong>Your answer:</strong>{" "}
                  {detail.answers[String(r.index)] || "Not answered"}
                </p>
                <p>
                  <strong>Marking key:</strong> {q.key_needs_review ? "Needs review" : q.answer || "Not supplied"}
                </p>
                <p className="study-muted">{r.feedback}</p>
              </section>
            );
          })}
        </>
      );
    } else
      content = (
        <>
          <div className="study-attempt-bar">
            <Link to="/study/practice">Practice</Link>
            <strong role="timer" aria-label="Time remaining">
              {Math.floor(timeRemaining / 60)}:
              {String(timeRemaining % 60).padStart(2, "0")} remaining
            </strong>
            <span>
              {Object.values(answers).filter(Boolean).length}/
              {detail.paper.questions.length} answered
            </span>
          </div>
          <h1>{detail.paper.title}</h1>
          <p className="study-muted">
            Answers save automatically. Check the saved status before leaving.
            At the deadline, your last saved answers are submitted.
          </p>
          {detail.paper.questions.map((q, i) => (
            <section className="study-panel" key={i}>
              <div className="study-question-heading">
                <strong>QUESTION {i + 1}</strong>
                <span>{q.marks} marks</span>
              </div>
              <p className="study-question-text" id={`question-${i}`}>
                {q.text}
              </p>
              <StudySourcePage materialId={q.source_material_id} page={q.source_page} required={q.requires_figure} />
              {q.type === "mcq" ? (
                <div
                  className="study-options"
                  role="group"
                  aria-labelledby={`question-${i}`}
                >
                  {q.options.map((opt, j) => (
                    <label
                      key={j}
                      className={answers[String(i)] === opt ? "selected" : ""}
                    >
                      <input
                        type="radio"
                        name={`q${i}`}
                        value={opt}
                        checked={answers[String(i)] === opt}
                        onChange={() => {
                          setAnswers({ ...answers, [i]: opt });
                          setSaved("Unsaved changes");
                        }}
                      />
                      <span>{String.fromCharCode(65 + j)}</span>
                      {opt}
                    </label>
                  ))}
                </div>
              ) : (
                <label>
                  Your answer
                  <textarea
                    rows={5}
                    maxLength={12000}
                    value={answers[String(i)] || ""}
                    onChange={(e) => {
                      setAnswers({ ...answers, [i]: e.target.value });
                      setSaved("Unsaved changes");
                    }}
                  />
                </label>
              )}
            </section>
          ))}
          <div className="study-sticky-actions">
            <span role="status">{saved || "Your answers are private"}</span>
            <div className="study-actions">
              {action(
                "Save answers",
                () =>
                  run(async () => {
                    await request(
                      `attempts/${detail.id}/answers`,
                      { answers },
                      "PUT",
                    );
                    setSaved("Answers saved");
                  }),
                Check,
              )}
              {action("Submit attempt", () => {
                if (detail.paper.questions.some((_, i) => !String(answers[i] || "").trim())) setSubmitPending(true);
                else submitAttempt();
              }, ArrowUpRight, true)}
            </div>
          </div>
          {submitPending && (
            <section ref={submitConfirmation} tabIndex={-1} className="study-panel" aria-label="Confirm submission with unanswered questions">
              <h2>Some questions are unanswered</h2>
              <p>You can keep working or submit the answers you have.</p>
              <div className="study-actions">
                {action("Keep working", () => setSubmitPending(false))}
                {action("Submit anyway", () => { setSubmitPending(false); submitAttempt(); }, Check, true)}
              </div>
            </section>
          )}
        </>
      );
  } else if (view === "me") {
    content = (
      <>
        <p className="study-eyebrow">MAKE THIS WORKSPACE YOURS</p>
        <h1>My syllabus</h1>
        <form
          className="study-panel study-form"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            run(async () => {
              await request(
                "profile",
                {
                  syllabus_id: Number(f.get("syllabus")),
                  exam_date: f.get("exam_date") || null,
                },
                "PUT",
              );
              await load();
              setNotice("Syllabus preferences saved.");
            });
          }}
        >
          <label>
            Active syllabus
            <select
              name="syllabus"
              defaultValue={active?.id ?? ""}
              key={active?.id}
              required
            >
              <option value="" disabled>
                Choose a syllabus
              </option>
              {syllabusOptions}
            </select>
          </label>
          <label>
            Next exam date
            <input
              name="exam_date"
              type="date"
              defaultValue={data.profile.exam_date || ""}
            />
          </label>
          <button className="study-primary" disabled={busy}>
            Save preferences <Check size={16} />
          </button>
        </form>
        <h2>Bring your own syllabus</h2>
        <p className="study-intro">
          Organise any course into subjects and chapters. Custom syllabuses are
          private.
        </p>
        <form
          className="study-panel study-form"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            run(async () => {
              await request("syllabuses", {
                title: f.get("title"),
                subjects: customSubjects.map((s) => ({
                  title: s.title,
                  chapters: s.chapters
                    .split("\n")
                    .filter((x) => x.trim())
                    .map((x) => ({ title: x.trim() })),
                })),
              });
              await load();
              go("/study/subjects");
            });
          }}
        >
          <label>
            Syllabus name
            <input
              name="title"
              required
              maxLength={160}
              placeholder="e.g. My foundation course"
            />
          </label>
          {customSubjects.map((s, i) => (
            <fieldset key={i}>
              <legend>Subject {i + 1}</legend>
              <label>
                Subject name
                <input
                  value={s.title}
                  required
                  maxLength={160}
                  onChange={(e) =>
                    setCustomSubjects(
                      customSubjects.map((x, j) =>
                        j === i ? { ...x, title: e.target.value } : x,
                      ),
                    )
                  }
                />
              </label>
              <label>
                Chapters (one per line)
                <textarea
                  value={s.chapters}
                  required
                  rows={5}
                  onChange={(e) =>
                    setCustomSubjects(
                      customSubjects.map((x, j) =>
                        j === i ? { ...x, chapters: e.target.value } : x,
                      ),
                    )
                  }
                />
              </label>
              {customSubjects.length > 1 && (
                <button
                  type="button"
                  onClick={() =>
                    setCustomSubjects(customSubjects.filter((_, j) => j !== i))
                  }
                >
                  Remove subject
                </button>
              )}
            </fieldset>
          ))}
          <div className="study-actions">
            {action(
              "Add subject",
              () =>
                setCustomSubjects([
                  ...customSubjects,
                  { title: "", chapters: "" },
                ]),
              Plus,
            )}
            <button className="study-primary" disabled={busy}>
              Create custom syllabus <ArrowUpRight size={16} />
            </button>
          </div>
        </form>
      </>
    );
  } else
    content = (
      <Blank>
        This page isn’t available.{" "}
        <Link to="/study">Go to your study workspace</Link>
      </Blank>
    );
  return (
    <div className="study-workspace with-social-chrome">
      <SocialHubChrome
        noSidebar={mobile}
        brandKicker="Study"
        sideSections={[
          {
            label: active?.title || "Study workspace",
            items: NAV.map(([id, label, icon]) => ({
              label,
              icon,
              active: view === id || (id === "home" && !bits[1]),
              onClick: () => go(`/study/${id}`),
            })),
          },
        ]}
      >
        <div className="study-root" ref={workspaceScroll}>
          {error && (
            <div className="study-error" role="alert">
              {error}
              <button aria-label="Dismiss error" onClick={() => setError("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {job && (
            <div className="study-notice" role="status">
              Preparing your study material…
            </div>
          )}
          {notice && (
            <div className="study-notice" role="status">
              {notice}
            </div>
          )}
          {data &&
            view !== "me" &&
            (!active ||
              ["home", "subjects", "papers", "practice"].includes(view)) && (
              <div className="study-syllabus-switcher">
                <label>
                  Study syllabus
                  <select
                    value={active?.id ?? ""}
                    disabled={busy || switchingSyllabus}
                    onChange={(event) =>
                      switchSyllabus(Number(event.target.value))
                    }
                  >
                    <option value="" disabled>
                      Choose a class or exam
                    </option>
                    {syllabusOptions}
                  </select>
                </label>
                <Link to="/study/me">Manage syllabuses</Link>
              </div>
            )}
          {content}
        </div>
      </SocialHubChrome>
      {mobile && (
        <nav className="study-mobile-nav" aria-label="Study navigation">
          {NAV.map(([id, label, Icon]) => (
            <Link
              key={id}
              to={`/study/${id}`}
              aria-current={view === id ? "page" : undefined}
            >
              <Icon size={19} />
              <span>{label}</span>
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}
