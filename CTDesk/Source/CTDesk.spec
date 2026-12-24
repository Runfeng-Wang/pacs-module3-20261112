# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules,copy_metadata
base=Path(SPECPATH)
data=[(str(base/name),name) for name in ('demo','interop','protocols')]
data.extend((str(base/name),'.') for name in ('trusted.json','profiles.json','style.qss'))
for name in ('pylibjpeg','pylibjpeg-libjpeg','pylibjpeg-openjpeg','pyjpegls','jsonschema','referencing','jsonschema-specifications'):
    data += copy_metadata(name)
hidden=['_libjpeg','_openjpeg','jpeg_ls','jpeg_ls.CharLS','libjpeg','libjpeg.utils','openjpeg','openjpeg.utils']
for pkg in ('pydicom.pixels','pydicom.pixel_data_handlers','pylibjpeg','libjpeg','openjpeg','jpeg_ls'):
    hidden+=collect_submodules(pkg,filter=lambda n:'.tests' not in n)
a=Analysis([str(base/'app.py')],pathex=[str(base)],binaries=[],datas=data,hiddenimports=hidden,
           hookspath=[],hooksconfig={},runtime_hooks=[],
           excludes=['profiles.hub.signer','profiles.ctws.sign','pytest','tkinter'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='CTDesk',debug=False,strip=False,upx=False,console=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='CTDesk')
