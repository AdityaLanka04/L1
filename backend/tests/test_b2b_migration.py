"""Check the frozen B2B revisions against a database with existing data."""
import importlib.util
import os
import sys
from datetime import date
from pathlib import Path

os.environ['DATABASE_URL'] = 'sqlite://'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect

import models

B2B_TABLES = {
    'class_studies', 'class_study_progress', 'course_chats', 'course_material_text',
    'organization_licenses', 'organization_invites', 'organization_audit', 'learning_lessons',
    'lesson_completions', 'learning_checkpoints', 'checkpoint_attempts', 'learning_interventions',
    'submission_revisions', 'checkpoint_retries',
}


def revision(filename):
    path = Path(__file__).resolve().parents[1] / 'alembic' / 'versions' / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_b2b_revision_keeps_existing_users_and_matches_runtime_tables():
    engine = create_engine('sqlite://')

    @event.listens_for(engine, 'connect')
    def enable_foreign_keys(conn, _):
        conn.execute('PRAGMA foreign_keys=ON')

    tables = [table for table in models.Base.metadata.sorted_tables if table.name not in B2B_TABLES]
    models.Base.metadata.create_all(engine, tables=tables)
    company_learning = revision('b2b20260911a_company_learning.py')
    study = revision('a7b20261225_class_study.py')
    pilot = revision('f6a20261224_coaching_pilot.py')
    with engine.begin() as conn:
        conn.execute(models.User.__table__.insert().values(id=1, username='existing', email='existing@example.com', account_role='educator'))
        conn.execute(models.Organization.__table__.insert().values(id=1, name='Centre', slug='centre'))
        conn.execute(models.Course.__table__.insert().values(id=1, organization_id=1, code='MATH', title='Mathematics'))
        conn.execute(models.AcademicTerm.__table__.insert().values(
            id=1, organization_id=1, name='Pilot', starts_on=date(2026, 1, 1), ends_on=date(2026, 12, 31),
        ))
        conn.execute(models.ClassSection.__table__.insert().values(id=1, course_id=1, academic_term_id=1, name='Batch', instructor_id=1))
        with Operations.context(MigrationContext.configure(conn)):
            company_learning.upgrade()
            conn.exec_driver_sql("insert into learning_checkpoints (id,section_id,title,concept,questions,status,created_by,created_at) values (1,1,'Practice','Math','[]','published',1,CURRENT_TIMESTAMP)")
            conn.exec_driver_sql("insert into checkpoint_attempts (id,checkpoint_id,student_id,answers,confidence,results,score_percent,submitted_at) values (1,1,1,'[]','[]','[]',75,CURRENT_TIMESTAMP)")
            pilot.upgrade()
            study.upgrade()
        for name in B2B_TABLES:
            assert {column['name'] for column in inspect(conn).get_columns(name)} == set(models.Base.metadata.tables[name].columns.keys())
        assert conn.exec_driver_sql('select score_percent from checkpoint_attempts where id=1').scalar() == 75
        with Operations.context(MigrationContext.configure(conn)):
            study.downgrade()
            pilot.downgrade()
            assert conn.exec_driver_sql('select score_percent from checkpoint_attempts where id=1').scalar() == 75
            company_learning.downgrade()
        assert conn.exec_driver_sql('select username from users').scalar() == 'existing'
        assert 'learning_lessons' not in inspect(conn).get_table_names()
