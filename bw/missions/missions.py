from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import Session as DbSession

from bw.converters import make_json_safe
from bw.error import (
    CouldNotCreateIteration,
    CouldNotCreateMissionType,
    IterationDoesNotExist,
    MissionDoesNotExist,
    NoMissionTypeWithName,
    NoMissionTypeWithTag,
)
from bw.missions.category import MissionCategory
from bw.missions.lookup import iteration_by_filename, lock_mission_writes, resolve_mission
from bw.missions.status import MissionStatus
from bw.models.auth import User
from bw.models.missions import Iteration, Mission, MissionType, PlayedMission
from bw.models.session import Session
from bw.session.orbat import Orbat
from bw.state import State


class MissionTypeStore:
    def list_mission_types(self, state: State) -> list[MissionType]:
        with state.Session.begin() as session:
            mission_types = list(session.scalars(select(MissionType).order_by(MissionType.numeric_tag)))
            session.expunge_all()
            return mission_types

    def create_mission_type(
        self,
        state: State,
        name: str,
        signoff_requirement: int,
        tag: int,
        *,
        category: MissionCategory = MissionCategory.UNCLASSIFIED,
    ) -> MissionType:
        """
        ### Create a new mission type

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `name` (`str`): The name of the mission type.
        - `signoff_requirement` (`int`): The number of signoffs required for the mission type.
        - `tag` (`int`): The tag for the mission type.
        - `category` (`MissionCategory`): The attendance category, independent of the tag.

        **Returns:**
        - `MissionType`: The created mission type object.

        **Raises:**
        - `CouldNotCreateMissionType`: If a mission type with the same name or tag already exists.
        """
        with state.Session.begin() as session:
            mission_type = MissionType(name=name, signoffs_required=signoff_requirement, numeric_tag=tag, category=category)
            try:
                session.add(mission_type)
                session.flush()
            except IntegrityError as e:
                raise CouldNotCreateMissionType() from e
            session.expunge(mission_type)
        return mission_type

    def update_mission_type(
        self,
        state: State,
        name: str,
        *,
        new_signoff_requirement: int | None = None,
        new_tag: int | None = None,
        new_category: MissionCategory | None = None,
    ) -> MissionType:
        """
        ### Update an existing mission type

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `name` (`str`): The name of the mission type to update.
        - `new_signoff_requirement` (`int | None`): The new signoff requirement, if updating.
        - `new_tag` (`int | None`): The new tag, if updating.
        - `new_category` (`MissionCategory | None`): The new attendance category, if updating.

        **Returns:**
        - `MissionType`: The updated mission type object.

        **Raises:**
        - `NoMissionTypeWithName`: If no mission type with the given name exists.
        """
        with state.Session.begin() as session:
            query = select(MissionType).where(MissionType.name == name)
            try:
                mission_type = session.execute(query).one()[0]
            except NoResultFound as e:
                raise NoMissionTypeWithName(name) from e

            if new_signoff_requirement is not None:
                mission_type.signoffs_required = new_signoff_requirement
            if new_tag is not None:
                mission_type.numeric_tag = new_tag
            if new_category is not None:
                mission_type.category = new_category

            session.flush()
            session.expunge(mission_type)
        return mission_type

    def delete_mission_type(self, state: State, name: str):
        """
        ### Delete a mission type by name

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `name` (`str`): The name of the mission type to delete.
        """
        with state.Session.begin() as session:
            query = delete(MissionType).where(MissionType.name == name)
            session.execute(query)

    def mission_type_from_name(self, state: State, name: str) -> MissionType:
        """
        ### Retrieve a mission type by name

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `name` (`str`): The name of the mission type to retrieve.

        **Returns:**
        - `MissionType`: The mission type object with the given name.

        **Raises:**
        - `NoMissionTypeWithName`: If no mission type with the given name exists.
        """
        with state.Session.begin() as session:
            query = select(MissionType).where(MissionType.name == name)
            try:
                mission_type = session.execute(query).one()[0]
            except NoResultFound as e:
                raise NoMissionTypeWithName(name) from e
            session.expunge(mission_type)
        return mission_type

    def mission_type_from_tag(self, state: State, tag: int) -> MissionType:
        """
        ### Retrieve a mission type by tag

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `tag` (`int`): The tag of the mission.

        **Returns:**
        - `MissionType`: The mission type object with the given tag.

        **Raises:**
        - `NoMissionTypeWithTag`: If no mission type with the given tag exists.
        """
        with state.Session.begin() as session:
            query = select(MissionType).where(MissionType.numeric_tag == tag)
            try:
                mission_type = session.execute(query).one()[0]
            except NoResultFound as e:
                raise NoMissionTypeWithTag(tag) from e
            session.expunge(mission_type)
        return mission_type

    def mission_type_from_id(self, state: State, tag_id: int) -> MissionType:
        """
        ### Retrieve a mission type by its primary key

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `tag_id` (`int`): The primary key of the mission tag.

        **Returns:**
        - `MissionType`: The mission type object with the given primary key.

        **Raises:**
        - `NoMissionTypeWithTag`: If no mission type with the given primary key exists.
        """
        with state.Session.begin() as session:
            query = select(MissionType).where(MissionType.id == tag_id)
            try:
                mission_type = session.execute(query).one()[0]
            except NoResultFound as e:
                raise NoMissionTypeWithTag(tag_id) from e
            session.expunge(mission_type)
        return mission_type


