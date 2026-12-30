import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlmodel import Session, delete

BACKEND_DIR = Path(__file__).resolve().parent.parent
_TMP_DB_DIR = Path(tempfile.mkdtemp(prefix="fairgrade-testdb-"))
atexit.register(lambda: shutil.rmtree(_TMP_DB_DIR, ignore_errors=True))

os.environ.setdefault("SANDBOX", "local")
os.environ.setdefault("CROSS_CHECK_COUNT", "30")
os.environ.setdefault("CHECKER_STRICTNESS_COUNT", "10")
os.environ["OPENAI_API_KEY"] = ""  # tests never call the real API
os.environ["SESSION_SECRET"] = "test-session-secret-not-for-prod"
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DB_DIR / 'test.db').as_posix()}"

sys.path.insert(0, str(BACKEND_DIR))

from app.db import engine  # noqa: E402
from app.grader.sandbox import cleanup_leftover_containers  # noqa: E402
from app.models import (  # noqa: E402
    Assessment,
    AssessmentQuestion,
    Attempt,
    AuditLog,
    Draft,
    DraftRevision,
    Grade,
    GradeJob,
    IntegrityEvent,
    Invite,
    Question,
    QuestionJob,
    Submission,
    TestCase,
    User,
)


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    cleanup_leftover_containers()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")


@pytest.fixture()
def db_session(migrated_db):
    with Session(engine) as session:
        session.exec(delete(AuditLog))
        session.exec(delete(DraftRevision))
        session.exec(delete(IntegrityEvent))
        session.exec(delete(Grade))
        session.exec(delete(GradeJob))
        session.exec(delete(Submission))
        session.exec(delete(Draft))
        session.exec(delete(Attempt))
        session.exec(delete(Invite))
        session.exec(delete(AssessmentQuestion))
        session.exec(delete(Assessment))
        session.exec(delete(QuestionJob))
        session.exec(delete(TestCase))
        session.exec(delete(Question))
        session.exec(delete(User))
        session.commit()
    with Session(engine) as session:
        yield session
