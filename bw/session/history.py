from collections import defaultdict
from statistics import mean
from uuid import UUID

from sqlalchemy import or_, select, tuple_
from sqlalchemy.orm import Session as DbSession

from bw.error import NotFoundError
from bw.missions.category import MissionCategory
from bw.models.missions import Iteration, Mission, MissionType, PlayedMission
from bw.models.session import Session
from bw.state import State

WINDOWS = (4, 8)
PAGE_SIZE = 25
ORBAT_SIDES = {'WEST': 'BluFor', 'EAST': 'OpFor', 'GUER': 'IndFor', 'CIV': 'Civilian', 'LOGIC': 'Spectators'}


def orbat_by_side(groups: list[dict]) -> list[tuple[str, list[dict]]]:
    by_side = defaultdict(list)
    for group in groups:
        by_side[group['side']].append(group)
    # Match the Discord bot's side order; retain any unfamiliar sides after those.
    sides = [*ORBAT_SIDES, *sorted(by_side.keys() - ORBAT_SIDES.keys())]
    return [(ORBAT_SIDES.get(side, side), by_side[side]) for side in sides if side in by_side]


def _summary(session: Session) -> dict:
    return {
        'id': str(session.uuid),
        'start_date': session.start_date.isoformat(),
        'finish_date': session.finish_date.isoformat() if session.finish_date else None,
    }


def _groups(snapshot: dict | None) -> list[dict]:
    return snapshot.get('groups', []) if snapshot else []


def _display_orbat(snapshot: dict | None) -> list[dict] | None:
    if snapshot is None:
        return None
    return [
        {'side': group['side'], 'name': group['name'], 'members': [member['name'] for member in group['members']]}
        for group in _groups(snapshot)
    ]


def _peak(*snapshots: dict | None) -> int | None:
    return max(
        (
            sum(len(group['members']) for group in _groups(snapshot))
            for snapshot in snapshots
            if snapshot and 'groups' in snapshot
        ),
        default=None,
    )


def _combined_orbat(missions: list[PlayedMission]) -> list[dict]:
    # Use player IDs internally to deduplicate display names, but never expose those IDs in history.
    players = {}
    for mission in missions:
        for snapshot in (mission.orbat, mission.final_orbat):
            for group in _groups(snapshot):
                for member in group['members']:
                    identity = member.get('steam_id') or member['name']
                    players[identity] = (group['side'], group['name'], member['name'])
    groups = defaultdict(list)
    for side, group, name in players.values():
        groups[side, group].append(name)
    return [
        {'side': side, 'name': group, 'members': sorted(members, key=str.casefold)}
        for (side, group), members in sorted(groups.items())
    ]


class SessionHistoryStore:
    @staticmethod
    def _session(db: DbSession, session_id: UUID) -> Session:
        session = db.scalar(select(Session).where(Session.uuid == session_id))
        if session is None:
            raise NotFoundError(f'Session {session_id}')
        return session

    def page(self, state: State, page: int) -> dict:
        with state.Session.begin() as db:
            rows = list(
                db.scalars(
                    select(Session)
                    .where(Session.finish_date.is_not(None))
                    .order_by(Session.start_date.desc(), Session.id.desc())
                    .offset((page - 1) * PAGE_SIZE)
                    .limit(PAGE_SIZE + 1)
                )
            )
            summaries = {
                row.id: _summary(row) | {'observed_peak_players': None, 'mission_titles': []} for row in rows[:PAGE_SIZE]
            }
            if summaries:
                plays = db.execute(
                    select(PlayedMission.session_id, Mission.title, PlayedMission.orbat, PlayedMission.final_orbat)
                    .join(Mission, PlayedMission.mission_id == Mission.id)
                    .where(PlayedMission.session_id.in_(summaries))
                    .order_by(PlayedMission.play_date, PlayedMission.id)
                )
                for session_id, title, starting, final in plays:
                    summary = summaries[session_id]
                    summary['mission_titles'].append(title)
                    if (peak := _peak(starting, final)) is not None:
                        previous = summary['observed_peak_players']
                        summary['observed_peak_players'] = max(previous, peak) if previous is not None else peak
            return {'sessions': list(summaries.values()), 'page': page, 'has_more': len(rows) > PAGE_SIZE}

    def detail(self, state: State, session_id: UUID) -> dict:
        with state.Session.begin() as db:
            session = self._session(db, session_id)
            rows = db.execute(
                select(PlayedMission, Mission, Iteration, MissionType)
                .join(Mission, PlayedMission.mission_id == Mission.id)
                .join(Iteration, PlayedMission.iteration_id == Iteration.id)
                .join(MissionType, Mission.mission_type == MissionType.id)
                .where(PlayedMission.session_id == session.id)
                .order_by(PlayedMission.play_date, PlayedMission.id)
            ).all()
            return _summary(session) | {
                'orbat': _combined_orbat([played for played, _, _, _ in rows]),
                'missions': [
                    {
                        'mission_id': str(mission.uuid),
                        'iteration_id': str(iteration.uuid),
                        'title': str(mission.title),
                        'map': str(mission.map),
                        'server': mission.server,
                        'filename': str(iteration.file_name),
                        'mission_type': str(mission_type.name),
                        'mission_category': mission_type.category,
                        'play_date': played.play_date.isoformat(),
                        'observed_peak_players': _peak(played.orbat, played.final_orbat),
                        'starting_orbat': _display_orbat(played.orbat),
                        'final_orbat': _display_orbat(played.final_orbat),
                    }
                    for played, mission, iteration, mission_type in rows
                ],
            }

    def attendance(self, state: State, session_id: UUID) -> dict:
        with state.Session.begin() as db:
            anchor = self._session(db, session_id)
            history = (
                select(Session.id)
                .where(
                    or_(Session.id == anchor.id, Session.finish_date.is_not(None)),
                    tuple_(Session.start_date, Session.id) <= (anchor.start_date, anchor.id),
                )
                .order_by(Session.start_date.desc(), Session.id.desc())
                .limit(max(WINDOWS))
            )
            plays = (
                select(PlayedMission.session_id, PlayedMission.orbat, PlayedMission.final_orbat, MissionType.category)
                .join(Mission, PlayedMission.mission_id == Mission.id)
                .join(MissionType, Mission.mission_type == MissionType.id)
            )
            windows = {}
            for category in (None, MissionCategory.COOP, MissionCategory.TVT):
                query = (
                    history
                    if category is None
                    else history.where(
                        plays.where(PlayedMission.session_id == Session.id, MissionType.category == category).exists()
                    )
                )
                session_ids = list(db.scalars(query))
                peaks: dict[int, int] = {}
                if session_ids and session_ids[0] == anchor.id:
                    for played_id, starting, final, played_category in db.execute(
                        plays.where(PlayedMission.session_id.in_(session_ids))
                    ):
                        if (category is None or category == played_category) and (peak := _peak(starting, final)) is not None:
                            peaks[played_id] = max(peak, peaks.get(played_id, peak))
                windows[category.value if category is not None else 'overall'] = {
                    'observed_peak_players': peaks.get(anchor.id),
                    'averages': {
                        str(size): mean(peaks[key] for key in session_ids[:size])
                        if len(session_ids) >= size and all(key in peaks for key in session_ids[:size])
                        else None
                        for size in WINDOWS
                    },
                }
            return {'session_id': str(anchor.uuid), 'finished': anchor.finish_date is not None, 'attendance': windows}
