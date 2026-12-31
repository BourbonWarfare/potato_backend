import datetime
import uuid
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, Enum, Text

from bw.missions.automated_tests.status import Status as IterationTestStatus
from bw.missions.category import MissionCategory
from bw.missions.status import MissionStatus
from bw.missions.test_status import TestStatus
from bw.models import Base
from bw.models.types import HtmlSafeString

NAME_LENGTH = 256


class MissionType(Base):
    __tablename__ = 'mission_types'

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(HtmlSafeString(NAME_LENGTH), unique=True)
    signoffs_required: Mapped[int] = mapped_column(default=1)
    numeric_tag: Mapped[int] = mapped_column(unique=True)
    short_name: Mapped[str] = mapped_column(String(8), default='UNKNOWN')
    category: Mapped[MissionCategory] = mapped_column(
        Enum(MissionCategory, values_callable=list, native_enum=False, create_constraint=True, name='mission_category'),
        server_default=MissionCategory.UNCLASSIFIED,
    )


class Mission(Base):
    __tablename__ = 'missions'

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, default=uuid.uuid4)
    server: Mapped[str] = mapped_column(String(length=NAME_LENGTH))
    creation_date: Mapped[datetime.datetime] = mapped_column(server_default=func.current_timestamp())
    author: Mapped[int | None] = mapped_column(ForeignKey('users.id', name='user_who_uploaded_mission'))
    author_name: Mapped[str] = mapped_column(HtmlSafeString(NAME_LENGTH))
    title: Mapped[str] = mapped_column(HtmlSafeString(NAME_LENGTH))
    map: Mapped[str] = mapped_column(HtmlSafeString(NAME_LENGTH))
    mission_type: Mapped[int] = mapped_column(ForeignKey(MissionType.id, name='associated_mission_type'))
    special_flags: Mapped[dict] = mapped_column(JSON)
    status: Mapped[MissionStatus] = mapped_column(
        Enum(MissionStatus, values_callable=list, native_enum=False, create_constraint=True, name='mission_status'),
        server_default=MissionStatus.ACTIVE,
    )

    __table_args__ = (UniqueConstraint('uuid', 'server', name='mission_upload_only_once_to_server'),)


class MissionMerge(Base):
    __tablename__ = 'mission_merges'

    source_mission_id: Mapped[int] = mapped_column(ForeignKey('missions.id', ondelete='RESTRICT'), primary_key=True)
    destination_mission_id: Mapped[int] = mapped_column(ForeignKey('missions.id', ondelete='RESTRICT'), index=True)
    is_primary: Mapped[bool]

    __table_args__ = (
        CheckConstraint('source_mission_id <> destination_mission_id', name='mission_merge_no_self_link'),
        Index('mission_merge_one_primary', 'destination_mission_id', unique=True, postgresql_where=text('is_primary')),
    )


class Iteration(Base):
    __tablename__ = 'mission_iterations'

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid.uuid4)
    file_name: Mapped[str] = mapped_column(HtmlSafeString(NAME_LENGTH))
    mission_id: Mapped[int] = mapped_column(ForeignKey('missions.id'))
    min_player_count: Mapped[int]
    max_player_count: Mapped[int]
    desired_player_count: Mapped[int]
    safe_start_length: Mapped[int] = mapped_column(default=10)
    mission_length: Mapped[int]
    upload_date: Mapped[datetime.datetime] = mapped_column(server_default=func.current_timestamp())
    bwmf_version: Mapped[str]
    iteration: Mapped[int]
    changelog: Mapped[str] = mapped_column(Text)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (UniqueConstraint('iteration', 'mission_id', name='mission_has_single_iteration'),)


class IterationTests(Base):
    __tablename__ = 'iteration_tests'

    iteration: Mapped[int] = mapped_column(ForeignKey(Iteration.id, name='iteration_test_name'))
    test_name: Mapped[str] = mapped_column(String(length=32))
    status: Mapped[Enum] = mapped_column(Enum(IterationTestStatus))
    result: Mapped[JSON] = mapped_column(JSON)

    __table_args__ = (PrimaryKeyConstraint('iteration', 'test_name', name='iteration_tests_pk'),)


class PlayedMission(Base):
    __tablename__ = 'played_missions'

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('arma_sessions.id', name='session_mission_played_in'), index=True)
    iteration_id: Mapped[int] = mapped_column(ForeignKey(Iteration.id, name='iteration_played_in_session'))
    mission_id: Mapped[int] = mapped_column(ForeignKey(Mission.id, name='mission_played_in_session'))
    play_date: Mapped[datetime.datetime] = mapped_column(server_default=func.current_timestamp())
    orbat: Mapped[dict] = mapped_column(JSON)
    final_orbat: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PassedMission(Base):
    __tablename__ = 'passed_missions'

    id: Mapped[int] = mapped_column(primary_key=True)
    iteration_id: Mapped[int] = mapped_column(ForeignKey(Iteration.id, name='iteration_passed'), unique=True)
    mission_id: Mapped[int] = mapped_column(ForeignKey(Mission.id, name='mission_passed'))
    date_passed: Mapped[datetime.datetime] = mapped_column(server_default=func.current_timestamp())


class Review(Base):
    __tablename__ = 'reviews'

    id: Mapped[int] = mapped_column(primary_key=True)
    tester_id: Mapped[int] = mapped_column(ForeignKey('users.id', name='user_who_posted_review'))
    status: Mapped[Enum] = mapped_column(Enum(TestStatus))
    notes: Mapped[dict] = mapped_column(JSON)


class TestResult(Base):
    __test__ = False

    __tablename__ = 'test_results'

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid.uuid4)
    review_id: Mapped[int] = mapped_column(ForeignKey(Review.id, name='attached_review'), unique=True)
    iteration_id: Mapped[int] = mapped_column(ForeignKey(Iteration.id, name='tested_iteration'))
    date_tested: Mapped[datetime.datetime] = mapped_column(server_default=func.current_timestamp())

    __table_args__ = (UniqueConstraint('review_id', 'iteration_id', name='review_maps_to_single_iteration'),)


class TestCosign(Base):
    __test__ = False

    __tablename__ = 'test_cosigns'

    id: Mapped[int] = mapped_column(primary_key=True)
    test_result_id: Mapped[int] = mapped_column(ForeignKey(TestResult.id, name='result_cosigned'))
    tester_id: Mapped[int] = mapped_column(ForeignKey('users.id', name='user_who_cosigned'))

    __table_args__ = (UniqueConstraint('test_result_id', 'tester_id', name='can_only_cosign_once'),)
