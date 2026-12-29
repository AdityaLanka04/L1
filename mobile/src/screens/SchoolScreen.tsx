import * as WebBrowser from 'expo-web-browser';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Alert, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View, ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFonts, Inter_400Regular, Inter_600SemiBold, Inter_700Bold, Inter_900Black } from '@expo-google-fonts/inter';
import Ionicons from '@expo/vector-icons/Ionicons';
import { AuthUser } from '../services/auth';
import {
  WEB_URL, ApiError, ClassHealth, ClassLMS, ReviewItem, SchoolAssignment, SchoolCourse, SchoolDetail, SchoolMessage, SchoolSection, SchoolSession, SchoolTask,
  getClassLMS, getEducatorSchoolDashboard, getOwnedSchools, getSchoolDetail, getSchoolMessages, getSchoolSection, getSchoolSession,
  getStudentPlan, getStudentSchoolDashboard, inviteToSchool, saveMaterialToContextHub, sendSchoolMessage, syncClassGrades,
} from '../services/api';
import GeoBackground from '../components/GeoBackground';
import HapticTouchable from '../components/HapticTouchable';
import { cbTileShadow } from '../components/NeumorphicTexture';
import { useAppTheme } from '../contexts/ThemeContext';
import { rgbaFromHex } from '../utils/theme';
import { useResponsiveLayout } from '../hooks/useResponsiveLayout';

type Props = { user: AuthUser; onBack: () => void; onOpenContextHub?: () => void };
type Theme = ReturnType<typeof useAppTheme>['selectedTheme'];
type Styles = ReturnType<typeof createStyles>;

export const AI_POLICY: Record<string, string> = { restricted: 'No AI help', guided: 'AI hints only', open: 'AI allowed' };

function dueText(iso?: string | null) {
  if (!iso) return 'No deadline';
  const d = new Date(/Z$|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  const days = Math.round((d.getTime() - Date.now()) / 86400000);
  const date = d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
  if (days < 0) return `Was due ${date}`;
  if (days === 0) return 'Due today';
  if (days === 1) return 'Due tomorrow';
  return `Due ${date}`;
}

async function openWeb(path: string) {
  try { await WebBrowser.openBrowserAsync(`${WEB_URL}${path}`); }
  catch { Alert.alert('Could not open', 'Please try again.'); }
}

function Card({ s, title, kicker, children }: { s: Styles; title: string; kicker?: string; children: React.ReactNode }) {
  return <View style={s.card}>{kicker ? <Text style={s.kicker}>{kicker}</Text> : null}<Text style={s.cardTitle}>{title}</Text>{children}</View>;
}

function Stat({ s, label, value }: { s: Styles; label: string; value: string | number }) {
  return <View style={s.stat}><Text style={s.statValue}>{value}</Text><Text style={s.statLabel}>{label}</Text></View>;
}

function Chips({ s, items, value, onChange }: { s: Styles; items: { id: number; label: string }[]; value: number | null; onChange: (id: number) => void }) {
  if (items.length < 2) return null;
  return <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingVertical: 4 }}>
    {items.map(item => <HapticTouchable key={item.id} haptic="selection" onPress={() => onChange(item.id)} accessibilityRole="tab" accessibilityState={{ selected: value === item.id }} style={[s.chip, value === item.id && s.chipOn]}>
      <Text style={[s.chipText, value === item.id && s.chipTextOn]}>{item.label}</Text>
    </HapticTouchable>)}
  </ScrollView>;
}

