import logging
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import Table, func, literal, select, update
from sqlalchemy.orm import Session

from bw.auth.roles import Roles
from bw.error import ConflictError, MissionDoesNotExist, NotEnoughPermissions
from bw.missions.helpers.locking import lock_mission_writes
from bw.missions.helpers.lookup import resolve_mission
from bw.missions.response import MergeCandidate, MissionLineageResponse, MissionMergeResponse, MovedIteration
from bw.missions.status import MissionStatus
from bw.models.auth import BotUser, Role, User
from bw.models.missions import Iteration, Mission, MissionMerge, PassedMission, PlayedMission
from bw.state import State

logger = logging.getLogger('bw.missions')


def _human_merge_grant(session: Session, actor_id: int) -> bool:
    if session.scalar(select(BotUser.id).where(BotUser.user_id == actor_id)) is not None:
        raise NotEnoughPermissions()
    role = session.scalar(select(Role).join(User, User.role == Role.id).where(User.id == actor_id))
    return role is not None and role.into_roles().has(Roles.can_merge_mission)


def merge_missions(state: State, actor_id: int, server: str, source_uuids: list[UUID]) -> MissionMergeResponse:
    """Authorize by current role or ownership, then merge and renumber in one transaction."""
    with lock_mission_writes(state.Session, server) as session:
        granted = _human_merge_grant(session, actor_id)
        sources = {
            mission.uuid: mission
            for mission in session.scalars(select(Mission).where(Mission.server == server, Mission.uuid.in_(source_uuids)))
        }
        if not granted and (not sources or any(source.author != actor_id for source in sources.values())):
            raise NotEnoughPermissions()
        for uuid in source_uuids:
            if uuid not in sources:
                raise MissionDoesNotExist(uuid)

        primary = sources[source_uuids[0]]
        if any(source.status != MissionStatus.ACTIVE for source in sources.values()):
            raise ConflictError('Only active missions can be merged')
        if primary.author is None or any(source.author != primary.author for source in sources.values()):
            raise ConflictError('Missions must have the same recorded uploader')
        if any(source.mission_type != primary.mission_type for source in sources.values()):
            raise ConflictError('Missions must have the same mission type')

        canonical_uuid = uuid4()
        source_ids = {source.id: source.uuid for source in sources.values()}
        # Copy stored strings in SQL so they do not pass through HtmlSafeString a second time.
        missions = cast(Table, Mission.__table__)
        metadata = [
            missions.c[name] for name in ('server', 'author', 'author_name', 'title', 'map', 'mission_type', 'special_flags')
        ]
        creation_date = select(func.min(Mission.creation_date)).where(Mission.id.in_(source_ids)).scalar_subquery()
        destination_id = session.execute(
            missions.insert()
            .from_select(
                ['uuid', 'creation_date', *[column.name for column in metadata]],
                select(literal(canonical_uuid), creation_date, *metadata).where(missions.c.id == primary.id),
            )
            .returning(missions.c.id)
        ).scalar_one()

        moved = []
        iterations = session.scalars(
            select(Iteration).where(Iteration.mission_id.in_(source_ids)).order_by(Iteration.upload_date, Iteration.id)
        )
        for number, iteration in enumerate(iterations, start=1):
            moved.append(MovedIteration(iteration.uuid, source_ids[iteration.mission_id], iteration.iteration, number))
            iteration.mission_id = destination_id
            iteration.iteration = number
        for history in (PlayedMission, PassedMission):
            session.execute(update(history).where(history.mission_id.in_(source_ids)).values(mission_id=destination_id))
        for source in sources.values():
            source.status = MissionStatus.MERGED
            session.add(
                MissionMerge(
                    source_mission_id=source.id, destination_mission_id=destination_id, is_primary=source.id == primary.id
                )
            )
        response = MissionMergeResponse(server, canonical_uuid, primary.uuid, source_uuids, len(moved), moved)

    logger.info(
        'Mission merge actor=%s authorization=%s server=%s sources=%s canonical=%s source_count=%s iteration_count=%s',
        actor_id,
        'role' if granted else 'uploader',
        server,
        source_uuids,
        canonical_uuid,
        len(source_uuids),
        len(moved),
    )
    return response


def mission_lineage(state: State, server: str, uuid: UUID) -> MissionLineageResponse:
    """Resolve the current mission, then walk back through its unchanged source links."""
    with state.Session.begin() as session:
        mission = resolve_mission(session, uuid, server)
        if mission is None:
            raise MissionDoesNotExist(uuid)
        primary = None
        retired = []
        seen = {mission.id}
        frontier = {mission.id}
        while frontier:
            links = session.execute(
                select(Mission, MissionMerge)
                .join(MissionMerge, MissionMerge.source_mission_id == Mission.id)
                .where(MissionMerge.destination_mission_id.in_(frontier))
            )
            parents, primaries = set(), set()
            frontier = set()
            for source, link in links:
                if source.status != MissionStatus.MERGED or source.server != server or source.id in seen:
                    raise ConflictError(f'Inconsistent merge lineage for mission {uuid}')
                if link.is_primary:
                    primaries.add(link.destination_mission_id)
                    if link.destination_mission_id == mission.id:
                        primary = source.uuid
                parents.add(link.destination_mission_id)
                seen.add(source.id)
                frontier.add(source.id)
                retired.append(source.uuid)
            if primaries != parents:
                raise ConflictError(f'Inconsistent merge lineage for mission {uuid}')
        return MissionLineageResponse(server, mission.uuid, primary, sorted(retired))


def _title_rank(title: str, query: str) -> tuple[int, int]:
    title = title.casefold()
    if title == query:
        return 0, 0
    if title.startswith(query):
        return 1, len(title) - len(query)
    # Levenshtein distance; keep only the previous row.
    row = list(range(len(title) + 1))
    for i, char in enumerate(query, start=1):
        next_row = [i]
        for j, letter in enumerate(title, start=1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (char != letter)))
        row = next_row
    return 2, row[-1]


def merge_candidates(state: State, actor_id: int, server: str, query: str, first_uuid: UUID | None) -> list[MergeCandidate]:
    with state.Session.begin() as session:
        granted = _human_merge_grant(session, actor_id)
        candidates = select(Mission).where(Mission.server == server, Mission.status == MissionStatus.ACTIVE)
        if first_uuid is None:
            candidates = candidates.where(Mission.author == actor_id)
        else:
            first = session.scalar(select(Mission).where(Mission.server == server, Mission.uuid == first_uuid))
            if first is None:
                raise MissionDoesNotExist(first_uuid)
            if not granted and first.author != actor_id:
                raise NotEnoughPermissions()
            if first.status != MissionStatus.ACTIVE:
                raise MissionDoesNotExist(first_uuid)
            if first.author is None:
                return []
            candidates = candidates.where(
                Mission.author == first.author, Mission.mission_type == first.mission_type, Mission.id != first.id
            )
        candidates = candidates.order_by(Mission.creation_date.desc(), Mission.id)
        if not query:
            candidates = candidates.limit(25)
        missions = list(session.scalars(candidates))
        if query:
            query = query.casefold()
            missions.sort(key=lambda mission: _title_rank(mission.title, query))
        return [MergeCandidate(mission.uuid, mission.title, mission.creation_date) for mission in missions[:25]]
