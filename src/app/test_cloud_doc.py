from cloud_doc import digest, merge, observe, settle


def everything(_key):
    return True


def agreed(value, at=10):
    return {"base": digest(value), "h": digest(value), "at": at}


def sync(local, seen, remote, observable=everything, now=100):
    state = observe(local, seen, observable, now)
    result = merge(local, state, remote, observable)
    return result, settle(state, local, result, set(result.apply))


def test_first_link_uploads_what_only_this_pc_has_and_takes_the_cloud_for_the_rest():
    local = {"device:main:a": {"n": 1}, "file:me:map-marks.json": "[]"}
    remote = {"file:me:map-marks.json": {"at": 5, "v": "[1]"}, "device:main:b": {"at": 5, "v": {"n": 2}}}
    result, state = sync(local, {}, remote)
    assert result.push and result.items["device:main:a"]["v"] == {"n": 1}
    assert result.apply == {"file:me:map-marks.json": "[1]", "device:main:b": {"n": 2}}
    assert state["device:main:a"]["base"] == digest({"n": 1})


def test_the_side_that_changed_wins_and_the_later_of_two_changes():
    seen = {"k": agreed("old")}
    mine, _ = sync({"k": "new"}, seen, {"k": {"at": 10, "v": "old"}})
    assert mine.items["k"]["v"] == "new" and not mine.apply
    theirs, _ = sync({"k": "old"}, seen, {"k": {"at": 50, "v": "new"}})
    assert theirs.apply == {"k": "new"} and not theirs.push
    both, _ = sync({"k": "mine"}, seen, {"k": {"at": 50, "v": "theirs"}}, now=100)
    assert both.items["k"]["v"] == "mine"
    both, _ = sync({"k": "mine"}, seen, {"k": {"at": 500, "v": "theirs"}}, now=100)
    assert both.apply == {"k": "theirs"}


def test_a_change_made_offline_keeps_its_own_time():
    state = observe({"k": "offline"}, {"k": agreed("old")}, everything, 40)
    state = observe({"k": "offline"}, state, everything, 900)
    result = merge({"k": "offline"}, state, {"k": {"at": 60, "v": "later"}}, everything)
    assert result.apply == {"k": "later"}


def test_a_deleted_camera_is_deleted_there_but_a_missing_file_comes_back():
    seen = {"device:main:a": agreed({"n": 1}), "file:me:map-marks.json": agreed("[1]")}
    remote = {"device:main:a": {"at": 10, "v": {"n": 1}}, "file:me:map-marks.json": {"at": 10, "v": "[1]"}}
    result, _ = sync({}, seen, remote)
    assert result.items["device:main:a"]["v"] is None and result.push
    assert result.items["file:me:map-marks.json"]["v"] == "[1]"
    assert result.apply == {}
    gone, _ = sync({"device:main:a": {"n": 1}}, seen, {"device:main:a": {"at": 200, "v": None}})
    assert gone.apply == {"device:main:a": None}


def test_another_server_s_records_are_carried_and_never_applied_or_deleted():
    def only_main(key):
        return ":other:" not in key

    seen = {"device:other:a": agreed({"n": 1})}
    remote = {"device:other:a": {"at": 10, "v": {"n": 1}}}
    result, state = sync({}, seen, remote, only_main)
    assert result.items == remote and not result.apply and not result.push
    assert state["device:other:a"] == seen["device:other:a"]


def test_a_change_waiting_to_be_applied_is_seen_again():
    seen = {"k": agreed("old")}
    state = observe({"k": "old"}, seen, everything, 100)
    result = merge({"k": "old"}, state, {"k": {"at": 50, "v": "new"}}, everything)
    waiting = settle(state, {"k": "old"}, result, set())
    assert waiting["k"]["base"] == digest("old")
    again, _ = sync({"k": "old"}, waiting, {"k": {"at": 50, "v": "new"}})
    assert again.apply == {"k": "new"}


def test_data_wiped_in_the_cloud_is_sent_again():
    result, _ = sync({"k": "v"}, {"k": agreed("v")}, {})
    assert result.push and result.items["k"]["v"] == "v"
