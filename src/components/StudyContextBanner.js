import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BookOpen, ChevronRight } from "lucide-react";
import { apiRequest } from "../config/api";
import "../pages/StudyHub.css";
export default function StudyContextBanner({ kind, targetId }) {
  const [context, setContext] = useState(null);
  useEffect(() => {
    let active = true;
    setContext(null);
    if (targetId)
      apiRequest(`study/context/${kind}/${targetId}`)
        .then((c) => {
          if (active) setContext(c);
        })
        .catch(() => {});
    return () => {
      active = false;
    };
  }, [kind, targetId]);
  if (!context) return null;
  return (
    <div className="study-context-banner">
      <BookOpen size={14} />
      <Link to={context.url}>
        {[context.syllabus, context.subject].filter(Boolean).join(" · ")}
      </Link>
      {context.chapter && (
        <>
          <ChevronRight size={12} aria-hidden="true" />
          <span>{context.chapter}</span>
        </>
      )}
    </div>
  );
}
