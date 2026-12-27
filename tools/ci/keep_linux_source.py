#!/usr/bin/env python3
"""Copy the archive of OpenXTalk Lite's Linux source without its compiled output.

    keep_linux_source.py IN.tar.gz REPORT > OUT.tar

Every file that is kept is kept unchanged. Left out: the folders the
compiler wrote, git's own folders, and the build tools GENTLE and REFLEX
as programs, which may not be redistributed (their source stays, as in
LiveCode's own repository). The owner names are not kept.
"""
import collections, io, re, sys, tarfile

OUTPUT = ('livecode/build-linux-x86_64/', 'livecode/linux-x86_64-bin/',
          'livecode/thirdparty/musl-cross-make/build/')
# Assembled from compiled files, but may hold scripts of his: only programs go
ASSEMBLED = ('livecode/portable-distribution/', 'livecode/standalone-clean-intel-x64-output/')
TOOL = re.compile(r'^(?:gentle|reflex)(?:[-_.].*)?$')

source, report = sys.argv[1], open(sys.argv[2], 'w', encoding='utf-8', errors='surrogateescape')
kept, left = collections.Counter(), collections.Counter()
gone, broken, scripts, folders = set(), [], [], collections.defaultdict(lambda: [0, 0])


def drop(why, m):
    left[why] += 1
    left[why + ' (bytes)'] += m.size
    gone.add(m.name)


with tarfile.open(source, 'r|gz', bufsize=1 << 20) as tar, \
        tarfile.open(fileobj=sys.stdout.buffer, mode='w|', format=tarfile.PAX_FORMAT, bufsize=1 << 20) as out:
    for m in tar:
        name = m.name + ('/' if m.isdir() else '')
        if name.startswith(OUTPUT):
            drop('compiled output', m)
            continue
        if '.git' in m.name.split('/'):
            drop('git folders', m)
            continue
        data = None
        if m.isfile():
            f = tar.extractfile(m)
            base = m.name.rsplit('/', 1)[-1]
            if m.name.startswith(ASSEMBLED) or TOOL.match(base):
                data = f.read()
                if data[:4] == b'\x7fELF':
                    drop('GENTLE and REFLEX programs' if TOOL.match(base) else 'compiled output', m)
                    continue
                if m.name.startswith(ASSEMBLED):
                    scripts.append('%d %s' % (m.size, m.name))
                f = io.BytesIO(data)
        elif m.islnk() and m.linkname in gone:
            broken.append(m.name + ' -> ' + m.linkname)
            continue
        m.uid = m.gid = 0
        m.uname = m.gname = ''
        m.pax_headers = {k: v for k, v in m.pax_headers.items() if k not in ('uname', 'gname', 'uid', 'gid')}
        out.addfile(m, f if m.isfile() else None)
        kept['files' if m.isfile() else 'others'] += 1
        kept['bytes'] += m.size
        parts = m.name.split('/')
        for depth in range(1, 5 if m.name.startswith('livecode/thirdparty/') else 3):
            if len(parts) > depth:
                f = folders['/'.join(parts[:depth])]
                f[0] += 1
                f[1] += m.size
        if len(parts) == 2 and not m.isdir():
            folders['/'.join(parts)] = [1, m.size]

print('kept', dict(kept), file=report)
print('left out', dict(left), file=report)
print('== hard links to something left out (%d)' % len(broken), *broken[:50], sep='\n', file=report)
print('== kept from the assembled folders (%d)' % len(scripts), *scripts[:200], sep='\n', file=report)
print('== kept, by folder', file=report)
for k, v in sorted(folders.items()):
    print('%7d %13d %s' % (v[0], v[1], k), file=report)