/* ── Student ───────────────────────────────────────────────────────── */
function StudentView({ s, theme, onOpenContextHub, reloadKey }: { s: Styles; theme: Theme; onOpenContextHub?: () => void; reloadKey: number }) {
  const [courses, setCourses] = useState<SchoolCourse[]>([]), [assignments, setAssignments] = useState<SchoolAssignment[]>([]), [tasks, setTasks] = useState<SchoolTask[]>([]);
  const [sectionId, setSectionId] = useState<number | null>(null), [section, setSection] = useState<SchoolSection | null>(null), [messages, setMessages] = useState<SchoolMessage[]>([]);
  const [saving, setSaving] = useState<Record<number, 'saving' | 'saved'>>({}), [draft, setDraft] = useState({ recipient: 0, subject: '', body: '' }), [sending, setSending] = useState(false);
  useEffect(() => {
    Promise.all([getStudentSchoolDashboard(), getStudentPlan().catch(() => ({ tasks: [] }))]).then(([d, p]) => {
      setCourses(d.courses); setAssignments(d.assignments); setTasks(p.tasks || []);
      setSectionId(current => current ?? d.courses[0]?.section_id ?? null);
    }).catch(() => Alert.alert('School unavailable', 'Pull down to try again.'));
  }, [reloadKey]);
  useEffect(() => {
    if (!sectionId) return;
    let live = true; setSection(null);
    Promise.all([getSchoolSection(sectionId), getSchoolMessages(sectionId).catch(() => ({ messages: [] }))]).then(([sec, m]) => {
      if (!live) return; setSection(sec); setMessages(m.messages);
      const teachers = sec.teachers?.length ? sec.teachers : sec.instructor ? [sec.instructor] : [];
      setDraft(d => ({ ...d, recipient: teachers[0]?.id || 0 }));
    }).catch(() => live && Alert.alert('Class unavailable', 'Pull down to try again.'));
    return () => { live = false; };
  }, [sectionId, reloadKey]);
  const save = async (materialId: number) => {
    if (!sectionId || saving[materialId]) return;
    setSaving(v => ({ ...v, [materialId]: 'saving' }));
    try { await saveMaterialToContextHub(sectionId, materialId); setSaving(v => ({ ...v, [materialId]: 'saved' })); }
    catch (e) {
      if (e instanceof ApiError && e.status === 409) { setSaving(v => ({ ...v, [materialId]: 'saved' })); return; }
      setSaving(v => { const { [materialId]: _, ...rest } = v; return rest; });
      Alert.alert('Not saved', e instanceof Error ? e.message : 'Please try again.');
    }
  };
  const send = async () => {
    if (!sectionId || sending || !draft.recipient || draft.subject.trim().length < 3 || draft.body.trim().length < 3) return;
    setSending(true);
    try {
      await sendSchoolMessage({ section_id: sectionId, recipient_id: draft.recipient, subject: draft.subject.trim(), body: draft.body.trim() });
      setDraft(d => ({ ...d, subject: '', body: '' }));
      setMessages((await getSchoolMessages(sectionId)).messages);
    } catch (e) { Alert.alert('Message not sent', e instanceof Error ? e.message : 'Please try again.'); }
    finally { setSending(false); }
  };
  const open = assignments.filter(a => a.status !== 'submitted' && a.status !== 'graded');
  const teachers = section?.teachers?.length ? section.teachers : section?.instructor ? [section.instructor] : [];
  if (!courses.length) return <Card s={s} title="No classes yet">
    <Text style={s.body}>Accept your school invitation, then ask your teacher to add you to a class.</Text>
  </Card>;
  return <>
    <Card s={s} kicker="TODAY" title={tasks.length ? `${tasks.length} ${tasks.length === 1 ? 'thing' : 'things'} to do` : 'All caught up'}>
      {tasks.slice(0, 5).map(t => <View key={`${t.type}${t.id}`} style={s.row}>
        <Ionicons name={t.type === 'assignment' ? 'document-text-outline' : t.type === 'checkpoint' ? 'checkmark-done-outline' : t.type === 'lesson' ? 'book-outline' : 'chatbubble-ellipses-outline'} size={16} color={theme.accent} />
        <View style={{ flex: 1 }}><Text style={s.rowTitle}>{t.title}</Text><Text style={s.rowMeta}>{t.reason} · {t.minutes} min</Text></View>
      </View>)}
      {tasks.length > 0 && <HapticTouchable haptic="light" onPress={() => openWeb('/student/learning')}><Text style={s.link}>Open in my learning</Text></HapticTouchable>}
    </Card>
    <Chips s={s} items={courses.map(c => ({ id: c.section_id, label: c.code }))} value={sectionId} onChange={setSectionId} />
    <Card s={s} kicker="ASSIGNMENTS" title={open.length ? `${open.length} open` : 'Nothing open'}>
      {open.slice(0, 8).map(a => <HapticTouchable key={a.id} haptic="light" style={s.row} onPress={() => openWeb('/student/assignments')}>
        <View style={{ flex: 1 }}><Text style={s.rowTitle}>{a.title}</Text><Text style={s.rowMeta}>{a.course_code} · {dueText(a.due_at)} · {a.points_possible} pts</Text></View>
        <View style={[s.pill, a.ai_policy === 'restricted' && s.pillWarn]}><Text style={[s.pillText, a.ai_policy === 'restricted' && s.pillWarnText]}>{AI_POLICY[a.ai_policy] || a.ai_policy}</Text></View>
      </HapticTouchable>)}
    </Card>
    <Card s={s} kicker={section ? `${section.course_code} · ${section.name}` : 'CLASS'} title="Class materials">
      {!section ? <ActivityIndicator color={theme.accent} /> : section.materials.length === 0 ? <Text style={s.body}>Your teacher has not shared materials yet.</Text> :
        section.materials.map(m => <View key={m.id} style={s.row}>
          <View style={{ flex: 1 }}><Text style={s.rowTitle}>{m.title}</Text><Text style={s.rowMeta}>{m.material_type}</Text></View>
          {m.contexthub && (saving[m.id] === 'saved'
            ? <HapticTouchable haptic="light" style={[s.smallBtn, s.smallBtnOn]} onPress={onOpenContextHub} accessibilityLabel={`${m.title} is in ContextHub`}><Text style={[s.smallBtnText, s.smallBtnTextOn]}>In ContextHub</Text></HapticTouchable>
            : <HapticTouchable haptic="medium" style={s.smallBtn} disabled={saving[m.id] === 'saving'} onPress={() => save(m.id)} accessibilityLabel={`Save ${m.title} to ContextHub`}><Text style={s.smallBtnText}>{saving[m.id] === 'saving' ? 'Saving…' : 'Save'}</Text></HapticTouchable>)}
          <HapticTouchable haptic="light" style={s.iconBtnSm} accessibilityLabel={`Open ${m.title}`} onPress={() => m.source_url?.startsWith('http') ? WebBrowser.openBrowserAsync(m.source_url) : openWeb(`/student/library?section=${sectionId}`)}>
            <Ionicons name="open-outline" size={16} color={theme.accentHover} />
          </HapticTouchable>
        </View>)}
    </Card>
    <Card s={s} kicker="ASK MY TEACHER" title="Messages">
      {messages.slice(0, 5).map(m => <View key={m.id} style={s.message}><Text style={s.rowTitle}>{m.is_mine ? `To ${m.recipient.display_name}` : `From ${m.sender.display_name}`} · {m.subject}</Text><Text style={s.rowMeta} numberOfLines={3}>{m.body}</Text></View>)}
      {teachers.length > 1 && <Chips s={s} items={teachers.map(t => ({ id: t.id, label: t.display_name }))} value={draft.recipient} onChange={id => setDraft(d => ({ ...d, recipient: id }))} />}
      <TextInput style={s.input} placeholder="Subject" placeholderTextColor={theme.textSecondary} value={draft.subject} maxLength={180} onChangeText={v => setDraft(d => ({ ...d, subject: v }))} accessibilityLabel="Message subject" />
      <TextInput style={[s.input, { minHeight: 80, textAlignVertical: 'top' }]} multiline placeholder={teachers[0] ? `Message ${teachers.find(t => t.id === draft.recipient)?.display_name || teachers[0].display_name}` : 'Message'} placeholderTextColor={theme.textSecondary} value={draft.body} maxLength={5000} onChangeText={v => setDraft(d => ({ ...d, body: v }))} accessibilityLabel="Message" />
      <HapticTouchable haptic="medium" style={[s.primaryBtn, (sending || !draft.recipient) && { opacity: 0.5 }]} disabled={sending || !draft.recipient} onPress={send}><Text style={s.primaryBtnText}>{sending ? 'Sending…' : 'Send privately'}</Text></HapticTouchable>
    </Card>
  </>;
}

