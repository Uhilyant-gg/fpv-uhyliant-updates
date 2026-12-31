"""The chaos check «the drone stays in its failsafe until the flight screen» counts by the moment the screen opened."""

from virtual_camera.chaos import frames_before_flight


def look(t, frames, flown_at=None):
    return t, {"camFrames": frames, "flownAt": flown_at}


def test_frames_sent_while_the_station_was_late_to_say_it_flies_are_no_cut_failsafe():
    # the screen opened at 27.4, the station said so only at 28.3; frames went on from 27.5
    looks = [look(2, 100), look(27.0, 100), look(27.3, 100), look(27.6, 103), look(27.7, 108), look(28.3, 130, 27.4)]
    assert frames_before_flight(looks, 0, 20) == (0, 27.4)


def test_a_frame_just_before_the_screen_is_found():
    looks = [look(2, 100), look(27.0, 100), look(27.3, 101), look(27.6, 120, 27.4)]
    assert frames_before_flight(looks, 0, 20) == (1, 27.4), "the old slack of 0.5 s let this one through"


def test_frames_with_no_flight_screen_at_all_are_found():
    assert frames_before_flight([look(2, 100), look(25, None), look(30, 104)], 0, 20) == (4, None)


def test_the_frames_of_the_flight_before_the_crash_are_not_counted():
    looks = [look(0.5, 90, -50), look(2, 100), look(27.6, 110, 27.4)]
    assert frames_before_flight(looks, 0, 20) == (0, 27.4)
