from video_delay import FlashTimer, VideoDelayMeter


def test_each_flash_is_timed_to_its_first_bright_frame():
    t = FlashTimer()
    now = 0.0
    for flash in range(6):
        for _ in range(10):  # dark frames, 30 fps
            now += 0.033
            t.frame(now, 20)
        t.flash(now)
        now += 0.140  # the flash comes back 140 ms later
        t.frame(now, 230)
        t.frame(now + 0.033, 230)  # the same flash again: not a new sample
    assert len(t.samples) == 6 and all(abs(ms - 140) < 1 for ms in t.samples)


def test_noise_is_not_a_flash():
    t = FlashTimer()
    t.flash(0.0)
    for k in range(20):
        t.frame(k * 0.03, 100 + (k % 3))
    assert t.samples == []


def test_without_video_it_says_why():
    meter = VideoDelayMeter()
    meter.start()
    assert not meter.running and "Немає відео" in meter.message