class MissionStore:
    def get_or_create_mission(
        self,
        state: State,
        server: str,
        creator: User,
        author: str,
        title: str,
        map: str,
        type: MissionType,
        flags: dict,
        uuid: UUID,
    ) -> Mission:
        """
        ### Resolve the upload UUID or create a new mission on this server

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `server` ('str`): The server which the mission is uploaded to
        - `creator` (`User`): The user creating the mission.
        - `author` (`str`): The name of the author.
        - `title` (`str`): The title of the mission.
        - `type` (`MissionType`): The mission type.
        - `flags` (`dict`): Special flags for the mission.
        - `uuid` (`UUID`): The UUID of the mission, generated from its name.

        **Returns:**
        - `Mission`: The created mission object.
        """
        with state.Session.begin() as session:
            lock_mission_writes(session, server)
            existing = resolve_mission(session, uuid, server)
            if existing is not None:
                session.expunge(existing)
                return existing
            mission = Mission(
                server=server,
                author=creator.id,
                author_name=author,
                title=title,
                map=map,
                mission_type=type.id,
                special_flags=flags,
                uuid=uuid,
            )
            session.add(mission)
            session.flush()
            session.expunge(mission)
        return mission

    def get_missions_by_author(self, state: State, author: str) -> list[Mission]:
        """
        ### Retrieve missions by author

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `author` (`str`): The name of the author.

        **Returns:**
        - `list[Mission]`: A list of missions authored by the specified author.
        """
        with state.Session.begin() as session:
            query = (
                select(Mission)
                .where(Mission.author_name == author, Mission.status == MissionStatus.ACTIVE)
                .order_by(Mission.creation_date)
            )
            missions = session.execute(query).all()
            for mission in missions:
                session.expunge(mission[0])
        return [mission[0] for mission in missions]

    def get_existing_missions_by_author_with_title(self, state: State, author: str, title: str) -> list[Mission]:
        """
        ### Retrieve existing missions by author and title

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `author` (`str`): The name of the author.
        - `title` (`str`): The title of the mission.

        **Returns:**
        - `list[Mission]`: A list of existing missions matching the author and title.
        """
        with state.Session.begin() as session:
            query = (
                select(Mission)
                .where(Mission.author_name == author, Mission.title == title, Mission.status == MissionStatus.ACTIVE)
                .order_by(Mission.creation_date)
            )
            missions = session.execute(query).all()
            for mission in missions:
                session.expunge(mission[0])
        return [mission[0] for mission in missions]

    def mission_with_iteration(self, state: State, iteration: Iteration) -> Mission:
        """
        ### Retrieve existing mission via its iteration

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `iteration` (`Iteration`): The iteration which is one of this missions

        **Returns:**
        - `Mission`: The mission.
        """
        with state.Session.begin() as session:
            query = select(Mission).join(Iteration, Iteration.mission_id == Mission.id).where(Iteration.id == iteration.id)
            mission = session.execute(query).one()[0]
            session.expunge(mission)
        return mission

    def mission_with_uuid(self, state: State, uuid: UUID) -> Mission:
        """
        ### Retrieve existing mission via it's UUID

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `uuid` (`UUID`): The UUID a mission may have.

        **Returns:**
        - `Mission`: The mission, if the UUID is in the database.
        """
        with state.Session.begin() as session:
            mission = resolve_mission(session, uuid)
            if mission is None:
                raise MissionDoesNotExist(uuid)
            session.expunge(mission)
        return mission

    def mission_with_uuid_in_server(self, state: State, uuid: UUID, server: str) -> Mission:
        """
        ### Retrieve existing mission via it's UUID

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `uuid` (`UUID`): The UUID a mission may have.

        **Returns:**
        - `Mission`: The mission, if the UUID is in the database.
        """
        with state.Session.begin() as session:
            mission = resolve_mission(session, uuid, server)
            if mission is None:
                raise MissionDoesNotExist(uuid)
            session.expunge(mission)
        return mission

    def iteration_with_uuid(self, state: State, uuid: UUID) -> Iteration:
        """
        ### Retrieve existing iteration via it's UUID

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `uuid` (`UUID`): The UUID an iteration may have.

        **Returns:**
        - `Iteration`: The iteration, if the UUID is in the database.

        **Raises:**
        - `IterationDoesNotExist`: If no iteration with the given UUID exists.
        """
        with state.Session.begin() as session:
            query = select(Iteration).where(Iteration.uuid == uuid)
            try:
                iteration = session.execute(query).one()[0]
            except NoResultFound as e:
                raise IterationDoesNotExist() from e
            session.expunge(iteration)
        return iteration

    def iteration_with_mission_and_name(self, state: State, mission: Mission, file_name_no_pbo: str) -> Iteration:
        with state.Session.begin() as session:
            current = resolve_mission(session, mission.uuid, mission.server)
            if current is None:
                raise MissionDoesNotExist(mission.uuid)
            iteration = iteration_by_filename(session, current.id, file_name_no_pbo)
            session.expunge(iteration)
        return iteration

    def mission_iteration_for_report(self, state: State, server: str, uuid: UUID, filename: str) -> tuple[UUID, UUID]:
        with state.Session.begin() as session:
            lock_mission_writes(session, server)
            mission, iteration = self._mission_iteration_for_report(session, server, uuid, filename)
            return mission.uuid, iteration.uuid

    @staticmethod
    def _mission_iteration_for_report(session: DbSession, server: str, uuid: UUID, filename: str) -> tuple[Mission, Iteration]:
        mission = resolve_mission(session, uuid, server)
        if mission is None:
            raise MissionDoesNotExist(uuid)
        return mission, iteration_by_filename(session, mission.id, filename)

    def add_iteration(
        self,
        state: State,
        server: str,
        mission_uuid: UUID,
        mission_file: str,
        min_players: int,
        desired_players: int,
        max_players: int,
        safe_start_length: int,
        mission_length: int,
        bwmf_version: str,
        changelog: dict,
    ) -> tuple[UUID, Iteration]:
        """
        ### Add a new iteration to the current mission for this upload UUID

        Adds a new iteration, incrementing the iteration number.

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `server` (`str`): The upload server.
        - `mission_uuid` (`UUID`): The UUID derived from the upload, which may now be an alias.
        - `mission_file` (`str`): The file name of the mission iteration.
        - `min_players` (`int`): Minimum player count.
        - `desired_players` (`int`): Desired player count.
        - `max_players` (`int`): Maximum player count.
        - `safe_start_length` (`int`): Safe start length in minutes.
        - `mission_length` (`int`): Mission length in minutes.
        - `bwmf_version` (`str`): The bwmf version.
        - `changelog` (`dict`): The changelog for this iteration.

        **Returns:**
        - The current mission UUID and the created iteration.

        **Raises:**
        - `MissionDoesNotExist`: If the mission does not exist.
        - `CouldNotCreateIteration`: If a constraint is violated when creating the iteration.
        """
        with state.Session.begin() as session:
            lock_mission_writes(session, server)
            mission = resolve_mission(session, mission_uuid, server)
            if mission is None:
                raise MissionDoesNotExist(mission_uuid)
            query = select(Iteration.iteration).where(Iteration.mission_id == mission.id).order_by(Iteration.iteration.desc())
            previous_iteration = session.scalars(query).first()
            if not previous_iteration:
                previous_iteration = 0

            iteration = Iteration(
                mission_id=mission.id,
                file_name=mission_file,
                min_player_count=min_players,
                max_player_count=max_players,
                desired_player_count=desired_players,
                bwmf_version=bwmf_version,
                safe_start_length=safe_start_length,
                mission_length=mission_length,
                iteration=previous_iteration + 1,
                changelog=changelog,
            )
            try:
                session.add(iteration)
                session.flush()
            except IntegrityError as e:
                raise CouldNotCreateIteration() from e
            session.expunge(iteration)
            return mission.uuid, iteration

    def all_mission_iterations(self, state: State, mission: Mission) -> list[Iteration]:
        """
        ### Retrieve all iterations for a mission

        Returns all iterations for a given mission, ordered by iteration number (ascending).

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `mission` (`Mission`): The mission whose iterations to retrieve.

        **Returns:**
        - `list[Iteration]`: A list of all `Iteration` objects for the mission.
        """
        with state.Session.begin() as session:
            query = select(Iteration).where(Iteration.mission_id == mission.id).order_by(Iteration.iteration)

            iterations = []
            for iteration in session.execute(query).all():
                session.expunge(iteration[0])
                iterations.append(iteration[0])
        return iterations

    def mission_count(self, state: State) -> int:
        """
        ### Return how many missions are uploaded in the database

        **Args:**
        - `state` (`State`): The application state containing the database connection.

        **Returns:**
        - `int`: Count of all uploaded missions.
        """
        with state.Session.begin() as session:
            query = select(func.count()).select_from(Mission).where(Mission.status == MissionStatus.ACTIVE)
            result: int = session.execute(query).scalar()
            return result

    def get_missions_by_page(self, state: State, page: int, items_per_page: int) -> list[tuple[Mission, MissionType, User]]:
        """
        ### Return page of mission containing at most `items_per_page`

        **Args:**
        - `state` (`State`): The application state containing the database connection.
        - `page` (`int`): The page which to get from.
        - `items_per_page` (`int`): How many items to retrieve at most.

        **Returns:**
        - `list[Mission]`: List of missions for this page.
        """
        with state.Session.begin() as session:
            query = (
                select(Mission, MissionType, User)
                .offset((page - 1) * items_per_page)
                .limit(items_per_page)
                .join(MissionType, Mission.mission_type == MissionType.id)
                .join(User, Mission.author == User.id)
                .where(Mission.status == MissionStatus.ACTIVE)
                .order_by(Mission.creation_date.desc())
            )
            results = session.execute(query).tuples().all()
            session.expunge_all()
            return list(results)


class MissionHistoryStore:
    def add_played_mission(
        self,
        state: State,
        server: str,
        mission_uuid: UUID,
        filename: str,
        session: Session,
        orbat: Orbat,
        final_orbat: Orbat | None = None,
    ) -> tuple[UUID, UUID]:
        """Resolve the callback and record history under the same lock used by merges."""
        with state.Session.begin() as db_session:
            lock_mission_writes(db_session, server)
            mission, iteration = MissionStore._mission_iteration_for_report(db_session, server, mission_uuid, filename)
            played = PlayedMission(
                session_id=session.id,
                iteration_id=iteration.id,
                mission_id=iteration.mission_id,
                orbat=make_json_safe(orbat),
                final_orbat=make_json_safe(final_orbat) if final_orbat is not None else None,
            )
            db_session.add(played)
            return mission.uuid, iteration.uuid
