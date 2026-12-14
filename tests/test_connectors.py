from app.clock import FixedClock
from app.demo import constants as C
from app.demo.feeds import demo01_adapters
from app.domain.contracts import SourceScope
from app.domain.enums import Direction, FetchStatus, ObsField, SourceId


def _run(hh, mm, source, scope):
    clock = FixedClock(C.local(hh, mm))
    ad = next(a for a in demo01_adapters(clock) if a.source_id == source)
    res = ad.fetch(scope)
    return res, (ad.normalize(res) if res.status in (FetchStatus.OK, FetchStatus.EMPTY_VALID)
                 else None)


def _track(hh, mm):
    scope = SourceScope(SourceId.ADIF_STATION_BOARD, C.ORIGIN_ADIF_CODE, Direction.DEPARTURE)
    res, batch = _run(hh, mm, SourceId.ADIF_STATION_BOARD, scope)
    return res, batch and batch.observations[0].value["track"]


def test_demo01_smoke():
    assert _track(9, 0)[1] is None
    assert _track(9, 30)[1] == "4"
    assert _track(9, 40)[1] == "6"
    assert _track(9, 46)[0].status == FetchStatus.ERROR
    _, b = _run(9, 20, SourceId.RENFE_TRIP_UPDATES, SourceScope(SourceId.RENFE_TRIP_UPDATES))
    st = [o for o in b.observations if o.field == ObsField.STOP_TIME]
    assert [o.value["departure_delay_s"] or o.value["arrival_delay_s"] for o in st] == [720, 720]
