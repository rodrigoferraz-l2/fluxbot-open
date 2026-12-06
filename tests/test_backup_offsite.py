import io
import json
import tarfile
from datetime import datetime, timezone

import pytest

from scripts.backup_offsite import BackupError, make_bundle, publish, retention, safe_name, storage_snapshot


class FakeStorage:
    def __init__(self, public=False, corrupt=False, fail_upload=False, bad_marker=False):
        self.public = public
        self.corrupt = corrupt
        self.fail_upload = fail_upload
        self.bad_marker = bad_marker
        self.objects = {}
        self.removed = []
        self.list_calls = []

    def bucket(self, bucket):
        return {'id': bucket, 'public': self.public}

    def upload(self, bucket, name, data, mime):
        if self.fail_upload:
            raise BackupError('upload simulado')
        self.objects[name] = data

    def download(self, bucket, name):
        if self.corrupt and name.endswith('.gpg'):
            return b'corrupt'
        if self.bad_marker and name.endswith('.json'):
            return b'bad marker'
        return self.objects[name]

    def list(self, bucket, prefix=''):
        self.list_calls.append((bucket, prefix))
        return [{'name': k.removeprefix(prefix + '/'), 'id': 'synthetic'} for k in self.objects if k.startswith(prefix + '/')]

    def remove(self, bucket, names):
        self.removed.extend(names)


def publish_fixture(tmp_path, api):
    encrypted = tmp_path / 'package.gpg'
    encrypted.write_bytes(b'encrypted synthetic package')
    return publish(api, 'private', '20260928-120000-42', encrypted, {'files': {'db': {}}}, 14, tmp_path / 'state.json')


def test_verified_upload_publishes_marker_and_state(tmp_path):
    api = FakeStorage()
    result = publish_fixture(tmp_path, api)
    assert result['verified'] is True
    assert len(api.objects) == 2
    marker = json.loads(api.objects['daily/run-20260928-120000-42.verified.json'])
    assert json.loads((tmp_path / 'state.json').read_text()) == marker
    assert (tmp_path / 'state.json').stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('options', [{'public': True}, {'corrupt': True}, {'fail_upload': True}, {'bad_marker': True}])
def test_failure_never_retains_or_advances_success(tmp_path, options):
    api = FakeStorage(**options)
    (tmp_path / 'state.json').write_text('previous-good-state')
    with pytest.raises(BackupError):
        publish_fixture(tmp_path, api)
    assert api.removed == []
    assert api.list_calls == []
    assert (tmp_path / 'state.json').read_text() == 'previous-good-state'


def test_retention_only_old_committed_backups_and_preserves_latest_two():
    api = FakeStorage()
    for stamp in ['20260101-120000-1', '20260102-120000-1', '20260103-120000-1', '20260928-120000-1']:
        for suffix in ['tar.gz.gpg', 'verified.json']:
            api.objects[f'daily/run-{stamp}.{suffix}'] = b'data'
    api.objects['daily/run-20200101-120000-1.tar.gz.gpg'] = b'uncommitted'
    api.objects['daily/unrelated.txt'] = b'keep'
    removed = retention(api, 'private', datetime(2026, 9, 28, tzinfo=timezone.utc), 14)
    assert removed == 2
    assert len(api.removed) == 4
    assert all('20260101' in k or '20260102' in k for k in api.removed)


def test_retention_rejects_zero_days():
    with pytest.raises(BackupError):
        retention(FakeStorage(), 'private', datetime.now(timezone.utc), 0)


@pytest.mark.parametrize('name', ['../data', '/etc/passwd', 'folder/../../data', 'folder\\data'])
def test_path_traversal_rejected(name):
    with pytest.raises(BackupError):
        safe_name(name)


