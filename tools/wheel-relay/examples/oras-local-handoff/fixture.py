import base64, csv, hashlib, io, pathlib, zipfile

def wheel(name, requires=''):
    dist=name.replace('-','_')
    meta=f'{dist}-1.0.dist-info'
    files={
      f'{dist}/__init__.py': b'',
      f'{meta}/METADATA': f'Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n{requires}\n'.encode(),
      f'{meta}/WHEEL': b'Wheel-Version: 1.0\nGenerator: synthetic-demo\nRoot-Is-Purelib: true\nTag: py3-none-any\n',
    }
    buffer=io.StringIO()
    records=csv.writer(buffer,lineterminator='\n')
    for path, data in files.items():
      digest=base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
      records.writerow((path,'sha256='+digest,len(data)))
    records.writerow((f'{meta}/RECORD','',''))
    files[f'{meta}/RECORD']=buffer.getvalue().encode()
    out=pathlib.Path('wheelhouse')/f'{dist}-1.0-py3-none-any.whl'
    with zipfile.ZipFile(out,'x') as z:
      for path,data in files.items(): z.writestr(zipfile.ZipInfo(path),data)
    return f'{name}==1.0 --hash=sha256:{hashlib.sha256(out.read_bytes()).hexdigest()}\n'

pathlib.Path('wheelhouse').mkdir()
root=wheel('example-relay-root', 'Requires-Dist: example-relay-leaf == 1.0 ; python_version >= "3.11"\n')
leaf=wheel('example-relay-leaf')
pathlib.Path('complete.requirements').write_text(root+leaf,encoding='utf-8')
pathlib.Path('incomplete.requirements').write_text(root,encoding='utf-8')
