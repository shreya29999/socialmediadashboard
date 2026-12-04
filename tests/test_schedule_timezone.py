from datetime import datetime

import pytest

from app.core.utils import (
    parse_schedule_datetime,
    schedule_datetime_from_utc,
    schedule_datetime_to_utc_naive,
)


def test_local_schedule_time_is_stored_as_utc():
    local_time = parse_schedule_datetime(
        "2026-12-01T18:00:00",
        "Asia/Kolkata",
    )

    assert schedule_datetime_to_utc_naive(local_time) == datetime(
        2026,
        12,
        1,
        12,
        30,
    )


def test_offset_timestamp_keeps_same_instant():
    local_time = parse_schedule_datetime(
        "2026-12-01T18:00:00+05:30",
        "Asia/Kolkata",
    )

    assert schedule_datetime_to_utc_naive(local_time) == datetime(
        2026,
        12,
        1,
        12,
        30,
    )


def test_z_timestamp_keeps_utc_instant():
    utc_time = parse_schedule_datetime(
        "2026-12-01T12:30:00.000Z",
        "Asia/Kolkata",
    )

    assert schedule_datetime_to_utc_naive(utc_time) == datetime(
        2026,
        12,
        1,
        12,
        30,
    )


def test_utc_schedule_round_trips_to_template_timezone():
    utc_time = datetime(2026, 12, 1, 12, 30)

    assert schedule_datetime_from_utc(
        utc_time,
        "Asia/Kolkata",
    ).isoformat() == "2026-12-01T18:00:00+05:30"


def test_unknown_timezone_is_rejected():
    with pytest.raises(ValueError, match="Unknown timezone"):
        parse_schedule_datetime("2026-12-01T18:00:00", "Invalid/Zone")