def test_bundle_contains_manifest_storage_and_private_config(tmp_path):
    config = tmp_path / 'config'
    config.write_bytes(b'SYNTHETIC_SECRET=not-real')
    output = tmp_path / 'bundle.tar.gz'
    manifest = make_bundle(output, {'config/env': config}, [{'id': 'logos', 'public': True}], [('logos', 'nested/logo.png', b'synthetic-image')])
    with tarfile.open(output, 'r:gz') as archive:
        assert archive.extractfile('config/env').read() == config.read_bytes()
        assert archive.extractfile('storage/objects/logos/nested/logo.png').read() == b'synthetic-image'
        assert json.load(archive.extractfile('manifest.json')) == manifest
        assert all(m.mode == 0o600 for m in archive.getmembers())
    assert manifest['files']['config/env']['bytes'] == len(config.read_bytes())


def test_bundle_rejects_symlink(tmp_path):
    source = tmp_path / 'source'
    source.write_text('synthetic')
    link = tmp_path / 'link'
    link.symlink_to(source)
    with pytest.raises(BackupError):
        make_bundle(tmp_path / 'out.tgz', {'bad': link}, [], [])


def test_snapshot_excludes_backup_bucket_and_walks_storage_folders():
    class StorageFixture:
        def buckets(self):
            return [{'id': 'backups'}, {'id': 'logos'}]
        def list(self, bucket, prefix):
            assert bucket == 'logos'
            return [{'name': 'nested', 'id': None}] if not prefix else [{'name': 'logo.png', 'id': 'file'}]
        def download(self, bucket, name):
            assert (bucket, name) == ('logos', 'nested/logo.png')
            return b'synthetic'
    buckets, objects = storage_snapshot(StorageFixture(), 'backups')
    assert buckets == [{'id': 'logos'}]
    assert objects == [('logos', 'nested/logo.png', b'synthetic')]


def test_storage_rejects_redirect_without_forwarding_credentials(monkeypatch):
    from scripts.backup_offsite import Storage
    class Response:
        status_code = 302
    class Session:
        headers = {}
        def request(self, *args, **kwargs):
            assert kwargs['allow_redirects'] is False
            return Response()
    monkeypatch.setattr('scripts.backup_offsite.requests.Session', Session)
    with pytest.raises(BackupError, match='HTTP 302'):
        Storage('https://synthetic.supabase.co', 'synthetic-token').request('GET', '/bucket')


def test_transport_failure_is_bounded_and_redacted(monkeypatch):
    import requests
    from scripts.backup_offsite import Storage
    calls = []
    class Session:
        headers = {}
        def request(self, *args, **kwargs):
            calls.append(1)
            raise requests.ConnectionError('Authorization: secret-must-not-appear')
    monkeypatch.setattr('scripts.backup_offsite.requests.Session', Session)
    monkeypatch.setattr('scripts.backup_offsite.time.sleep', lambda _: None)
    with pytest.raises(BackupError) as result:
        Storage('https://synthetic.supabase.co', 'synthetic-token').request('GET', '/bucket')
    assert len(calls) == 2
    assert 'secret' not in str(result.value)


def test_encryption_failure_is_closed(tmp_path, monkeypatch):
    import subprocess
    from scripts.backup_offsite import encrypt
    monkeypatch.setattr('scripts.backup_offsite.subprocess.run', lambda *a, **k: subprocess.CompletedProcess([], 1))
    with pytest.raises(BackupError, match='criptografia falhou'):
        encrypt(tmp_path / 'source', tmp_path / 'dest', str(tmp_path), 'A' * 40)


def test_roles_export_never_includes_passwords_or_uri(monkeypatch, tmp_path):
    import subprocess
    from scripts.backup_offsite import export_roles
    def execute(args, **kwargs):
        assert '--no-role-passwords' in args
        assert '--dbname=service=backup' in args
        assert kwargs['env']['PGSERVICEFILE'] == str(tmp_path / 'service')
        kwargs['stdout'].write(b'CREATE ROLE synthetic;')
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr('scripts.backup_offsite.subprocess.run', execute)
    export_roles(tmp_path / 'roles', 'service=backup', tmp_path / 'service')
    assert (tmp_path / 'roles').read_bytes() == b'CREATE ROLE synthetic;'
    with pytest.raises(BackupError):
        export_roles(tmp_path / 'bad', 'postgresql://user:secret@host/db', tmp_path / 'service')
