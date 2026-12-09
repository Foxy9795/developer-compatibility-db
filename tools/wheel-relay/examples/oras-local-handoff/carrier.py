import io, pathlib, sys, tarfile
phase, path, case = sys.argv[1:]
target = pathlib.Path(path)
names = ['lock.json','manifest.json','target.json','wheels/example_relay_root-1.0-py3-none-any.whl']
if case=='complete':
    names.append('wheels/example_relay_leaf-1.0-py3-none-any.whl')
if phase=='pack':
    with tarfile.open(case+'.bundle.tar','x') as tar:
        for name in names:
            data=(target/name).read_bytes()
            member=tarfile.TarInfo(name)
            member.size=len(data)
            member.mode=0o644
            tar.addfile(member,io.BytesIO(data))
else:
    with tarfile.open(case+'.received.tar','r') as tar:
        entries=tar.getmembers()
        if [m.name for m in entries]!=names or any(not m.isfile() or m.size>1024*1024 for m in entries):
            raise SystemExit('Wrong synthetic archive members')
        target.mkdir()
        (target/'wheels').mkdir()
        for m in entries:
            data=tar.extractfile(m).read()
            if data!=(pathlib.Path(case+'.bundle.zip')/m.name).read_bytes():
                raise SystemExit('Bundle member differs')
            with (target/m.name).open('xb') as f:
                f.write(data)
