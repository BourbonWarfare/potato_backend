from typing import Any

from bw.web_event.base import UniqueEvent


class RemoteAdminEvent(UniqueEvent, namespace='remote_admin', abstract=True):
    def data(self) -> dict[str, Any]:
        return {}


class LockServerEvent(RemoteAdminEvent, event='lock'):
    pass


class UnlockServerEvent(RemoteAdminEvent, event='unlock'):
    pass


class NewMissionEvent(RemoteAdminEvent, event='select_mission'):
    def __init__(self, mission: str, id: str | None = None):
        super().__init__(id=id)
        self.mission = mission

    def data(self) -> dict[str, Any]:
        return {'mission': self.mission}


class MissionBrowserEvent(RemoteAdminEvent, event='mission_browser'):
    pass


class GlobalNotifyEvent(RemoteAdminEvent, event='notify'):
    def __init__(self, message: str, id: str | None = None):
        super().__init__(id=id)
        self.message = message

    def data(self) -> dict[str, Any]:
        return {'message': self.message}
