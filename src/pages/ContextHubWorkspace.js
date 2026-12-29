import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { apiRequest } from '../config/api';
import {
  Brain, Check, FileText, Folder, Layers,
  Loader2, Lock, MessageCircle, Pencil, Package,
  Plus, RefreshCw, Search, Target, Trash2, Upload, X
} from 'lucide-react';
import contextService from '../services/contextService';
import { queuedAIJsonFetch } from '../services/aiJobService';
import SocialHubChrome from '../components/SocialHubChrome';
import './ContextHubWorkspace.css';

/*
 * THESIS: Context Hub is a focused source-composition desk, three tabs only.
 * STORY: build a working deck of sources, keep a plain library of everything you've uploaded, add new sources.
 * FORM: standardized shared sidebar (same component every other page uses); no nested browsing UI.
 */

const DECK_KEY = 'ctx_selected_doc_ids';
const DECK_LIMIT = 8;
const MAX_FILE_SIZE = 50 * 1024 * 1024;
const SUPPORTED_FILE_EXTENSIONS = ['pdf', 'docx', 'pptx', 'txt', 'md', 'png', 'jpg', 'jpeg', 'webp'];

const NAV_ITEMS = [
  { id: 'desk', label: 'My Deck', icon: Package },
  { id: 'library', label: 'My Library', icon: Lock },
  { id: 'upload', label: 'Upload', icon: Upload },
];

const OUTPUTS = [
  { id: 'chat', label: 'Ask', description: 'Grounded conversation', icon: MessageCircle, color: '#caa7ff' },
  { id: 'flashcards', label: 'Cards', description: 'Recall practice', icon: Layers, color: '#79d9ad' },
  { id: 'notes', label: 'Notes', description: 'Structured synthesis', icon: FileText, color: '#8bb9ff' },
  { id: 'quiz', label: 'Quiz', description: 'Test understanding', icon: Brain, color: '#f0ad73' },
  { id: 'roadmap', label: 'Map', description: 'Connect concepts', icon: Target, color: '#65d7df' },
];

const readDeck = () => {
  try {
    const value = JSON.parse(localStorage.getItem(DECK_KEY) || '[]');
    return Array.isArray(value)
      ? Array.from(new Set(value.map(String).filter(Boolean))).slice(0, DECK_LIMIT)
      : [];
  } catch {
    return [];
  }
};

const saveDeck = (ids) => {
  try { localStorage.setItem(DECK_KEY, JSON.stringify(ids)); } catch {}
};

const docId = (doc) => String(doc?.doc_id || doc?.id || '');
const docName = (doc) => doc?.filename || doc?.title || 'Untitled source';
const pretty = (value) => String(value || 'General').replace(/_/g, ' ');
const formatBytes = (bytes) => {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
};

