from dataclasses import dataclass
from typing import Any

from bw.web_event import UniqueEvent


@dataclass
class RemoteAdminEvent(UniqueEvent, namespace='remote_admin', abstract=True):
    def data(self) -> dict[str, Any]:
        return {}


class LockServerEvent(RemoteAdminEvent, event='lock'):
    pass


class UnlockServerEvent(RemoteAdminEvent, event='unlock'):
    pass


class NewMissionEvent(RemoteAdminEvent, event='select_mission'):
    mission: str

    def data(self) -> dict[str, Any]:
        return {'mission': self.mission}


class MissionBrowserEvent(RemoteAdminEvent, event='mission_browser'):
    pass


class GlobalNotifyEvent(RemoteAdminEvent, event='notify'):
    message: str

    def data(self) -> dict[str, Any]:
        return {'message': self.message}
