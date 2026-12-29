"""Canvas grade passback with per-teacher access and class-scoped student matches."""
from collections import defaultdict, Counter
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from fastapi import HTTPException

import models

logger = logging.getLogger(__name__)
TIMEOUT = 20
MAX_PAGES = 20


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_base_url(value: str) -> str:
    value = (value or "").strip().rstrip("/")
    parsed = urlparse(value if "://" in value else "https://" + value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/"):
        raise HTTPException(422, "Enter your Canvas address, for example https://school.instructure.com")
    allowed = {h.strip().lower() for h in os.getenv('CANVAS_ALLOWED_HOSTS', '').split(',')}
    if not parsed.hostname.endswith('.instructure.com') and parsed.hostname not in allowed:
        raise HTTPException(422, "Ask your platform operator to approve this Canvas hostname.")
    if parsed.netloc.lower() not in (parsed.hostname, parsed.hostname + ':443') or parsed.query or parsed.fragment:
        raise HTTPException(422, "Enter only the HTTPS hostname of your Canvas site.")
    return f"https://{parsed.hostname}"


class Canvas:
    def __init__(self, base_url: str, token: str):
        self.base, self.token = base_url.rstrip("/"), token

    def _request(self, method, path, **kwargs):
        url = path if path.startswith("https://") else f"{self.base}/api/v1{path}"
        try:
            response = requests.request(method, url, headers={"Authorization": f"Bearer {self.token}"}, timeout=TIMEOUT, allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise HTTPException(502, "Canvas could not be reached. Check the address and try again.")
        if response.status_code == 401:
            raise HTTPException(409, "Canvas access expired. Reconnect Canvas in the gradebook or contact your school owner.")
        if response.status_code == 403:
            raise HTTPException(409, "The Canvas token does not have permission for this course.")
        if response.status_code == 404:
            raise HTTPException(404, "Canvas could not find that course or assignment.")
        if not 200 <= response.status_code < 300:
            logger.warning("Canvas %s failed with status %s", method, response.status_code)
            raise HTTPException(502, f"Canvas returned an error ({response.status_code}).")
        return response

    def get(self, path, **params):
        return self._request("GET", path, params=params).json()

    def paged(self, path, **params):
        items, url, pages = [], path, 0
        params = {**params, "per_page": 100}
        while url and pages < MAX_PAGES:
            response = self._request("GET", url, params=params if pages == 0 else None)
            items.extend(response.json())
            pages += 1
            match = re.search(r'<([^>]+)>;\s*rel="next"', response.headers.get("Link", ""))
            if match and not match.group(1).startswith(self.base + "/api/v1/"):
                raise HTTPException(502, "Canvas returned an unexpected roster link.")
            url = match.group(1) if match else None
        if url:
            raise HTTPException(422, "Canvas roster is too large to verify safely.")
        return items

    def post(self, path, data):
        return self._request("POST", path, data=data).json()

    def put(self, path, data):
        return self._request("PUT", path, data=data).json()


def clear_course(db, sid):
    db.query(models.SectionLMSStudent).filter_by(section_id=sid).delete()
    assignments = db.query(models.Assignment.id).filter_by(section_id=sid)
    db.query(models.AssignmentLMSLink).filter(models.AssignmentLMSLink.assignment_id.in_(assignments)).delete(synchronize_session=False)


def reset_school(db, org_id, clear_links=True):
    db.query(models.TeacherLMSGrant).filter_by(organization_id=org_id).delete()
    if clear_links:
        links = db.query(models.SectionLMSLink).join(models.ClassSection).join(models.Course).filter(models.Course.organization_id == org_id)
        for link in links:
            clear_course(db, link.section_id)
            db.delete(link)


def client_for(db, org_id, user) -> Canvas:
    from services.school_sso import decrypt_secret
    config = db.get(models.OrganizationLMS, org_id)
    if not config:
        raise HTTPException(409, "Your school has not connected an LMS. Ask the school owner to connect Canvas in the company workspace.")
    if config.provider == 'canvas_oauth':
        from services.canvas_oauth import access_token
        return Canvas(config.base_url, access_token(db, config, user))
    return Canvas(config.base_url, decrypt_secret(config.token_encrypted))


def connect(db, org_id, user, base_url: str, token: str):
    from services.school_sso import encrypt_secret
    base = normalize_base_url(base_url)
    me = Canvas(base, token).get("/users/self")
    row = db.get(models.OrganizationLMS, org_id) or models.OrganizationLMS(organization_id=org_id)
    reset_school(db, org_id, clear_links=row.base_url != base)
    row.provider, row.base_url, row.token_encrypted = "canvas", base, encrypt_secret(token)
    row.account_name, row.updated_by, row.updated_at = (me.get("name") or "")[:200], user.id, now()
    db.add(row)
    return row


def link_course(db, section, user, course_id: str):
    course_id = str(course_id).strip()
    if not re.fullmatch(r"\d{1,20}", course_id):
        raise HTTPException(422, "Enter the Canvas course number from its address, e.g. 12345 in /courses/12345.")
    course = client_for(db, section.course.organization_id, user).get(f"/courses/{course_id}")
    link = db.get(models.SectionLMSLink, section.id) or models.SectionLMSLink(section_id=section.id)
    if link.external_course_id and link.external_course_id != course_id:
        clear_course(db, section.id)
        link.last_result = link.last_synced_at = None
    link.external_course_id, link.external_course_name, link.updated_by = course_id, (course.get("name") or "")[:255], user.id
    db.add(link)
    return link


def roster_snapshot(db, section, user):
    link = db.query(models.SectionLMSLink).filter_by(section_id=section.id).with_for_update().first()
    if not link:
        raise HTTPException(409, "Link this class to a Canvas course first.")
    canvas = client_for(db, section.course.organization_id, user)
    people = canvas.paged(f"/courses/{link.external_course_id}/users", **{
        "enrollment_type[]": "student", "enrollment_state[]": "active", "include[]": "email"})
    people = {str(p["id"]): p for p in people if re.fullmatch(r"[0-9]{1,30}", str(p.get("id")))}
    roster = [e for e in section.enrollments if e.status == "active"]
    saved = {r.student_id: r.external_user_id for r in db.query(models.SectionLMSStudent).filter_by(section_id=section.id)}
    return link, canvas, people, roster, saved


def match_students(people, roster, saved):
    candidates = defaultdict(set)
    for external_id, p in people.items():
        for key in (p.get("email"), p.get("login_id"), p.get("sis_user_id")):
            if key:
                candidates[str(key).strip().casefold()].add(external_id)
    matched = {}
    reserved = set(saved.values())
    for enrollment in roster:
        sid = enrollment.student_id
        if sid in saved:
            matched[sid] = saved[sid] if saved[sid] in people else None
        else:
            options = candidates[(enrollment.student.email or '').strip().casefold()]
            matched[sid] = next(iter(options)) if len(options) == 1 and not reserved.intersection(options) else None
    counts = Counter(matched.values())
    return {sid: external if counts[external] == 1 else None for sid, external in matched.items()}


def review_roster(db, section, user, updates=None, course_id=None):
    link, canvas, people, roster, saved = roster_snapshot(db, section, user)
    if updates is not None:
        if course_id != link.external_course_id:
            raise HTTPException(409, 'The linked Canvas course changed. Reload the roster.')
        active = {e.student_id for e in roster}
        supplied = {item.student_id: item.external_user_id for item in updates}
        if len(supplied) != len(updates) or set(supplied) != active:
            raise HTTPException(409, 'Class roster changed. Reload the roster.')
        proposed = {sid: value for sid, value in supplied.items() if value}
        if len(set(proposed.values())) != len(proposed):
            raise HTTPException(422, 'Each Canvas account can be linked to only one student.')
        if not set(proposed.values()).issubset(people):
            raise HTTPException(422, 'Choose a student currently enrolled in the linked Canvas course.')
        db.query(models.SectionLMSStudent).filter_by(section_id=section.id).delete()
        for sid, value in proposed.items():
            db.add(models.SectionLMSStudent(section_id=section.id, student_id=sid, external_user_id=value))
        saved = proposed
    matched = match_students(people, roster, saved)
    return {'course_id': link.external_course_id,
            'canvas_students': [{'id': key, 'name': p.get('name') or p.get('login_id') or key, 'email': p.get('email')}
                                for key, p in people.items()],
            'students': [{'student_id': e.student_id, 'email': e.student.email or e.student.username,
                          'matched_id': matched[e.student_id], 'external_user_id': saved.get(e.student_id)}
                         for e in roster]}


def sync_section(db, section, user) -> dict:
    link, canvas, people, roster, saved = roster_snapshot(db, section, user)
    course = link.external_course_id
    matched = match_students(people, roster, saved)
    unmatched = sorted({e.student.email or e.student.username for e in roster if not matched[e.student_id]})
    assignments = [a for a in section.assignments if a.status == "published"]
    synced_assignments, grades = 0, 0
    for a in sorted(assignments, key=lambda x: x.id):
        graded = [s for s in a.submissions if s.status == "graded" and s.score is not None and matched.get(s.student_id)]
        if not graded:
            continue
        fields = {"assignment[name]": f"{a.title} (Cerbyl)"[:250], "assignment[points_possible]": str(a.points_possible or 100),
                  "assignment[grading_type]": "points", "assignment[submission_types][]": "none", "assignment[published]": "true",
                  "assignment[description]": "Graded in Cerbyl. Scores are sent from the Cerbyl gradebook."}
        mirror = db.get(models.AssignmentLMSLink, a.id)
        exists = False
        if mirror and mirror.external_course_id == course:
            try:
                canvas.put(f"/courses/{course}/assignments/{mirror.external_assignment_id}", fields)
                exists = True
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise  # anything but "deleted in Canvas" stops the sync
        if not exists:
            created = canvas.post(f"/courses/{course}/assignments", fields)
            if mirror:
                mirror.external_course_id, mirror.external_assignment_id = course, str(created["id"])
            else:
                mirror = models.AssignmentLMSLink(assignment_id=a.id, external_course_id=course, external_assignment_id=str(created["id"]))
                db.add(mirror)
            db.flush()
        data = {f"grade_data[{matched[s.student_id]}][posted_grade]": f"{s.score:g}" for s in graded}
        canvas.post(f"/courses/{course}/assignments/{mirror.external_assignment_id}/submissions/update_grades", data)
        synced_assignments += 1
        grades += len(graded)
    result = {"assignments": synced_assignments, "grades": grades, "students_matched": sum(1 for v in matched.values() if v), "unmatched": unmatched}
    link.last_synced_at, link.last_result = now(), result
    return result
