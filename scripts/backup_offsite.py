"""Copia criptografada do backup, com verificacao remota antes da retencao."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

import requests
from dotenv import dotenv_values

STAMP_RE = re.compile(r"^\d{8}-\d{6}-\d+$")
OBJECT_RE = re.compile(r"^run-(\d{8}-\d{6}-\d+)\.(tar\.gz\.gpg|verified\.json)$")
MAX_BYTES = 48 * 1024 * 1024


class BackupError(RuntimeError):
    """Erro operacional sem payload, URL ou credencial."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(name: str) -> str:
    p = PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or '\\' in name:
        raise BackupError('caminho invalido no Storage')
    return str(p)


class Storage:
    def __init__(self, url: str, token: str):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or not parsed.hostname.endswith('.supabase.co') or not token:
            raise BackupError('configuracao Storage invalida')
        self.url = url.rstrip('/') + '/storage/v1'
        self.session = requests.Session()
        self.session.headers.update({'Authorization': 'Bearer ' + token, 'apikey': token})

    def request(self, method: str, path: str, **kwargs):
        for attempt in range(2):
            try:
                r = self.session.request(method, self.url + path, timeout=(10, 90), allow_redirects=False, **kwargs)
            except requests.RequestException:
                if attempt == 0:
                    time.sleep(1)
                    continue
                raise BackupError('falha de transporte Storage') from None
            if r.status_code >= 500 or r.status_code == 429:
                if attempt == 0:
                    time.sleep(1)
                    continue
            if not 200 <= r.status_code < 300:
                raise BackupError('Storage HTTP ' + str(r.status_code))
            return r
        raise BackupError('Storage indisponivel')

    def bucket(self, bucket: str):
        return self.request('GET', '/bucket/' + quote(bucket, safe='')).json()

    def buckets(self):
        return self.request('GET', '/bucket').json()

    def list(self, bucket: str, prefix: str = ''):
        result = []
        offset = 0
        while True:
            page = self.request('POST', '/object/list/' + quote(bucket, safe=''), json={
                'prefix': prefix, 'limit': 100, 'offset': offset,
                'sortBy': {'column': 'name', 'order': 'asc'},
            }).json()
            if not isinstance(page, list):
                raise BackupError('listagem Storage invalida')
            result.extend(page)
            if len(page) < 100:
                return result
            offset += len(page)

    def download(self, bucket: str, name: str) -> bytes:
        r = self.request('GET', '/object/' + quote(bucket, safe='') + '/' + quote(safe_name(name), safe='/'), stream=True)
        chunks, size = [], 0
        try:
            for part in r.iter_content(1024 * 1024):
                size += len(part)
                if size > MAX_BYTES:
                    raise BackupError('objeto excede limite de backup')
                chunks.append(part)
        except requests.RequestException:
            raise BackupError('download Storage interrompido') from None
        finally:
            r.close()
        return b''.join(chunks)

    def upload(self, bucket: str, name: str, data: bytes, mime: str):
        if len(data) > MAX_BYTES:
            raise BackupError('pacote excede limite de backup')
        try:
            self.request('POST', '/object/' + quote(bucket, safe='') + '/' + quote(safe_name(name), safe='/'),
                         data=data, headers={'Content-Type': mime, 'x-upsert': 'false'})
        except BackupError:
            # Timeout pode acontecer depois de o servidor persistir o objeto.
            # Aceitar somente se o conteudo remoto for exatamente o esperado.
            if sha(self.download(bucket, name)) != sha(data):
                raise BackupError('upload nao confirmado') from None

    def remove(self, bucket: str, names: list[str]):
        if names:
            self.request('DELETE', '/object/' + quote(bucket, safe=''), json={'prefixes': names})


def storage_snapshot(api, backup_bucket: str):
    buckets = [b for b in api.buckets() if b['id'] != backup_bucket]
    objects = []
    downloaded_bytes = 0
    def walk(bucket: str, prefix: str = ''):
        nonlocal downloaded_bytes
        for item in api.list(bucket, prefix):
            name = safe_name((prefix + '/' if prefix else '') + item['name'])
            if item.get('id') is None:
                walk(bucket, name)
            else:
                data = api.download(bucket, name)
                downloaded_bytes += len(data)
                if downloaded_bytes > MAX_BYTES:
                    raise BackupError('Storage excede limite de backup')
                objects.append((bucket, name, data))
    for b in buckets:
        walk(b['id'])
    return buckets, objects


