import meet_hub_id


def test_the_key_is_looked_for_where_the_station_keeps_it(tmp_path):
    folder = tmp_path / 'FPV-Uhyliant' / 'wireguard'
    env = {'ProgramData': str(tmp_path)}
    assert meet_hub_id.hub_pub(env) == folder / 'request' / 'hub.pub', 'a station from before the direct tunnels'
    (folder / 'state').mkdir(parents=True)
    (folder / 'state' / 'hub.pub').write_text('x')
    assert meet_hub_id.hub_pub(env) == folder / 'state' / 'hub.pub'


def test_a_closed_folder_is_said_and_not_a_crash(tmp_path, monkeypatch, capsys):
    def closed(self, *a, **kw):
        raise PermissionError(13, 'denied', str(self))

    monkeypatch.setattr(
        meet_hub_id, 'hub_pub', lambda env=None, real=meet_hub_id.hub_pub: real({'ProgramData': str(tmp_path)})
    )
    monkeypatch.setattr(meet_hub_id.Path, 'is_file', closed)
    monkeypatch.setattr(meet_hub_id.Path, 'read_text', closed)
    assert meet_hub_id.main([]) == 1 and 'No hub on this PC' in capsys.readouterr().out