/* ── Teacher ───────────────────────────────────────────────────────── */
function TeacherView({ s, theme, reloadKey }: { s: Styles; theme: Theme; reloadKey: number }) {
  const [classes, setClasses] = useState<ClassHealth[]>([]), [review, setReview] = useState<ReviewItem[]>([]), [summary, setSummary] = useState<{ active_students: number; submissions_to_review: number; average_mastery: number } | null>(null);
  const [sectionId, setSectionId] = useState<number | null>(null), [lms, setLms] = useState<ClassLMS | null>(null), [syncing, setSyncing] = useState(false);
  useEffect(() => {
    getEducatorSchoolDashboard().then(d => { setClasses(d.class_health); setReview(d.review_workload || []); setSummary(d.summary); setSectionId(c => c ?? d.class_health[0]?.section_id ?? null); })
      .catch(() => Alert.alert('School unavailable', 'Pull down to try again.'));
  }, [reloadKey]);
  useEffect(() => { if (!sectionId) return; let live = true; setLms(null); getClassLMS(sectionId).then(r => live && setLms(r)).catch(() => undefined); return () => { live = false; }; }, [sectionId, reloadKey]);
  const current = classes.find(c => c.section_id === sectionId);
  const sync = async () => {
    if (!sectionId || syncing) return; setSyncing(true);
    try { const r = await syncClassGrades(sectionId); setLms(r); const x = r.link?.last_result; Alert.alert('Grades sent to Canvas', `${x?.grades ?? 0} grades across ${x?.assignments ?? 0} assignments.${x?.unmatched.length ? `\nNot in the Canvas course: ${x.unmatched.join(', ')}` : ''}`); }
    catch (e) { Alert.alert('Grades not sent', e instanceof Error ? e.message : 'Please try again.'); }
    finally { setSyncing(false); }
  };
  if (!classes.length) return <Card s={s} title="No classes yet"><Text style={s.body}>Ask your school owner to assign you a class.</Text></Card>;
  return <>
    {summary && <View style={s.stats}><Stat s={s} label="students" value={summary.active_students} /><Stat s={s} label="to review" value={summary.submissions_to_review} /><Stat s={s} label="mastery" value={`${summary.average_mastery}%`} /></View>}
    <Chips s={s} items={classes.map(c => ({ id: c.section_id, label: `${c.course_code} · ${c.section_name}` }))} value={sectionId} onChange={setSectionId} />
    {current && <Card s={s} kicker={current.organization_name.toUpperCase()} title={`${current.course_code} · ${current.course_title}`}>
      <Text style={s.body}>{current.students} students · {current.on_track_percent}% on track · {current.average_mastery}% mastery</Text>
      <View style={s.btnRow}>
        <HapticTouchable haptic="light" style={s.smallBtn} onPress={() => openWeb(`/educator/gradebook?section=${current.section_id}`)}><Text style={s.smallBtnText}>Gradebook</Text></HapticTouchable>
        <HapticTouchable haptic="light" style={s.smallBtn} onPress={() => openWeb(`/educator/learning?section=${current.section_id}`)}><Text style={s.smallBtnText}>Learning studio</Text></HapticTouchable>
      </View>
    </Card>}
    <Card s={s} kicker="TO REVIEW" title={review.some(r => r.needs_review) ? `${review.reduce((n, r) => n + r.needs_review, 0)} submissions waiting` : 'Nothing waiting'}>
      {review.filter(r => r.needs_review > 0).slice(0, 6).map(r => <HapticTouchable key={r.assignment_id} haptic="light" style={s.row} onPress={() => openWeb('/educator/assignments')}>
        <View style={{ flex: 1 }}><Text style={s.rowTitle}>{r.title}</Text><Text style={s.rowMeta}>{r.course_code} · {r.submitted}/{r.total_students} submitted · {dueText(r.due_at)}</Text></View>
        <View style={s.pill}><Text style={s.pillText}>{r.needs_review}</Text></View>
      </HapticTouchable>)}
    </Card>
    {lms?.school_connected && <Card s={s} kicker="CANVAS" title={lms.link ? (lms.link.course_name || `Course ${lms.link.course_id}`) : 'Not linked'}>
      {lms.teacher_login && !lms.account_name ? <HapticTouchable haptic="light" onPress={() => openWeb(`/educator/gradebook?section=${sectionId}`)}><Text style={s.link}>Sign in to Canvas in the gradebook</Text></HapticTouchable> : lms.link ? <>
        <HapticTouchable haptic="light" onPress={() => openWeb(`/educator/gradebook?section=${sectionId}`)}><Text style={s.link}>Review student matches</Text></HapticTouchable>
        {lms.link.last_result && <Text style={s.body}>Last sent: {lms.link.last_result.grades} grades across {lms.link.last_result.assignments} assignments.</Text>}
        <HapticTouchable haptic="medium" style={[s.primaryBtn, syncing && { opacity: 0.5 }]} disabled={syncing} onPress={sync}><Text style={s.primaryBtnText}>{syncing ? 'Sending…' : 'Send grades to Canvas'}</Text></HapticTouchable>
      </> : <HapticTouchable haptic="light" onPress={() => openWeb(`/educator/gradebook?section=${sectionId}`)}><Text style={s.link}>Link a Canvas course in the gradebook</Text></HapticTouchable>}
    </Card>}
  </>;
}

