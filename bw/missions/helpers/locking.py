from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker


@contextmanager
def lock_mission_writes(sessions: sessionmaker[Session], server: str) -> Generator[Session]:
    """Open a transaction and hold the server's write lock until commit or rollback on exit.

    Let this context manage the transaction. Keep file and network work outside it.
    """
    with sessions.begin() as session:
        session.execute(select(func.pg_advisory_xact_lock(func.hashtext('mission-writes'), func.hashtext(server))))
        yield session
