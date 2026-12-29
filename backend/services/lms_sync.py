"""Grade passback to Canvas LMS using the Canvas REST API.

A school owner stores a Canvas URL and an access token (encrypted). A teacher links a Cerbyl
class to a Canvas course. Each sync mirrors every published Cerbyl assignment that has grades
as a points-based Canvas assignment (created once, then updated) and posts the graded scores,
matching students by email or login id. Students with no match are reported, never guessed.
"""
import logging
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
    return f"https://{parsed.hostname}" + (f":{parsed.port}" if parsed.port else "")


class Canvas:
    def __init__(self, base_url: str, token: str):
        self.base, self.token = base_url.rstrip("/"), token

    def _request(self, method, path, **kwargs):
        url = path if path.startswith("https://") else f"{self.base}/api/v1{path}"
        try:
            response = requests.request(method, url, headers={"Authorization": f"Bearer {self.token}"}, timeout=TIMEOUT, **kwargs)
        except requests.RequestException:
            raise HTTPException(502, "Canvas could not be reached. Check the address and try again.")
        if response.status_code == 401:
            raise HTTPException(409, "Canvas rejected the access token. Ask your school owner to reconnect Canvas.")
        if response.status_code == 403:
            raise HTTPException(409, "The Canvas token does not have permission for this course.")
        if response.status_code == 404:
            raise HTTPException(404, "Canvas could not find that course or assignment.")
        if not response.ok:
            logger.warning("Canvas %s %s failed: %s %s", method, path, response.status_code, response.text[:300])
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
            url = match.group(1) if match and match.group(1).startswith(self.base + "/") else None
        return items

    def post(self, path, data):
        return self._request("POST", path, data=data).json()

    def put(self, path, data):
        return self._request("PUT", path, data=data).json()


def client_for(db, org_id) -> Canvas:
    from services.school_sso import decrypt_secret
    config = db.get(models.OrganizationLMS, org_id)
    if not config:
        raise HTTPException(409, "Your school has not connected an LMS. Ask the school owner to connect Canvas in the company workspace.")
    return Canvas(config.base_url, decrypt_secret(config.token_encrypted))


def connect(db, org_id, user, base_url: str, token: str):
    from services.school_sso import encrypt_secret
    base = normalize_base_url(base_url)
    me = Canvas(base, token).get("/users/self")
    row = db.get(models.OrganizationLMS, org_id) or models.OrganizationLMS(organization_id=org_id)
    row.provider, row.base_url, row.token_encrypted = "canvas", base, encrypt_secret(token)
    row.account_name, row.updated_by, row.updated_at = (me.get("name") or "")[:200], user.id, now()
    db.add(row)
    return row


def link_course(db, section, user, course_id: str):
    course_id = str(course_id).strip()
    if not re.fullmatch(r"\d{1,20}", course_id):
        raise HTTPException(422, "Enter the Canvas course number from its address, e.g. 12345 in /courses/12345.")
    course = client_for(db, section.course.organization_id).get(f"/courses/{course_id}")
    link = db.get(models.SectionLMSLink, section.id) or models.SectionLMSLink(section_id=section.id)
    if link.external_course_id and link.external_course_id != course_id:
        # A different course: forget assignment mirrors from the old one.
        db.query(models.AssignmentLMSLink).filter(models.AssignmentLMSLink.assignment_id.in_(
            [a.id for a in section.assignments] or [0])).delete(synchronize_session=False)
    link.external_course_id, link.external_course_name, link.updated_by = course_id, (course.get("name") or "")[:255], user.id
    db.add(link)
    return link


def sync_section(db, section, user) -> dict:
    link = db.get(models.SectionLMSLink, section.id)
    if not link:
        raise HTTPException(409, "Link this class to a Canvas course first.")
    canvas = client_for(db, section.course.organization_id)
    course = link.external_course_id
    people = canvas.paged(f"/courses/{course}/users", **{"enrollment_type[]": "student", "include[]": "email"})
    by_key = {}
    for p in people:
        for key in (p.get("email"), p.get("login_id"), p.get("sis_user_id")):
            if key:
                by_key.setdefault(str(key).strip().lower(), p["id"])
    roster = [e for e in section.enrollments if e.status == "active"]
    matched = {e.student_id: by_key.get((e.student.email or "").strip().lower()) for e in roster}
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
