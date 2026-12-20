import pytest

from bw.models.realtime import Event
from bw.realtime.event import EventStore
from bw.web_event.base import global_registered_events


@pytest.mark.parametrize(
    ('action', 'arguments'),
    [
        ('lock', {}),
        ('unlock', {}),
        ('mission_browser', {}),
        ('select_mission', {'mission': 'MyMission'}),
        ('notify', {'message': 'Hello players!'}),
    ],
)
def test__remote_admin_event__round_trips_through_event_store(action, arguments):
    name = f'remote_admin:{action}'
    event = global_registered_events[name](**arguments)
    restored = EventStore().web_event_from_model(Event(event=name, event_id=event.id, data=event.data()))

    assert event.id is not None
    assert restored.id == event.id
    assert restored.encoded_string() == name
    assert restored.data() == arguments
