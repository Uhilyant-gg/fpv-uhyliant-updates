"""Names from outside are kept as plain words by the station and the group's server (the worker: test_group_worker.mjs)."""

from plain_names import plain_name, plain_texts

RAW = '<b>Со\u202eкіл</b>\n & Ко '
CLEAN = 'bСокіл/b & Ко'


def test_a_name_is_one_line_of_plain_words():
    assert plain_name(RAW) == CLEAN
    assert plain_name('Крило 1 «Альфа» — R&D') == 'Крило 1 «Альфа» — R&D', 'a usual name stays as it is'
    assert plain_name('x' * 99, 40) == 'x' * 40 and plain_name(None) == ''


def test_a_whole_answer_or_only_its_names():
    assert plain_texts({'a': [{'name': '<i>x'}], 'n': 5, 'ok': None}) == {'a': [{'name': 'ix'}], 'n': 5, 'ok': None}
    record = {'name': '<i>x', 'streams': ['rtsp://a/<b>']}
    assert plain_texts([record], ('name',)) == [{'name': 'ix', 'streams': ['rtsp://a/<b>']}]


def test_the_groups_server_keeps_only_plain_names(tmp_path, monkeypatch):
    from test_group_server import ask, node, wg_group

    state, _, _ = wg_group(tmp_path, monkeypatch)
    code, body = ask(state, 5, callsign=RAW, email='o@x', stationName='<u>ПК', password='orel-pass-1')
    assert code == 200 and [(r['callsign'], r['stationName']) for r in state.pending()] == [(CLEAN, 'uПК')]
    assert state.decide(body['requestId'], True)
    assert state.set_station_name(node(5), '<u>Ноут')[1]['stationName'] == 'uНоут'
    saved = state.put_camera(node(5), {'id': 'c1', 'name': '<i>Ніс', 'type': 'openipc'})[1]['camera']
    assert saved['name'] == 'iНіс' and saved['addedBy'] == CLEAN


def test_the_cloud_group_and_the_servers_cameras_are_cleaned_when_they_come(tmp_path):
    import cloud_api
    from cloud_groups import GroupClient

    group = {'name': '<b>А', 'members': [{'callsign': RAW, 'stations': [{'name': '<b>ПК'}]}]}
    client = GroupClient('https://m', lambda *a, **k: (200, {'version': 1, 'group': group}))
    read = client.read(cloud_api.Session('a@x.com', 't'), 'g' * 32)[1]
    assert read['name'] == 'bА' and read['members'][0]['stations'][0]['name'] == 'bПК'
    assert '<' not in read['members'][0]['callsign']

    from account import AccountRuntime
    from group_runtime import GroupRuntime

    runtime = GroupRuntime(
        AccountRuntime(tmp_path / 'accounts.json'), tmp_path / 'g.json', serve=False, run_async=False
    )
    got = {}
    quiet = lambda self, cameras, me='': got.setdefault('cameras', cameras) and []  # noqa: E731
    runtime._sync = type('Sync', (), {'apply': quiet, 'drop': lambda self, gone, me='': []})()
    camera = {
        'id': 'c1',
        'name': '<b>Ніс',
        'addedNode': 'n2',
        'addedBy': '<b>Орел',
        'flyingBy': '<b>Орел',
        'flyingNode': 'n2',
    }
    runtime._on_synced({'me': 'n1', 'cameras': [camera], 'refused': '<b>Орел'})
    assert got['cameras'][0]['name'] == 'bНіс'
    assert runtime.camera_adders()[0]['c1'][1] == 'bОрел' and runtime.flights == {'c1': 'bОрел'}
    assert '<' not in runtime.message