def make_bundle(path: Path, files: dict[str, Path], buckets, objects):
    manifest = {'version': 1, 'created_at': datetime.now(timezone.utc).isoformat(), 'files': {}}
    total = 0
    with tarfile.open(path, 'w:gz') as archive:
        def add(name, data):
            nonlocal total
            name = safe_name(name)
            total += len(data)
            if total > MAX_BYTES:
                raise BackupError('dados excedem limite de backup')
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o600
            archive.addfile(info, io.BytesIO(data))
            manifest['files'][name] = {'bytes': len(data), 'sha256': sha(data)}
        for name, source in files.items():
            if source.is_symlink() or not source.is_file() or source.stat().st_size > MAX_BYTES:
                raise BackupError('arquivo obrigatorio ausente ou invalido')
            add(name, source.read_bytes())
        add('storage/buckets.json', json.dumps(buckets, sort_keys=True).encode())
        for bucket, name, data in objects:
            add('storage/objects/' + safe_name(bucket) + '/' + safe_name(name), data)
        data = json.dumps(manifest, sort_keys=True).encode()
        info = tarfile.TarInfo('manifest.json')
        info.size, info.mode = len(data), 0o600
        archive.addfile(info, io.BytesIO(data))
    return manifest


def export_roles(output: Path, service: str, service_file: Path):
    if not re.fullmatch(r'service=[A-Za-z0-9_-]+', service):
        raise BackupError('roles exigem conexao por servico libpq')
    env = dict(os.environ, PGSERVICEFILE=str(service_file), PGCONNECT_TIMEOUT='15')
    try:
        with output.open('wb') as target:
            result = subprocess.run(['pg_dumpall', '--roles-only', '--no-role-passwords', '--dbname=' + service],
                                    env=env, stdout=target, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError('exportacao de roles indisponivel') from None
    if result.returncode or output.stat().st_size == 0:
        raise BackupError('exportacao de roles falhou')


def encrypt(source: Path, output: Path, keyring: str, recipient: str):
    if not re.fullmatch(r'[0-9A-F]{40,64}', recipient):
        raise BackupError('fingerprint de recuperacao invalido')
    try:
        r = subprocess.run(['gpg', '--homedir', keyring, '--batch', '--yes', '--trust-model', 'always',
                            '--recipient', recipient, '--output', str(output), '--encrypt', str(source)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError('criptografia indisponivel') from None
    if r.returncode or not output.is_file() or output.stat().st_size == 0:
        raise BackupError('criptografia falhou')


def retention(api, bucket: str, now: datetime, keep_days: int):
    if keep_days < 2:
        raise BackupError('retencao deve preservar pelo menos dois dias')
    entries = {o['name'] for o in api.list(bucket, 'daily') if o.get('id')}
    committed = sorted(n.removesuffix('.verified.json') for n in entries
                       if OBJECT_RE.fullmatch(n) and n.endswith('.verified.json')
                       and n.removesuffix('.verified.json') + '.tar.gz.gpg' in entries)
    cutoff = now - timedelta(days=keep_days)
    expired = []
    # Nunca eliminar as duas copias mais recentes, mesmo se estiverem antigas.
    for stem in committed[:-2]:
        stamp = stem.removeprefix('run-')
        created = datetime.strptime(stamp[:15], '%Y%m%d-%H%M%S').replace(tzinfo=timezone.utc)
        if created < cutoff:
            expired.extend(['daily/' + stem + '.verified.json', 'daily/' + stem + '.tar.gz.gpg'])
    api.remove(bucket, expired)
    return len(expired) // 2


def publish(api, bucket: str, stamp: str, encrypted: Path, manifest, keep_days: int, state_file: Path):
    if not STAMP_RE.fullmatch(stamp) or keep_days < 2:
        raise BackupError('identificacao ou retencao invalida')
    if api.bucket(bucket).get('public') is not False:
        raise BackupError('bucket de backup precisa ser privado')
    data = encrypted.read_bytes()
    key = 'daily/run-' + stamp + '.tar.gz.gpg'
    api.upload(bucket, key, data, 'application/octet-stream')
    if sha(api.download(bucket, key)) != sha(data):
        raise BackupError('hash remoto divergente')
    verified = {'version': 1, 'created_at': datetime.now(timezone.utc).isoformat(), 'object': key,
                'sha256': sha(data), 'bytes': len(data), 'file_count': len(manifest['files'])}
    marker = json.dumps(verified, sort_keys=True).encode()
    marker_key = 'daily/run-' + stamp + '.verified.json'
    api.upload(bucket, marker_key, marker, 'application/json')
    if api.download(bucket, marker_key) != marker:
        raise BackupError('confirmacao remota divergente')
    # Retencao somente apos criptografia, upload e readback completos.
    removed = retention(api, bucket, datetime.now(timezone.utc), keep_days)
    temp = state_file.with_suffix('.tmp')
    temp.write_text(json.dumps(verified, sort_keys=True))
    temp.chmod(0o600)
    temp.replace(state_file)
    return {'verified': True, 'encrypted_bytes': len(data), 'file_count': len(manifest['files']), 'expired_copies_removed': removed}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sqlite', required=True, type=Path)
    parser.add_argument('--postgres', required=True, type=Path)
    parser.add_argument('--stamp', required=True)
    parser.add_argument('--env-file', default='/opt/fluxbot/.env', type=Path)
    parser.add_argument('--backup-env', default='/opt/fluxbot/.env.backup', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = dotenv_values(args.backup_env)
        env = dotenv_values(args.env_file)
        api = Storage(env.get('SUPABASE_URL', ''), env.get('SUPABASE_SERVICE_ROLE_KEY', ''))
        bucket = config.get('OFFSITE_BUCKET', 'fluxboard-backups')
        if api.bucket(bucket).get('public') is not False:
            raise BackupError('bucket de backup precisa ser privado')
        root = args.env_file.parent
        files = {'database/medicos.db.gz': args.sqlite, 'database/fluxboard.dump': args.postgres,
                 'config/fluxbot.env': args.env_file, 'config/backup.env': args.backup_env,
                 'config/pg_service.conf': root / '.pg_service.conf',
                 'config/fluxbot.service': Path('/etc/systemd/system/fluxbot.service'),
                 'config/fluxbot-monitor.cron': Path('/etc/cron.d/fluxbot-monitor'),
                 'code/requirements.txt': root / 'requirements.txt'}
        for folder in ['bot', 'db', 'scripts']:
            for source in (root / folder).rglob('*'):
                if source.is_file() and source.suffix in ('.py', '.sh') and '__pycache__' not in source.parts:
                    files['code/' + str(source.relative_to(root))] = source
        buckets, objects = storage_snapshot(api, bucket)
        with tempfile.TemporaryDirectory(prefix='.offsite-', dir=args.postgres.parent) as directory:
            roles = Path(directory) / 'roles.sql'
            export_roles(roles, config.get('FLUXBOARD_PG_URL', ''), root / '.pg_service.conf')
            files['database/roles.sql'] = roles
            package = Path(directory) / 'backup.tar.gz'
            manifest = make_bundle(package, files, buckets, objects)
            encrypted = Path(directory) / 'backup.tar.gz.gpg'
            encrypt(package, encrypted, config.get('OFFSITE_KEYRING', ''), config.get('OFFSITE_RECIPIENT', ''))
            result = publish(api, bucket, args.stamp, encrypted, manifest, int(config.get('OFFSITE_KEEP_DAYS', '14')),
                             args.postgres.parent / 'offsite-last-success.json')
        print('[offsite] ' + json.dumps(result, sort_keys=True))
        return 0
    except Exception as error:
        # Excecoes de bibliotecas podem incluir Authorization, URL, dados ou caminhos privados.
        print('[offsite] FALHA: ' + (str(error) if isinstance(error, BackupError) else type(error).__name__))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
