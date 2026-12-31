from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.orm import Session, sessionmaker

from bw.error import ConflictError, IterationDoesNotExist
from bw.missions.status import MissionStatus
from bw.models.missions import Iteration, Mission, MissionMerge


@contextmanager
def lock_mission_writes(sessions: sessionmaker[Session], server: str) -> Generator[Session]:
    """Open a transaction and hold the server's write lock until commit or rollback on exit.

    Let this context manage the transaction. Keep file and network work outside it.
    """
    with sessions.begin() as session:
        session.execute(select(func.pg_advisory_xact_lock(func.hashtext('mission-writes'), func.hashtext(server))))
        yield session


def resolve_mission(session: Session, uuid: UUID, server: str | None = None) -> Mission | None:
    """Follow permanent aliases to the active mission; only an unknown UUID returns None."""
    query = select(Mission, MissionMerge.destination_mission_id).outerjoin(
        MissionMerge, MissionMerge.source_mission_id == Mission.id
    )
    lookup = query.where(Mission.uuid == uuid)
    if server is not None:
        lookup = lookup.where(Mission.server == server)
    try:
        row = session.execute(lookup).one_or_none()
    except MultipleResultsFound as err:
        raise ConflictError(f'Mission {uuid} exists on multiple servers; specify a server') from err
    if row is None:
        return None
    server = row[0].server
    seen: set[int] = set()
    while row is not None:
        mission, destination = row
        if mission.id in seen or mission.server != server:
            break
        if mission.status == MissionStatus.ACTIVE and destination is None:
            return mission
        if mission.status != MissionStatus.MERGED or destination is None:
            break
        seen.add(mission.id)
        row = session.execute(query.where(Mission.id == destination)).one_or_none()
    raise ConflictError(f'Mission {uuid} does not resolve to an active mission on {server}')


def iteration_by_filename(session: Session, mission_id: int, filename: str) -> Iteration:
    query = select(Iteration).where(Iteration.mission_id == mission_id, Iteration.file_name == filename)
    try:
        iteration = session.scalars(query).one_or_none()
    except MultipleResultsFound as err:
        raise ConflictError(f'Multiple iterations have filename {filename}') from err
    if iteration is None:
        raise IterationDoesNotExist()
    return iteration
