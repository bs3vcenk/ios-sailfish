#!/usr/bin/env python3
"""Stage SSH and Sileo for the phone: the Procursus "rootless" distribution (everything under
/var/jb, nothing in the system tree is replaced), OpenSSH and Sileo from the same repository.

    tools/jb/stage.py OUT [--key PUBLIC_KEY] [--launchd PHONE_LAUNCHD_PLIST]

Nothing downloaded is kept in the repository. In OUT afterwards:

  dl/             bootstrap, package index and packages, each checked: the bootstrap and the
                  index against Procursus' signing key (gpg), the packages against the index
  slim.install    archive for the kernel's boot-time installer (tools/mkinstall.py format,
                  mkboot INSTALL=...): sshd, a shell, tar and a few tools with their libraries,
                  as plain files under /var/jb (the installer makes no links), rc.sailfish,
                  the public key as root's authorized_keys, and with --launchd the phone's
                  launchd.plist with the job com.sailfish.jb added (the plist as it was goes to
                  /System/Library/xpc/launchd-pre-jb.plist)
  push/           what tools/jb/install.sh sends over SSH: the bootstrap tar, the packages,
                  setup.sh, rc.sailfish

The order on the phone: boot once with slim.install, boot again (launchd then runs
/var/jb/etc/rc.sailfish, which starts sshd), then tools/jb/install.sh.
"""
import argparse
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from mkinstall import entry  # noqa: E402

MIRROR = 'https://apt.procurs.us'
SUITE = 'dists/iphoneos-arm64-rootless/1800'
BOOTSTRAP = 'bootstraps/1800/bootstrap-iphoneos-arm64.tar.zst'
KEYRING = 'https://raw.githubusercontent.com/ProcursusTeam/Procursus/main/build_misc/keyrings/procursus/memo.gpg'
FINGERPRINT = 'C59F3798A305ADD7E7E6C7256430292CF9551B0E'
PACKAGES = {  # name: version
    'openssh': '1:0',
    'openssh-server': '9.7p1-1',
    'openssh-client': '9.7p1-1',
    'openssh-sftp-server': '9.7p1-1',
    'org.coolstar.sileo': '2.5.1',
}
# the first stage: enough to log in and unpack the rest
SLIM = ['usr/sbin/sshd', 'usr/bin/ssh-keygen', 'usr/bin/dash', 'usr/bin/tar', 'usr/sbin/pwd_mkdb',
        'usr/sbin/sysctl'] + ['usr/bin/' + n for n in (
            'ls cat mv rm mkdir chmod chown cp ln id env sleep kill uname du').split()]
SLIM_COPIES = {'usr/bin/sh': 'usr/bin/dash', 'bin/sh': 'usr/bin/dash', 'bin/tar': 'usr/bin/tar'}
SLIM_DIRS = [('', 0o755), ('bin', 0o755), ('usr', 0o755), ('usr/bin', 0o755), ('usr/sbin', 0o755),
             ('usr/lib', 0o755), ('etc', 0o755), ('etc/ssh', 0o755), ('var', 0o755), ('var/empty', 0o755),
             ('var/run', 0o755), ('var/root', 0o750), ('var/root/.ssh', 0o700), ('tmp', 0o777)]
JOB = {
    'Label': 'com.sailfish.jb',
    'ProgramArguments': ['/var/jb/usr/bin/sh', '/var/jb/etc/rc.sailfish'],
    'RunAtLoad': True,
    'UserName': 'root',
    'AbandonProcessGroup': True,
    'ProcessType': 'Interactive',  # or it waits out the whole boot behind everything else
    'StandardOutPath': '/private/var/log/sailfish-jb.log',
    'StandardErrorPath': '/private/var/log/sailfish-jb.log',
}
SLIM_SSHD_CONFIG = b"""# first stage (tools/jb/stage.py); the openssh-server package brings its own
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
# as in the package's file: Procursus' sshd has no user to drop to before the login
UsePrivilegeSeparation no
AuthorizedKeysFile .ssh/authorized_keys
"""


def run(*a, **k):
    return subprocess.run(a, check=True, **k)


