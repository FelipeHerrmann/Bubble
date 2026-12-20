# Empacotamento do Bubble para Windows com PyInstaller:  pyinstaller packaging/bubble.spec
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [("../static", "static"), ("../dicts", "dicts")], [], ["sync"]
for pkg in ("webview", "enchant", "clr_loader", "pythonnet"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass

a = Analysis(["../desktop.py"], pathex=[".."], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["gunicorn", "tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Bubble", icon="../static/icon.ico",
          console=False, version=None)
coll = COLLECT(exe, a.binaries, a.datas, name="Bubble")