/* ── Owner ─────────────────────────────────────────────────────────── */
function OwnerView({ s, theme, reloadKey }: { s: Styles; theme: Theme; reloadKey: number }) {
  const [schools, setSchools] = useState<{ id: number; name: string }[]>([]), [orgId, setOrgId] = useState<number | null>(null), [detail, setDetail] = useState<SchoolDetail | null>(null);
  const [email, setEmail] = useState(''), [role, setRole] = useState<'student' | 'educator'>('student'), [inviting, setInviting] = useState(false);
  useEffect(() => { getOwnedSchools().then(rows => { const owned = rows.filter(r => r.role === 'owner'); setSchools(owned); setOrgId(c => c ?? owned[0]?.id ?? null); }).catch(() => undefined); }, [reloadKey]);
  useEffect(() => { if (!orgId) return; let live = true; getSchoolDetail(orgId).then(d => live && setDetail(d)).catch(() => undefined); return () => { live = false; }; }, [orgId, reloadKey]);
  const invite = async () => {
    if (!orgId || inviting || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { Alert.alert('Check the email', 'Enter one valid email address.'); return; }
    setInviting(true);
    try {
      const r = await inviteToSchool(orgId, email.trim().toLowerCase(), role);
      const sent = r.invitations[0]?.delivery === 'sent';
      setEmail('');
      Alert.alert('Invitation created', sent ? 'We emailed the invitation link.' : 'Email is not set up, so share the link from the web workspace.');
      setDetail(await getSchoolDetail(orgId));
    } catch (e) { Alert.alert('Not invited', e instanceof Error ? e.message : 'Please try again.'); }
    finally { setInviting(false); }
  };
  if (!schools.length || !detail) return null;
  const l = detail.license;
  const free = Math.max(0, l.seat_limit - l.active - l.reserved);
  const ends = l.expires_at ? new Date(`${l.expires_at}Z`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—';
  return <>
    <Chips s={s} items={schools.map(x => ({ id: x.id, label: x.name }))} value={orgId} onChange={setOrgId} />
    <Card s={s} kicker="YOUR SCHOOL" title={detail.name}>
      <View style={s.stats}><Stat s={s} label="seats free" value={`${free}/${l.seat_limit}`} /><Stat s={s} label="people" value={detail.members.filter(m => m.status === 'active').length} /><Stat s={s} label="renews" value={ends} /></View>
      {free === 0 && <Text style={[s.body, { color: theme.danger }]}>No seats left. Buy seats from Billing in the web workspace.</Text>}
      <View style={s.btnRow}>
        <HapticTouchable haptic="light" style={s.smallBtn} onPress={() => openWeb('/company')}><Text style={s.smallBtnText}>Open workspace</Text></HapticTouchable>
        <HapticTouchable haptic="light" style={s.smallBtn} onPress={() => openWeb('/company?billing=open')}><Text style={s.smallBtnText}>Billing</Text></HapticTouchable>
      </View>
    </Card>
    <Card s={s} kicker="INVITE" title="Add someone">
      <View style={s.btnRow}>{(['student', 'educator'] as const).map(r => <HapticTouchable key={r} haptic="selection" style={[s.chip, role === r && s.chipOn]} onPress={() => setRole(r)}><Text style={[s.chipText, role === r && s.chipTextOn]}>{r === 'student' ? 'Student' : 'Teacher'}</Text></HapticTouchable>)}</View>
      <TextInput style={s.input} autoCapitalize="none" keyboardType="email-address" autoComplete="email" placeholder="name@school.edu" placeholderTextColor={theme.textSecondary} value={email} onChangeText={setEmail} accessibilityLabel="Email to invite" />
      <HapticTouchable haptic="medium" style={[s.primaryBtn, inviting && { opacity: 0.5 }]} disabled={inviting} onPress={invite}><Text style={s.primaryBtnText}>{inviting ? 'Inviting…' : 'Send invitation'}</Text></HapticTouchable>
      <Text style={s.rowMeta}>{detail.invitations.filter(i => i.status === 'pending').length} invitations waiting to be accepted.</Text>
    </Card>
  </>;
}

export default function SchoolScreen({ user, onBack, onOpenContextHub }: Props) {
  const { selectedTheme } = useAppTheme();
  const layout = useResponsiveLayout();
  const insets = useSafeAreaInsets();
  const s = useMemo(() => createStyles(selectedTheme, layout, insets.top), [selectedTheme, layout, insets.top]);
  const [fontsLoaded] = useFonts({ Inter_400Regular, Inter_600SemiBold, Inter_700Bold, Inter_900Black });
  const [session, setSession] = useState<SchoolSession | null>(null), [error, setError] = useState(false), [refreshing, setRefreshing] = useState(false), [reloadKey, setReloadKey] = useState(0);
  const loading = useRef(false);
  const load = useCallback(async () => {
    if (loading.current) return; loading.current = true;
    try { setSession(await getSchoolSession()); setError(false); setReloadKey(k => k + 1); }
    catch { setError(true); }
    finally { loading.current = false; setRefreshing(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  if (!fontsLoaded) return null;
  const owner = session?.memberships.some(m => m.role === 'owner');
  const school = session?.memberships[0]?.organization.name;
  return (
    <View style={s.root}>
      <LinearGradient colors={[selectedTheme.bgTop, selectedTheme.bgPrimary, selectedTheme.bgBottom]} style={StyleSheet.absoluteFillObject} />
      <GeoBackground />
      <ScrollView contentContainerStyle={s.scroll} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void load(); }} tintColor={selectedTheme.accent} />}>
        <View style={s.header}>
          <HapticTouchable style={s.iconBtn} onPress={onBack} haptic="light" accessibilityLabel="Back"><Ionicons name="chevron-back" size={20} color={selectedTheme.accentHover} /></HapticTouchable>
          <View style={{ flex: 1 }}>
            <Text style={s.kicker}>{school ? school.toUpperCase() : 'SCHOOL'}</Text>
            <Text style={s.title}>{session?.role === 'educator' ? 'teaching' : 'my school'}</Text>
          </View>
        </View>
        {!session && !error && <ActivityIndicator accessibilityLabel="Loading" color={selectedTheme.accent} size="large" style={{ marginTop: 80 }} />}
        {error && <HapticTouchable onPress={() => load()} haptic="light" style={s.errorBanner}><Ionicons name="alert-circle-outline" size={16} color={selectedTheme.danger} /><Text style={s.errorText}>couldn't load your school — tap to retry</Text></HapticTouchable>}
        {session && session.role === 'learner' && !session.memberships.length && <Card s={s} title="Not part of a school yet">
          <Text style={s.body}>Ask your school for an invitation, or sign in with your school email using “Sign in with your school”.</Text>
          <HapticTouchable haptic="light" onPress={() => openWeb('/join-company')}><Text style={s.link}>I have an invitation link</Text></HapticTouchable>
        </Card>}
        <View style={{ gap: 14 }}>
          {session?.role === 'student' && <StudentView s={s} theme={selectedTheme} onOpenContextHub={onOpenContextHub} reloadKey={reloadKey} />}
          {owner && <OwnerView s={s} theme={selectedTheme} reloadKey={reloadKey} />}
          {session?.role === 'educator' && <TeacherView s={s} theme={selectedTheme} reloadKey={reloadKey} />}
        </View>
      </ScrollView>
    </View>
  );
}

function createStyles(theme: Theme, layout: ReturnType<typeof useResponsiveLayout>, topInset: number) {
  const surface = theme.panel;
  const border = rgbaFromHex(theme.accentHover, theme.isLight ? 0.18 : 0.2);
  return StyleSheet.create({
    root: { flex: 1, backgroundColor: theme.bgPrimary },
    scroll: { width: '100%', maxWidth: layout.contentMaxWidth, alignSelf: 'center', paddingHorizontal: 12, paddingTop: Math.max(topInset + 10, 50), paddingBottom: 110 },
    header: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 14 },
    iconBtn: { width: 42, height: 42, borderRadius: 15, borderWidth: 1, borderColor: border, backgroundColor: rgbaFromHex(surface, 0.82), alignItems: 'center', justifyContent: 'center' },
    iconBtnSm: { width: 34, height: 34, borderRadius: 12, borderWidth: 1, borderColor: border, alignItems: 'center', justifyContent: 'center' },
    kicker: { fontFamily: 'Inter_700Bold', color: theme.accent, fontSize: 10, letterSpacing: 1.7 },
    title: { fontFamily: 'Inter_900Black', color: theme.accentHover, fontSize: 26, lineHeight: 30, letterSpacing: -0.6 },
    card: { gap: 10, borderRadius: 20, borderWidth: 1, borderColor: border, backgroundColor: rgbaFromHex(surface, 0.92), padding: 16, boxShadow: cbTileShadow(0.05) } as ViewStyle,
    cardTitle: { fontFamily: 'Inter_700Bold', color: theme.textPrimary, fontSize: 17, letterSpacing: -0.2 },
    body: { fontFamily: 'Inter_400Regular', color: theme.textSecondary, fontSize: 12.5, lineHeight: 18 },
    link: { fontFamily: 'Inter_600SemiBold', color: theme.accentHover, fontSize: 12.5 },
    row: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: border },
    rowTitle: { fontFamily: 'Inter_600SemiBold', color: theme.textPrimary, fontSize: 13 },
    rowMeta: { fontFamily: 'Inter_400Regular', color: theme.textSecondary, fontSize: 11.5, marginTop: 2, lineHeight: 16 },
    message: { paddingVertical: 8, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: border },
    pill: { borderRadius: 999, borderWidth: 1, borderColor: border, paddingHorizontal: 9, paddingVertical: 3 },
    pillText: { fontFamily: 'Inter_700Bold', color: theme.accentHover, fontSize: 10.5 },
    pillWarn: { borderColor: rgbaFromHex(theme.danger, 0.45) },
    pillWarnText: { color: theme.danger },
    chip: { borderRadius: 999, borderWidth: 1, borderColor: border, paddingHorizontal: 14, paddingVertical: 8, backgroundColor: rgbaFromHex(surface, 0.7) },
    chipOn: { backgroundColor: theme.accent, borderColor: theme.accent },
    chipText: { fontFamily: 'Inter_600SemiBold', color: theme.textSecondary, fontSize: 12 },
    chipTextOn: { color: theme.isLight ? '#fff' : '#17120e' },
    stats: { flexDirection: 'row', gap: 10 },
    stat: { flex: 1, borderRadius: 14, borderWidth: 1, borderColor: border, padding: 12, backgroundColor: rgbaFromHex(surface, 0.7) },
    statValue: { fontFamily: 'Inter_900Black', color: theme.textPrimary, fontSize: 18 },
    statLabel: { fontFamily: 'Inter_600SemiBold', color: theme.textSecondary, fontSize: 10.5, marginTop: 2 },
    btnRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
    smallBtn: { borderRadius: 12, borderWidth: 1, borderColor: border, paddingHorizontal: 12, paddingVertical: 8 },
    smallBtnOn: { borderColor: rgbaFromHex('#7fcf9a', 0.6) },
    smallBtnText: { fontFamily: 'Inter_700Bold', color: theme.accentHover, fontSize: 11.5 },
    smallBtnTextOn: { color: '#7fcf9a' },
    primaryBtn: { borderRadius: 14, backgroundColor: theme.accent, paddingVertical: 12, alignItems: 'center' },
    primaryBtnText: { fontFamily: 'Inter_700Bold', color: theme.isLight ? '#fff' : '#17120e', fontSize: 13 },
    input: { borderRadius: 12, borderWidth: 1, borderColor: border, paddingHorizontal: 12, paddingVertical: 10, color: theme.textPrimary, fontFamily: 'Inter_400Regular', fontSize: 13, backgroundColor: rgbaFromHex(surface, 0.6) },
    errorBanner: { flexDirection: 'row', alignItems: 'center', gap: 8, borderRadius: 14, borderWidth: 1, borderColor: rgbaFromHex(theme.danger, 0.3), backgroundColor: rgbaFromHex(theme.danger, 0.1), paddingHorizontal: 14, paddingVertical: 10, marginBottom: 16 } as ViewStyle,
    errorText: { fontFamily: 'Inter_600SemiBold', color: theme.danger, fontSize: 12 },
  });
}