def fetch(url, path):
    if not os.path.exists(path):
        run('curl', '-fsSL', '-o', path + '.part', url)
        os.rename(path + '.part', path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def gpg_verify(home, *files):
    r = subprocess.run(['gpg', '--homedir', home, '--status-fd', '1', '--verify', *files],
                       capture_output=True, text=True)
    if r.returncode or f'VALIDSIG {FINGERPRINT}' not in r.stdout:
        sys.exit(f'signature check failed: {files[-1]}\n{r.stderr}')


def download(out):
    dl = os.path.join(out, 'dl')
    os.makedirs(dl, exist_ok=True)
    j = lambda n: os.path.join(dl, n)  # noqa: E731
    fetch(f'{MIRROR}/{BOOTSTRAP}', j('bootstrap.tar.zst'))
    fetch(f'{MIRROR}/{BOOTSTRAP}.asc', j('bootstrap.tar.zst.asc'))
    fetch(f'{MIRROR}/{SUITE}/InRelease', j('InRelease'))
    fetch(f'{MIRROR}/{SUITE}/main/binary-iphoneos-arm64/Packages.zst', j('Packages.zst'))
    fetch(KEYRING, j('memo.gpg'))
    home = os.path.join(out, 'gnupg')
    os.makedirs(home, mode=0o700, exist_ok=True)
    run('gpg', '--homedir', home, '--quiet', '--import', j('memo.gpg'), capture_output=True)
    gpg_verify(home, j('bootstrap.tar.zst.asc'), j('bootstrap.tar.zst'))
    gpg_verify(home, j('InRelease'))
    listed = re.findall(r'^ ([0-9a-f]{64}) +\d+ main/binary-iphoneos-arm64/Packages\.zst$',
                        open(j('InRelease')).read(), re.M)
    if sha256(j('Packages.zst')) not in listed:
        sys.exit('Packages.zst is not the one InRelease lists')
    run('zstd', '-dqf', j('Packages.zst'), '-o', j('Packages'))
    run('zstd', '-dqf', j('bootstrap.tar.zst'), '-o', j('bootstrap.tar'))
    debs = []
    for blk in open(j('Packages')).read().split('\n\n'):
        d = dict(re.findall(r'^([A-Za-z0-9-]+): (.*)$', blk, re.M))
        if 'Package' not in d or PACKAGES.get(d['Package']) != d.get('Version'):
            continue
        name = os.path.basename(d['Filename'])
        if d['Package'] == 'openssh' and '9.7p1-1' not in name:
            continue
        fetch(f'{MIRROR}/{d["Filename"]}', j(name))
        if sha256(j(name)) != d['SHA256']:
            sys.exit(f'{name}: not the SHA-256 of the index')
        debs.append(j(name))
    if len(debs) != len(PACKAGES):
        sys.exit(f'found {len(debs)} of {len(PACKAGES)} packages in the index')
    print(f'downloads: bootstrap and index signed by {FINGERPRINT[-16:]}, {len(debs)} packages match the index')
    return j('bootstrap.tar'), debs


def unpack(out, tar, debs):
    """The bootstrap and the two OpenSSH packages as trees on this computer, to read from."""
    tree = os.path.join(out, 'tree')
    shutil.rmtree(tree, ignore_errors=True)
    os.makedirs(tree)
    run('tar', '-xf', tar, '-C', tree)
    for deb in debs:
        if not re.search(r'/openssh-(server|client)_', deb):
            continue
        tmp = os.path.join(out, 'tmp-deb')
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        run('ar', 'x', deb, cwd=tmp)
        data = [n for n in os.listdir(tmp) if n.startswith('data.tar')][0]
        p = subprocess.Popen(['zstd', '-dc', data], cwd=tmp, stdout=subprocess.PIPE)
        run('tar', '-xf', '-', '-C', tree, stdin=p.stdout)
        p.wait()
        shutil.rmtree(tmp)
    return os.path.join(tree, 'var/jb')


def needed(path):
    """@rpath libraries a Mach-O file asks for (the prefix's own; the rest is in the shared cache)."""
    out = subprocess.run(['otool', '-L', path], capture_output=True, text=True).stdout
    return re.findall(r'^\s+@rpath/(\S+)', out, re.M)


def slim(out, jb, key, launchd):
    files = {}  # path under /var/jb -> (source, mode)
    todo = list(SLIM)
    while todo:
        rel = todo.pop()
        if rel in files:
            continue
        src = os.path.realpath(os.path.join(jb, rel))
        if not os.path.isfile(src):
            sys.exit(f'first stage: no {rel} in the bootstrap')
        files[rel] = (src, 0o755)
        todo += ['usr/lib/' + n for n in needed(src)]
    for rel, of in SLIM_COPIES.items():
        files[rel] = files[of]
    ents = [entry(2, mode, os.path.join('/private/var/jb', d).rstrip('/')) for d, mode in SLIM_DIRS]
    for rel in sorted(files):
        src, mode = files[rel]
        ents.append(entry(1, mode, '/private/var/jb/' + rel, data=open(src, 'rb').read()))
    passwd = open(os.path.join(jb, 'etc/master.passwd')).read()
    # root logs in with the first stage's only shell until the bootstrap's own files replace these
    passwd = re.sub(r'^(root:.*:)[^:\n]+$', r'\1/var/jb/usr/bin/sh', passwd, flags=re.M)
    small = [('etc/master.passwd', passwd.encode(), 0o600),
             ('etc/group', open(os.path.join(jb, 'etc/group'), 'rb').read(), 0o644),
             ('etc/ssh/sshd_config', SLIM_SSHD_CONFIG, 0o644),
             ('etc/rc.sailfish', open(os.path.join(HERE, 'rc.sailfish'), 'rb').read(), 0o755),
             ('var/root/.ssh/authorized_keys', open(key, 'rb').read(), 0o600)]
    for rel, data, mode in small:
        ents.append(entry(1, mode, '/private/var/jb/' + rel, data=data))
    if launchd:
        raw = open(launchd, 'rb').read()
        plist = plistlib.loads(raw)
        jobs = plist['LaunchDaemons']
        jobs['/System/Library/LaunchDaemons/com.sailfish.jb.plist'] = JOB
        new = plistlib.dumps(plist, fmt=plistlib.FMT_BINARY)
        ents.append(entry(1, 0o644, '/System/Library/xpc/launchd-pre-jb.plist', data=raw))
        ents.append(entry(1, 0o644, '/System/Library/xpc/launchd.plist', data=new))
        open(os.path.join(out, 'launchd.plist'), 'wb').write(new)
    import struct
    blob = b'SFINST01' + struct.pack('<II', len(ents), 0) + b''.join(ents)
    path = os.path.join(out, 'slim.install')
    open(path, 'wb').write(blob)
    print(f'{path}: {len(ents)} entries, {len(blob) / 1e6:.1f} MB'
          + ('' if launchd else ' (no launchd.plist: give --launchd to add the job)'))


def push(out, tar, debs, key):
    d = os.path.join(out, 'push')
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, 'debs'))
    os.link(tar, os.path.join(d, 'bootstrap.tar'))
    for deb in debs:
        shutil.copy(deb, os.path.join(d, 'debs'))
    for n in ('setup.sh', 'rc.sailfish'):
        shutil.copy(os.path.join(HERE, n), d)
    shutil.copy(key, os.path.join(d, 'authorized_keys'))
    # owners and modes of the bootstrap come from the tar itself, on the phone; this is only a count
    with tarfile.open(tar) as t:
        n = sum(1 for _ in t)
    print(f'{d}: bootstrap.tar ({n} entries), {len(debs)} packages, setup.sh')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--key', help='public key that may log in (default: ~/.ssh/id_ed25519.pub, then id_rsa.pub)')
    ap.add_argument('--launchd', help="the phone's /System/Library/xpc/launchd.plist (tools/hfsread.py --cp)")
    a = ap.parse_args()
    key = a.key
    if not key:
        for n in ('id_ed25519.pub', 'id_rsa.pub'):
            p = os.path.expanduser('~/.ssh/' + n)
            if os.path.exists(p):
                key = p
                break
    if not key or not os.path.exists(key):
        sys.exit('no public key: give --key')
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    tar, debs = download(a.out)
    jb = unpack(a.out, tar, debs)
    slim(a.out, jb, key, a.launchd)
    push(a.out, tar, debs, key)


if __name__ == '__main__':
    main()
