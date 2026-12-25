import { useEffect, useState } from "react";
import { API_URL } from "../config/api";

export default function StudySourcePage({ materialId, page, required = false }) {
  const [open, setOpen] = useState(required);
  const [image, setImage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    if (!materialId || !page || !open) return undefined;
    const controller = new AbortController();
    let url = "";
    setImage("");
    setError("");
    fetch(`${API_URL}/study/materials/${materialId}/pages/${page}`, {
      headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
      signal: controller.signal,
    }).then(response => {
      if (!response.ok) throw new Error("The original page could not be opened.");
      return response.blob();
    }).then(blob => {
      if (!controller.signal.aborted) {
        url = URL.createObjectURL(blob);
        setImage(url);
      }
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [materialId, page, open]);
  if (!materialId || !page) return null;
  return <details className="study-original-page" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>{required ? "Figure on original page" : "Original page"} {page}</summary>
    {open && (image
      ? <a href={image} target="_blank" rel="noreferrer"><img src={image} alt={`Original uploaded page ${page}`} /></a>
      : <p role={error ? "alert" : "status"}>{error || "Loading original page…"}</p>)}
  </details>;
}