function ContextHubWorkspace() {
  const navigate = useNavigate();
  const { search, state } = useLocation();
  const studyScope = useMemo(() => {
    const query = new URLSearchParams(search);
    const syllabus_id = Number(query.get('syllabus'));
    const subject_id = query.get('subject');
    return syllabus_id > 0 && subject_id
      ? { syllabus_id, subject_id, chapter_id: query.get('chapter') || '' }
      : null;
  }, [search]);
  const [studySources, setStudySources] = useState(null);
  const [activeStudy, setActiveStudy] = useState(null);
  useEffect(() => {
    if (studyScope || !localStorage.getItem('token')) return;
    const controller = new AbortController();
    apiRequest('study/active-context', { signal: controller.signal })
      .then(setActiveStudy).catch(() => {});
    return () => controller.abort();
  }, [studyScope]);
  const loadStudySources = useCallback(async (signal) => {
    if (!studyScope) return;
    const result = await apiRequest(`study/sources?${new URLSearchParams(studyScope)}`, { signal });
    if (!signal?.aborted) setStudySources(result);
  }, [studyScope]);
  const fileInputRef = useRef(null);

  const [view, setView] = useState(studyScope ? 'library' : 'desk');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => (
    typeof window === 'undefined' ? false : window.innerWidth <= 768
  ));
  const [userDocs, setUserDocs] = useState([]);
  const [curriculumDocs, setCurriculumDocs] = useState([]);
  const [folders, setFolders] = useState([]);
  const [deckIds, setDeckIds] = useState(() => {
    const selected = readDeck();
    const id = state?.classDocument;
    return id && !selected.includes(id) && selected.length < DECK_LIMIT ? [...selected, id] : selected;
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('all');
  const [activeFolder, setActiveFolder] = useState('all');
  const [newFolder, setNewFolder] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [folderBusy, setFolderBusy] = useState(false);
  const [progressMap, setProgressMap] = useState({});
  const [uploadSubject, setUploadSubject] = useState('');
  const [uploadFolder, setUploadFolder] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadMessage, setUploadMessage] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [dragging, setDragging] = useState(false);
  const [actionBusy, setActionBusy] = useState('');
  const [rowBusy, setRowBusy] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerQuery, setPickerQuery] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setStudySources(null);
    if (studyScope) {
      setView('library');
      setQuery('');
      setActiveFolder('all');
      loadStudySources(controller.signal).catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    }
    return () => controller.abort();
  }, [studyScope, loadStudySources]);

  const attachStudySource = async (id) => {
    await apiRequest('study/sources', {
      method: 'POST',
      body: JSON.stringify({ ...studyScope, document_id: id }),
    });
    await loadStudySources();
  };

  const toggleStudySource = async (id, link) => {
    setRowBusy(id);
    setError('');
    try {
      if (link) {
        await apiRequest(`study/sources/${link.id}`, { method: 'DELETE' });
        await loadStudySources();
      } else {
        await attachStudySource(id);
      }
    } catch (err) {
      setError(err.message || 'Unable to update the linked source.');
    } finally {
      setRowBusy('');
    }
  };

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError('');
    const [documentResult, folderResult, progressResult] = await Promise.allSettled([
        contextService.listDocuments(),
        contextService.listFolders(),
        contextService.getProgress(),
      ]);

    if (documentResult.status === 'fulfilled') {
      setUserDocs(Array.isArray(documentResult.value?.user_docs) ? documentResult.value.user_docs : []);
      setCurriculumDocs(Array.isArray(documentResult.value?.hs_docs) ? documentResult.value.hs_docs : []);
    } else {
      setUserDocs([]);
      setCurriculumDocs([]);
      setError(documentResult.reason?.message || 'Your sources could not be loaded.');
    }
    if (folderResult.status === 'fulfilled') {
      setFolders(Array.isArray(folderResult.value?.folders) ? folderResult.value.folders : []);
    } else if (documentResult.status === 'fulfilled') {
      setError('Sources loaded, but folder information is temporarily unavailable.');
    }
    if (progressResult.status === 'fulfilled') {
      const nextProgress = {};
      (progressResult.value?.doc_progress || []).forEach((item) => {
        if (item?.doc_id) nextProgress[String(item.doc_id)] = item;
      });
      setProgressMap(nextProgress);
    }
    setLoading(false);
  }, []);

  useEffect(() => { loadWorkspace(); }, [loadWorkspace]);

  useEffect(() => {
    if (sidebarCollapsed) return undefined;
    if (typeof window === 'undefined' || window.innerWidth > 768) return undefined;
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') setSidebarCollapsed(true);
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [sidebarCollapsed]);

  const allDocs = useMemo(() => {
    const map = new Map();
    [...userDocs, ...curriculumDocs].forEach((doc) => map.set(docId(doc), doc));
    return map;
  }, [userDocs, curriculumDocs]);

  useEffect(() => {
    if (loading) return;
    const valid = deckIds.filter((id) => {
      const source = allDocs.get(String(id));
      return source && (!source.status || source.status === 'ready');
    });
    if (valid.length !== deckIds.length) {
      setDeckIds(valid);
      saveDeck(valid);
    }
  }, [allDocs, deckIds, loading]);

  const deckDocs = useMemo(
    () => deckIds.map((id) => allDocs.get(String(id))).filter(Boolean),
    [allDocs, deckIds]
  );

  const deckChunks = deckDocs.reduce((sum, doc) => sum + Number(doc.chunk_count || 0), 0);
  const deckSet = useMemo(() => new Set(deckIds), [deckIds]);
  useEffect(() => {
    if (loading || !state?.classDocument || !allDocs.has(state.classDocument)) return;
    saveDeck(deckIds);
    if (!deckSet.has(state.classDocument)) {
      setError('Your file is in My Library. Remove a source from the deck to make room.');
    }
    navigate('/contexthub', { replace: true, state: null });
  }, [loading, state, allDocs, deckIds, deckSet, navigate]);

  const folderCounts = useMemo(() => {
    const counts = { uncategorized: 0 };
    userDocs.forEach((doc) => {
      const key = doc.folder_id == null ? 'uncategorized' : String(doc.folder_id);
      counts[key] = (counts[key] || 0) + 1;
    });
    return counts;
  }, [userDocs]);

  const filteredUserDocs = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return userDocs.filter((doc) => {
      const folderMatch = activeFolder === 'all'
        || (activeFolder === 'uncategorized' && doc.folder_id == null)
        || String(doc.folder_id) === String(activeFolder);
      const searchMatch = !needle || [
        docName(doc), doc.subject, doc.folder_name, ...(doc.topic_tags || []),
      ].join(' ').toLowerCase().includes(needle);
      return folderMatch && searchMatch;
    });
  }, [activeFolder, query, userDocs]);

  const filteredCurriculumDocs = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return curriculumDocs.filter((doc) => {
      const searchMatch = !needle || [docName(doc), doc.subject, ...(doc.topic_tags || [])]
        .join(' ').toLowerCase().includes(needle);
      return searchMatch;
    });
  }, [curriculumDocs, query]);

  const deskSources = useMemo(() => {
    if (scope === 'mine') return filteredUserDocs;
    if (scope === 'curriculum') return filteredCurriculumDocs;
    return [...filteredUserDocs, ...filteredCurriculumDocs];
  }, [filteredCurriculumDocs, filteredUserDocs, scope]);

  const pickerCandidates = useMemo(() => {
    const needle = pickerQuery.trim().toLowerCase();
    return [...userDocs, ...curriculumDocs].filter((doc) => {
      const id = docId(doc);
      if (!id || deckSet.has(id)) return false;
      if (!needle) return true;
      return [docName(doc), doc.subject, ...(doc.topic_tags || [])]
        .join(' ').toLowerCase().includes(needle);
    });
  }, [curriculumDocs, deckSet, pickerQuery, userDocs]);

  const updateDeck = (next) => {
    const normalized = Array.from(new Set(next.map(String))).slice(0, DECK_LIMIT);
    setDeckIds(normalized);
    saveDeck(normalized);
  };

  const toggleDeck = (id) => {
    const key = String(id);
    if (deckSet.has(key)) updateDeck(deckIds.filter((item) => item !== key));
    else if (deckIds.length < DECK_LIMIT) {
      updateDeck([...deckIds, key]);
      recordAction([key], 'deck');
    }
  };

  const recordAction = (ids, action) => {
    if (!action) return;
    try {
      const key = 'ctx_file_action_stats';
      const stored = JSON.parse(localStorage.getItem(key) || '{}');
      const now = new Date().toISOString();
      ids.forEach((id) => {
        const current = stored[String(id)] || {};
        const actions = { ...(current.actions || {}) };
        actions[action] = Number(actions[action] || 0) + 1;
        stored[String(id)] = {
          ...current,
          actions,
          total_actions: Number(current.total_actions || 0) + 1,
          first_used_at: current.first_used_at || now,
          last_used_at: now,
        };
      });
      localStorage.setItem(key, JSON.stringify(stored));
    } catch {}
  };

  const runOutput = useCallback(async (target, docs = deckDocs) => {
    const ids = Array.from(new Set(docs.map(docId).filter(Boolean))).slice(0, DECK_LIMIT);
    if (!ids.length || actionBusy) return;
    saveDeck(ids);
    setDeckIds(ids);
    const normalizedDocs = ids.map((id) => allDocs.get(String(id))).filter(Boolean);
    const names = normalizedDocs.map(docName).slice(0, 6).join(', ');
    if (target === 'chat' && studyScope) {
      setActionBusy('chat');
      try {
        const chat = await apiRequest('study/resources', {
          method: 'POST',
          body: JSON.stringify({ ...studyScope, chapter_id: studyScope.chapter_id || null, kind: 'chat' }),
        });
        navigate(chat.url);
      } catch (err) {
        setError(err.message || 'Could not open the study tutor.');
      } finally {
        setActionBusy('');
      }
      return;
    }
    if (target === 'chat') {
      recordAction(ids, target);
      navigate('/ai-chat', { state: { contextDocIds: ids, initialMessage: `Use these context sources: ${names}. Help me study what matters most.` } });
      return;
    }
    if (target === 'flashcards') {
      recordAction(ids, target);
      navigate('/flashcards', { state: { contextDocIds: ids, initialTopic: names, generationMode: 'topic', openPanel: 'generator', autoGenerateFromContext: true } });
      return;
    }
    if (target === 'quiz') {
      recordAction(ids, target);
      navigate('/question-bank', { state: { contextDocIds: ids, topic: names || 'Selected context files', openView: 'custom', autoGenerateFromContext: true } });
      return;
    }
    if (target === 'roadmap') {
      recordAction(ids, target);
      navigate('/knowledge-map', { state: { contextDocIds: ids, sourceSummary: names, autoCreateFromContext: true } });
      return;
    }

    const token = localStorage.getItem('token');
    const userId = localStorage.getItem('username') || localStorage.getItem('user_id') || localStorage.getItem('email');
    if (!token || !userId) {
      setError('Your session expired. Sign in again before creating notes.');
      return;
    }
    setActionBusy('notes');
    try {
      const response = await queuedAIJsonFetch('/create_note_from_context_docs', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: userId,
          context_doc_ids: ids,
          title: names ? `Notes: ${names}` : 'Study Notes',
          depth: 'deep',
          tone: 'professional',
        }),
      });
      if (!response.ok) throw new Error(`Notes could not be created (${response.status}).`);
      const data = await response.json();
      if (!data?.id) throw new Error('Notes were created, but the editor could not be opened.');
      recordAction(ids, target);
      navigate(`/notes/editor/${data.id}`);
    } catch (err) {
      setError(err?.message || 'Notes could not be created. Try again.');
    } finally {
      setActionBusy('');
    }
  }, [actionBusy, allDocs, deckDocs, navigate, studyScope]);

  const handleUpload = async (file) => {
    if (!file || uploading) return;
    const extension = String(file.name || '').split('.').pop().toLowerCase();
    if (!SUPPORTED_FILE_EXTENSIONS.includes(extension)) {
      setUploadMessage('');
      setUploadError('Unsupported file type. Choose a PDF, Word, PowerPoint, TXT, Markdown or image file.');
      setDragging(false);
      return;
    }
    if (file.size === 0) {
      setUploadMessage('');
      setUploadError('This file is empty. Choose a file that contains study material.');
      setDragging(false);
      return;
    }
    if (file.size > MAX_FILE_SIZE) {
      setUploadMessage('');
      setUploadError('This file is larger than 50 MB. Choose a smaller file.');
      setDragging(false);
      return;
    }
    setUploading(true);
    setUploadError('');
    setUploadMessage('');
    try {
      const rawFolderId = uploadFolder === '' ? null : Number(uploadFolder);
      const remoteFolderId = rawFolderId && rawFolderId > 0 ? rawFolderId : null;
      const result = await contextService.uploadDocument(file, uploadSubject || studySources?.subject || '', '', 'private', { folderId: remoteFolderId });
      if (result?.doc_id && rawFolderId && rawFolderId !== remoteFolderId) {
        await contextService.moveDocumentToFolder(result.doc_id, rawFolderId);
      }
      await loadWorkspace();
      if (studyScope && result?.doc_id) {
        try {
          await attachStudySource(result.doc_id);
        } catch (err) {
          setUploadError('The file was uploaded. Open My Library to retry linking it.');
          return;
        }
      }
      setUploadMessage(studyScope
        ? `${file.name} was uploaded and linked to your study workspace.`
        : `${file.name} was uploaded and is ready to use.`);
      setUploadSubject('');
    } catch (err) {
      setUploadError(err?.message || 'Upload failed. Check the file and try again.');
    } finally {
      setUploading(false);
      setDragging(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const createFolder = async () => {
    const name = newFolder.trim();
    if (!name || folderBusy) return;
    setFolderBusy(true);
    try {
      await contextService.createFolder({ name, parentId: null });
      setNewFolder('');
      setCreatingFolder(false);
      await loadWorkspace();
    } catch (err) {
      setError(err?.message || 'Folder could not be created.');
    } finally {
      setFolderBusy(false);
    }
  };

  const renameFolder = async (folder) => {
    const name = window.prompt('Rename folder', folder.name);
    if (!name?.trim() || name.trim() === folder.name) return;
    try {
      await contextService.updateFolder(folder.id, { name: name.trim() });
      await loadWorkspace();
    } catch (err) {
      setError(err?.message || 'Folder could not be renamed.');
    }
  };

  const deleteFolder = async (folder) => {
    if (!window.confirm(`Delete “${folder.name}”? Its documents will become uncategorized.`)) return;
    try {
      await contextService.deleteFolder(folder.id);
      if (String(activeFolder) === String(folder.id)) setActiveFolder('all');
      if (String(uploadFolder) === String(folder.id)) setUploadFolder('');
      await loadWorkspace();
    } catch (err) {
      setError(err?.message || 'Folder could not be deleted.');
    }
  };

  const moveDocument = async (id, folderId) => {
    setRowBusy(String(id));
    try {
      const nextFolder = folderId === '' ? null : Number(folderId);
      await contextService.moveDocumentToFolder(id, Number.isFinite(nextFolder) ? nextFolder : null);
      await loadWorkspace();
    } catch (err) {
      setError(err?.message || 'Document could not be moved.');
    } finally {
      setRowBusy('');
    }
  };

  const deleteDocument = async (doc) => {
    const id = docId(doc);
    if (!window.confirm(`Delete “${docName(doc)}”?`)) return;
    setRowBusy(id);
    try {
      await contextService.deleteDocument(id);
      updateDeck(deckIds.filter((item) => item !== id));
      await loadWorkspace();
    } catch (err) {
      setError(err?.message || 'Document could not be deleted.');
    } finally {
      setRowBusy('');
    }
  };

  const switchView = (next) => {
    setView(next);
    if (typeof window !== 'undefined' && window.innerWidth <= 768) setSidebarCollapsed(true);
    setQuery('');
    setActiveFolder('all');
    setCreatingFolder(false);
    setNewFolder('');
    setPickerOpen(false);
  };

  const renderSourceRow = (doc, curriculum = false) => {
    const id = docId(doc);
    const selected = deckSet.has(id);
    const deckFull = !selected && deckIds.length >= DECK_LIMIT;
    const sourceReady = !doc.status || doc.status === 'ready';
    return (
      <button
        type="button"
        className={`cxh-source-row ${selected ? 'is-selected' : ''}`}
        key={id}
        onClick={() => toggleDeck(id)}
        disabled={deckFull || !sourceReady}
        aria-pressed={selected}
      >
        <span className="cxh-source-toggle">{selected ? <Check size={14} /> : <Plus size={14} />}</span>
        <span className="cxh-source-file"><FileText size={17} /></span>
        <span className="cxh-source-copy">
          <strong>{docName(doc)}</strong>
          <small>
            {curriculum ? 'Curriculum' : (doc.folder_name || 'Your library')}
            {doc.subject ? ` · ${pretty(doc.subject)}` : ''}
            {doc.chunk_count ? ` · ${doc.chunk_count} passages` : ''}
          </small>
        </span>
        <span className="cxh-source-action">{selected ? 'Remove' : !sourceReady ? (doc.status === 'failed' ? 'Index failed' : 'Indexing') : deckFull ? 'Deck full' : 'Add to deck'}</span>
      </button>
    );
  };

  const renderDesk = () => (
    <div className="cxh-desk">
      <section className="cxh-ledger" aria-labelledby="source-ledger-title">
        <header className="cxh-pane-head">
          <div>
            <p>Browse sources</p>
            <h2 id="source-ledger-title">Find Sources</h2>
          </div>
          <span>{deskSources.length} available</span>
        </header>
        <div className="cxh-ledger-tools">
          <label className="cxh-search">
            <Search size={15} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search titles, subjects, or topics" />
            {query && <button type="button" onClick={() => setQuery('')} aria-label="Clear search"><X size={13} /></button>}
          </label>
          <div className="cxh-segments" aria-label="Source type">
            {[
              ['all', 'All', userDocs.length + curriculumDocs.length],
              ['mine', 'Mine', userDocs.length],
              ['curriculum', 'Curriculum', curriculumDocs.length],
            ].map(([id, label, count]) => (
              <button key={id} type="button" className={scope === id ? 'active' : ''} onClick={() => setScope(id)} aria-pressed={scope === id}>
                {label}<span>{count}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="cxh-ledger-list">
          {loading ? (
            <div className="cxh-state"><div className="cxh-pulse-loader" role="status" aria-label="Loading"><div className="cxh-pulse-square cxh-pulse-1" /><div className="cxh-pulse-square cxh-pulse-2" /><div className="cxh-pulse-square cxh-pulse-3" /></div></div>
          ) : deskSources.length ? (
            deskSources.map((doc) => renderSourceRow(doc, curriculumDocs.some((item) => docId(item) === docId(doc))))
          ) : (
            <div className="cxh-state">
              <Search />
              <strong>No matching sources</strong>
              <span>Clear the search or add a source to your library.</span>
              <button type="button" onClick={() => query ? setQuery('') : switchView('upload')}>{query ? 'Clear search' : 'Add source'}</button>
            </div>
          )}
        </div>
      </section>

      <aside className="cxh-stack" aria-labelledby="working-stack-title">
        <header className="cxh-pane-head">
          <div>
            <p>Working context</p>
            <h2 id="working-stack-title">Your Deck</h2>
          </div>
          <span className="cxh-stack-count">{deckIds.length}/{DECK_LIMIT}</span>
        </header>
        <div className="cxh-slots" aria-label={`${deckIds.length} of ${DECK_LIMIT} sources selected`}>
          {Array.from({ length: DECK_LIMIT }, (_, index) => {
            const doc = deckDocs[index];
            return doc ? (
              <div className="cxh-slot cxh-slot--filled" key={docId(doc)}>
                <FileText size={15} />
                <span title={docName(doc)}>{docName(doc)}</span>
                <button type="button" onClick={() => toggleDeck(docId(doc))} aria-label={`Remove ${docName(doc)}`}><X size={12} /></button>
              </div>
            ) : (
              <button
                type="button"
                className="cxh-slot cxh-slot--empty"
                key={`slot-${index}`}
                onClick={() => { setPickerOpen(true); setPickerQuery(''); }}
                aria-label="Add a source"
              >
                <Plus size={18} />
              </button>
            );
          })}
        </div>

        {pickerOpen && (
          <div className="cxh-slot-picker" role="dialog" aria-label="Add a source to your deck">
            <div className="cxh-slot-picker-head">
              <label className="cxh-search">
                <Search size={15} />
                <input
                  autoFocus
                  value={pickerQuery}
                  onChange={(event) => setPickerQuery(event.target.value)}
                  onKeyDown={(event) => event.key === 'Escape' && setPickerOpen(false)}
                  placeholder="Search your sources"
                />
                {pickerQuery && <button type="button" onClick={() => setPickerQuery('')} aria-label="Clear search"><X size={13} /></button>}
              </label>
              <button type="button" className="cxh-slot-picker-close" onClick={() => setPickerOpen(false)} aria-label="Close">
                <X size={16} />
              </button>
            </div>
            <div className="cxh-slot-picker-list">
              {pickerCandidates.length ? pickerCandidates.map((doc) => (
                <button
                  type="button"
                  key={docId(doc)}
                  onClick={() => { toggleDeck(docId(doc)); setPickerOpen(false); }}
                >
                  <FileText size={14} />
                  <span>
                    <strong>{docName(doc)}</strong>
                    <small>{doc.subject ? pretty(doc.subject) : 'General'}{doc.chunk_count ? ` · ${doc.chunk_count} passages` : ''}</small>
                  </span>
                </button>
              )) : (
                <div className="cxh-state"><Search /><strong>No matching sources</strong><span>Try a different search, or add a new one.</span></div>
              )}
            </div>
          </div>
        )}
        <div className="cxh-stack-summary">
          <span className={deckDocs.length ? 'ready' : ''} />
          <div><strong>{deckDocs.length ? 'Context ready' : 'No active context'}</strong><small>{deckChunks} searchable passages</small></div>
          {deckDocs.length > 0 && <button type="button" onClick={() => updateDeck([])}>Clear</button>}
        </div>
        <div className="cxh-output-rack">
          <p>Make from this context</p>
          <div>
            {OUTPUTS.map((output) => {
              const Icon = output.icon;
              return (
                <button
                  type="button"
                  key={output.id}
                  disabled={!deckDocs.length || Boolean(actionBusy)}
                  onClick={() => runOutput(output.id)}
                  style={{ '--cxh-output': output.color }}
                  title={output.description}
                >
                  {actionBusy === output.id ? <Loader2 className="cxh-spin" size={16} /> : <Icon size={16} />}
                  <span>{output.label}</span>
                </button>
              );
            })}
          </div>
        </div>
      </aside>
    </div>
  );

  const renderLibrary = () => {
    const folderChips = [
      { id: 'all', label: 'All', count: userDocs.length },
      { id: 'uncategorized', label: 'Uncategorized', count: folderCounts.uncategorized || 0 },
      ...folders.map((folder) => ({ id: String(folder.id), label: folder.name, count: folderCounts[String(folder.id)] || 0, folder })),
    ];
    return (
      <section className="cxh-lib" aria-label="Document library">
        <div className="cxh-lib-bar">
          <label className="cxh-lib-search">
            <Search size={15} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search your documents" />
            {query && <button type="button" onClick={() => setQuery('')} aria-label="Clear search"><X size={13} /></button>}
          </label>
        </div>

        <div className="cxh-lib-folders" aria-label="Folders">
          {folderChips.map((chip) => {
            const active = String(activeFolder) === chip.id;
            return (
              <div className={`cxh-lib-chip ${active ? 'is-active' : ''}`} key={chip.id}>
                <button type="button" onClick={() => setActiveFolder(chip.id)} aria-pressed={active}>
                  {chip.folder && <Folder size={13} />}
                  <span>{chip.label}</span>
                  <small>{chip.count}</small>
                </button>
                {chip.folder && active && (
                  <span className="cxh-lib-chip-tools">
                    <button type="button" onClick={() => renameFolder(chip.folder)} aria-label={`Rename ${chip.label}`}><Pencil size={11} /></button>
                    <button type="button" onClick={() => deleteFolder(chip.folder)} aria-label={`Delete ${chip.label}`}><Trash2 size={11} /></button>
                  </span>
                )}
              </div>
            );
          })}
          {creatingFolder ? (
            <div className="cxh-lib-newfolder">
              <input
                autoFocus
                value={newFolder}
                maxLength={255}
                onChange={(event) => setNewFolder(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') createFolder();
                  if (event.key === 'Escape') { setCreatingFolder(false); setNewFolder(''); }
                }}
                placeholder="Folder name"
                aria-label="New folder name"
              />
              <button type="button" onClick={createFolder} disabled={!newFolder.trim() || folderBusy} aria-label="Create folder">
                {folderBusy ? <Loader2 className="cxh-spin" size={13} /> : <Check size={13} />}
              </button>
              <button type="button" onClick={() => { setCreatingFolder(false); setNewFolder(''); }} aria-label="Cancel"><X size={13} /></button>
            </div>
          ) : (
            <button type="button" className="cxh-lib-addfolder" onClick={() => setCreatingFolder(true)}>
              <Plus size={13} /><span>New folder</span>
            </button>
          )}
        </div>

        <div className="cxh-lib-list">
          {loading ? (
            <div className="cxh-state"><div className="cxh-pulse-loader" role="status" aria-label="Loading"><div className="cxh-pulse-square cxh-pulse-1" /><div className="cxh-pulse-square cxh-pulse-2" /><div className="cxh-pulse-square cxh-pulse-3" /></div></div>
          ) : filteredUserDocs.length ? filteredUserDocs.map((doc) => {
            const id = docId(doc);
            const inDeck = deckSet.has(id);
            const ready = !doc.status || doc.status === 'ready';
            const deckFull = !inDeck && deckIds.length >= DECK_LIMIT;
            const links = studySources?.documents.filter((item) => item.doc_id === id) || [];
            const directLink = links.find((item) => item.chapter_id === studyScope?.chapter_id);
            const inherited = studyScope?.chapter_id && links.some((item) => !item.chapter_id);
            const meta = [
              doc.subject ? pretty(doc.subject) : null,
              doc.chunk_count ? `${doc.chunk_count} passages` : null,
              doc.file_size ? formatBytes(doc.file_size) : null,
              !ready ? (doc.status === 'failed' ? 'Indexing failed' : 'Indexing…') : null,
            ].filter(Boolean).join(' · ');
            return (
              <article className="cxh-lib-row" key={id}>
                <button type="button" className="cxh-lib-open" onClick={() => navigate(`/contexthub/file/${encodeURIComponent(id)}`)}>
                  <span className="cxh-lib-icon"><FileText size={16} /></span>
                  <span className="cxh-lib-copy">
                    <strong title={docName(doc)}>{docName(doc)}</strong>
                    {meta && <small>{meta}</small>}
                  </span>
                </button>
                <label className="cxh-lib-move">
                  <Folder size={12} />
                  <select aria-label={`Folder for ${docName(doc)}`} value={doc.folder_id == null ? '' : String(doc.folder_id)} onChange={(event) => moveDocument(id, event.target.value)} disabled={rowBusy === id}>
                    <option value="">Uncategorized</option>
                    {folders.map((folder) => <option key={folder.id} value={folder.id}>{folder.name}</option>)}
                  </select>
                </label>
                {studyScope ? (
                  <button
                    type="button" className={`cxh-lib-deck ${directLink || inherited ? 'is-on' : ''}`}
                    disabled={!ready || rowBusy === id || !studySources || (Boolean(inherited) && !directLink)}
                    onClick={() => toggleStudySource(id, directLink)}
                  >
                    {directLink || inherited ? <Check size={13} /> : <Plus size={13} />}
                    <span>{directLink ? 'Unlink source' : inherited ? 'Linked to subject' : 'Link to study'}</span>
                  </button>
                ) : (
                <button
                  type="button"
                  className={`cxh-lib-deck ${inDeck ? 'is-on' : ''}`}
                  onClick={() => toggleDeck(id)}
                  disabled={!ready || deckFull}
                  aria-pressed={inDeck}
                  title={deckFull ? 'Your deck is full' : undefined}
                >
                  {inDeck ? <Check size={13} /> : <Plus size={13} />}
                  <span>{inDeck ? 'In deck' : 'Add to deck'}</span>
                </button>
                )}
                <button type="button" className="cxh-lib-delete" onClick={() => deleteDocument(doc)} aria-label={`Delete ${docName(doc)}`}>
                  {rowBusy === id ? <Loader2 className="cxh-spin" size={14} /> : <Trash2 size={14} />}
                </button>
              </article>
            );
          }) : (
            <div className="cxh-state">
              <FileText />
              <strong>{query ? 'No matching documents' : userDocs.length ? 'This folder is empty' : 'Your library is empty'}</strong>
            </div>
          )}
        </div>
      </section>
    );
  };

  const renderUpload = () => (
    <section className="cxh-ingest" aria-labelledby="upload-title">
      <div className="cxh-ingest-copy">
        <p>Add a new source</p>
        <h2 id="upload-title">Upload Source</h2>
        <span>PDF, Word, PowerPoint, TXT, Markdown or a photo of your notes, up to 50 MB. Scans and photos are read automatically. Cerbyl indexes the source so every generated artifact can stay grounded.</span>
        <div className="cxh-file-spec">
          <span><strong>01</strong> Choose a file</span>
          <span><strong>02</strong> Add context</span>
          <span><strong>03</strong> Use it anywhere</span>
        </div>
      </div>
      <div className="cxh-ingest-form">
        <div
          className={`cxh-dropzone ${dragging ? 'is-dragging' : ''} ${uploading ? 'is-busy' : ''}`}
          aria-busy={uploading}
          onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={(event) => {
            event.preventDefault();
            if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false);
          }}
          onDrop={(event) => { event.preventDefault(); setDragging(false); handleUpload(event.dataTransfer.files?.[0]); }}
        >
          <input ref={fileInputRef} type="file" accept=".pdf,.docx,.pptx,.txt,.md,.png,.jpg,.jpeg,.webp" aria-label="Upload document" onChange={(event) => handleUpload(event.target.files?.[0])} />
          {uploading ? <Loader2 className="cxh-spin" /> : <Upload />}
          <strong>{uploading ? 'Indexing your source…' : dragging ? 'Release to add this source' : 'Drop a document here'}</strong>
          <span>or</span>
          <button type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}>Browse files</button>
        </div>
        <div className="cxh-ingest-fields">
          <label>Subject <input value={uploadSubject} maxLength={100} onChange={(event) => setUploadSubject(event.target.value)} placeholder="Optional, e.g. Biology" /></label>
          <label>Folder
            <select value={uploadFolder} onChange={(event) => setUploadFolder(event.target.value)}>
              <option value="">Uncategorized</option>
              {folders.map((folder) => <option key={folder.id} value={folder.id}>{folder.name}</option>)}
            </select>
          </label>
        </div>
        {uploadMessage && <div className="cxh-notice success" role="status" aria-live="polite"><Check size={15} />{uploadMessage}<button type="button" onClick={() => switchView('library')}>Open library</button></div>}
        {uploadError && <div className="cxh-notice error" role="alert"><X size={15} />{uploadError}</div>}
      </div>
    </section>
  );

  const activeNav = NAV_ITEMS.find((item) => item.id === view);

  return (
    <div className="cxh-root with-social-chrome" data-view={view}>
      <SocialHubChrome
          brandKicker="Context Hub"
          collapsed={sidebarCollapsed}
          onCollapsedChange={setSidebarCollapsed}
          sidebarLead={(
            <button className="cxh-side-add" type="button" onClick={() => switchView('upload')}>
              <Plus size={15} />
              <span>Add source</span>
            </button>
          )}
          collapsedLeadItems={[
            { icon: Plus, label: 'Add source', onClick: () => switchView('upload') },
          ]}
          sideSections={[
            {
              label: 'Workspace',
              items: NAV_ITEMS.map((item) => ({
                icon: item.icon,
                label: item.label,
                active: view === item.id,
                count: item.id === 'desk' ? deckIds.length : item.id === 'library' ? userDocs.length : null,
                onClick: () => switchView(item.id),
              })),
            },
          ]}
          sidebarTail={(
            <section className="cxh-side-block cxh-sidebar-stack">
              <div className="cxh-context-head"><p className="cxh-side-label">Active context</p><strong>{deckIds.length}/{DECK_LIMIT}</strong></div>
              <div className="cxh-sidebar-meter">{Array.from({ length: DECK_LIMIT }, (_, index) => <i key={index} className={index < deckIds.length ? 'filled' : ''} />)}</div>
              <div className="cxh-context-list">
                {deckDocs.length ? deckDocs.slice(0, 3).map((doc) => <span key={docId(doc)} title={docName(doc)}><FileText size={12} />{docName(doc)}</span>) : <p>No sources selected</p>}
                {deckDocs.length > 3 && <small>+{deckDocs.length - 3} more</small>}
              </div>
            </section>
          )}
        >
        <div className="cxh-main">
          <header className="cxh-main-head">
            <div>

              <h1 className="plain-page-title">{view === 'desk' ? 'Context Workspace' : view === 'library' ? 'Document Library' : 'Add Source'}</h1>
            </div>
            <div className="cxh-main-meta">
              <span><strong>{userDocs.length}</strong> documents</span>
              <span><strong>{deckChunks}</strong> searchable passages</span>
              <button type="button" onClick={loadWorkspace} aria-label="Refresh Context Hub"><RefreshCw size={15} /></button>
            </div>
          </header>

          {!studyScope && activeStudy && (
            <div className="cxh-study-picker">
              <label>
                Link material to a study subject
                <select value="" onChange={(event) => {
                  if (!event.target.value) return;
                  navigate(`/contexthub?${new URLSearchParams({
                    syllabus: activeStudy.id, subject: event.target.value,
                  })}`);
                }}>
                  <option value="">Choose a subject · {activeStudy.title}</option>
                  {activeStudy.subjects.map((item) => (
                    <option key={item.id} value={item.id}>{item.title}</option>
                  ))}
                </select>
              </label>
            </div>
          )}
          {studySources && (
            <div className="cxh-notice cxh-study-scope">
              <span>Study sources · {studySources.title}</span>
              <Link to={studySources.url}>Return to study</Link>
              {studySources.documents.some((doc) => doc.status === 'ready') && (
                <button type="button" onClick={() => {
                  const ids = [...new Set(studySources.documents.filter((doc) => doc.status === 'ready').map((doc) => doc.doc_id))];
                  updateDeck(ids);
                  switchView('desk');
                }}>Open up to {DECK_LIMIT} sources in My Deck</button>
              )}
            </div>
          )}
          {studySources?.uploads?.length > 0 && view === 'library' && (
            <details className="cxh-study-uploads">
              <summary>Uploads from Study ({studySources.uploads.length})</summary>
              <div className="cxh-study-upload-list">
              {studySources.uploads.map((item) => (
                <Link key={item.id} to={item.url}>
                  <FileText size={15} aria-hidden="true" />{item.title}
                </Link>
              ))}
              </div>
            </details>
          )}
          {error && <div className="cxh-error-banner" role="alert"><span>{error}</span><button type="button" onClick={() => setError('')} aria-label="Dismiss error"><X size={14} /></button></div>}
          <div className="cxh-view-stage" key={view}>
            {view === 'desk' && renderDesk()}
            {view === 'library' && renderLibrary()}
            {view === 'upload' && renderUpload()}
          </div>
        </div>
      </SocialHubChrome>
    </div>
  );
}

export default ContextHubWorkspace;
