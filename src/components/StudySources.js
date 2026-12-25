import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import { apiRequest } from "../config/api";

export default function StudySources({
  syllabusId,
  subjectId,
  chapterId,
  contextUrl,
}) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError("");
    const query = new URLSearchParams({
      syllabus_id: syllabusId,
      subject_id: subjectId,
      chapter_id: chapterId || "",
    });
    apiRequest(`study/sources?${query}`, { signal: controller.signal })
      .then(setResult)
      .catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [syllabusId, subjectId, chapterId]);

  const documents = [
    ...new Map(result?.documents.map((doc) => [doc.doc_id, doc])).values(),
  ];
  return (
    <section className="study-sources" aria-label="ContextHub sources">
      <header className="study-section-heading">
        <h2>Sources</h2>
        <Link to={contextUrl}>Manage in ContextHub</Link>
      </header>
      {error ? (
        <p role="alert">
          Sources could not load. Open ContextHub to try again.
        </p>
      ) : !result ? (
        <p role="status">Loading linked sources…</p>
      ) : documents.length ? (
        <ul>
          {documents.map((doc) => (
            <li key={doc.doc_id}>
              <FileText size={16} aria-hidden="true" />
              <Link to={`/contexthub/file/${doc.doc_id}`}>{doc.title}</Link>
              {doc.status !== "ready" && <span>{doc.status}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="study-muted">
          Link a document from your library or upload one in ContextHub.
        </p>
      )}
    </section>
  );
}
