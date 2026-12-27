#!/usr/bin/env python3
"""Read a source archive as a stream and report on what is in it.

Nothing is unpacked to disk and nothing in it is run. For every file: its
size, date and git blob id (so that it can be compared with a git tree).
Reported by path and kind only, never with the text itself: things that
look like keys, passwords or private files.
"""
import base64, collections, gzip, hashlib, io, re, sys, tarfile

archive, runtime_sums = sys.argv[1], sys.argv[2]
runtime = {}
for line in open(runtime_sums):
    digest, path = line.split()
    runtime[digest] = path

SECRETS = [
    ('private key', re.compile(rb'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----'), b'PRIVATE KEY'),
    ('github token', re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})'), b'gh'),
    ('aws key', re.compile(rb'\bAKIA[0-9A-Z]{16}\b'), b'AKIA'),
    ('google key', re.compile(rb'\bAIza[0-9A-Za-z_\-]{35}\b'), b'AIza'),
    ('slack token', re.compile(rb'\bxox[baprs]-[0-9A-Za-z\-]{20,}'), b'xox'),
    ('address with a password', re.compile(rb'https?://[A-Za-z0-9._%\-]{2,64}:[^@\s/"\'<>${}]{6,80}@[a-z0-9.\-]+\.[a-z]{2,}'), b'@'),
]
NAMES = re.compile(
    r'(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.mozilla|\.thunderbird|\.config|\.local|\.cache)(?:/|$)'
    r'|(?:^|/)(?:\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.env|\.bash_history|\.zsh_history|\.python_history|\.viminfo|\.lesshst|id_rsa|id_ed25519|id_dsa|id_ecdsa|Login Data|Cookies|key[34]\.db|logins\.json)$'
    r'|\.(?:p12|pfx|jks|keystore|kdbx|mobileprovision|ppk|ovpn|eml|mbox|pst)$', re.I)

folders = collections.defaultdict(lambda: [0, 0])
kinds = collections.defaultdict(lambda: [0, 0])
listing = io.StringIO()
hits, names, found, versions, licences, odd, biggest = [], [], [], [], [], [], []
count = total = links = 0
keep = {}
with tarfile.open(archive, 'r|gz', bufsize=1 << 20) as tar:
    for m in tar:
        p = m.name
        if p.startswith('/') or '..' in p.split('/'):
            odd.append(p)
        if NAMES.search(p):
            names.append(p)
        if not m.isfile():
            if not m.isdir():
                links += 1
                kind = 'l' if m.issym() or m.islnk() else '?'
                listing.write('%s\t-\t0\t%d\t%s\t%s\n' % (kind, int(m.mtime), p, m.linkname))
            continue
        count += 1
        total += m.size
        parts = p.split('/')
        for depth in (1, 2, 3):
            if len(parts) > depth:
                f = folders['/'.join(parts[:depth])]
                f[0] += 1
                f[1] += m.size
        ext = parts[-1].rsplit('.', 1)[-1].lower() if '.' in parts[-1] else '(none)'
        kinds[ext][0] += 1
        kinds[ext][1] += m.size
        blob = hashlib.sha1(b'blob %d\0' % m.size)
        sha = hashlib.sha256()
        f = tar.extractfile(m)
        tail = head = b''
        seen = set()
        while True:
            chunk = f.read(8 << 20)
            if not chunk:
                break
            blob.update(chunk)
            sha.update(chunk)
            if not head:
                head = chunk[:65536]
            data = tail + chunk
            for name, rx, quick in SECRETS:
                if name not in seen and quick in data and rx.search(data):
                    seen.add(name)
                    hits.append('%s\t%d\t%s' % (name, m.size, p))
            if head[:4] == b'\x7fELF' and 'v' not in seen and b'9.7.1-OXT' in data:
                seen.add('v')
                versions.append('%d\t%s' % (m.size, p))
            tail = data[-256:]
        if sha.hexdigest() in runtime:
            found.append('%s\t= %s' % (p, runtime[sha.hexdigest()]))
        biggest.append((m.size, p))
        if len(biggest) > 4000:
            biggest = sorted(biggest, reverse=True)[:80]
        if '/thirdparty/' not in p and re.search(r'(?i)(?:^|/)(?:licen[cs]e|copying|notice|eula|copyright)[^/]*$', p):
            licences.append('%d\t%s' % (m.size, p))
        if (len(parts) <= 2 and parts[-1] in ('version', 'README.md', '.gitmodules', 'config.gypi')) or p.endswith(('.git/config', '.git/HEAD')):
            keep[p] = head[:3000]
        listing.write('f\t%s\t%d\t%d\t%s\n' % (blob.hexdigest()[:16], m.size, int(m.mtime), p))


def section(title, rows, limit=400):
    print('== %s (%d)' % (title, len(rows)))
    for r in rows[:limit]:
        print(r)


print('files %d, bytes %d, links and others %d' % (count, total, links))
section('folders over 5 MB', ['%7d %14d %s' % (v[0], v[1], k) for k, v in sorted(folders.items()) if v[1] > 5e6])
section('kinds', ['%7d %14d %s' % (v[0], v[1], k) for k, v in sorted(kinds.items(), key=lambda x: -x[1][1])], 70)
section('biggest', ['%14d %s' % x for x in sorted(biggest, reverse=True)[:80]])
section('the same bytes as a file of the old runtime', found)
section('programs that say 9.7.1-OXT', versions)
section('possible secrets', hits)
section('private-looking names', names)
section('odd paths', odd)
section('licence files outside thirdparty', licences)
for p, head in keep.items():
    if p.endswith('.git/config'):
        head = re.sub(rb'(?im)^(\s*(?:email|name|token|password|helper)\s*=).*$', rb'\1 (not shown)', head)
        head = re.sub(rb'//[^/@\s]*@', b'//(not shown)@', head)
    print('== %s' % p)
    print(head.decode('utf-8', 'replace'))
packed = base64.b64encode(gzip.compress(listing.getvalue().encode('utf-8', 'surrogateescape'), 9)).decode()
print('== listing, gzip and base64, %d characters' % len(packed))
for i in range(0, len(packed), 4000):
    print('L|' + packed[i:i + 4000])
print('== end')
