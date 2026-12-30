"""Bubble — app de notas com grafo. Backend Flask com login e notas por usuário."""
import functools
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import unicodedata
from functools import wraps

from flask import Flask, abort, jsonify, request, send_file, send_from_directory, session
from sqlalchemy import (Column, ForeignKey, Integer, MetaData, String, Table, Text,
                        BigInteger, create_engine, delete, insert, select, update)
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import atualizar
import conector

BASE = os.path.dirname(os.path.abspath(__file__))
# No app empacotado (PyInstaller) os arquivos do app ficam numa pasta temporária própria.
RES = getattr(sys, "_MEIPASS", BASE)
STATIC = os.path.join(RES, "static")
FILES = os.environ.get("BOLHAS_FILES") or os.path.join(BASE, "files")


def db_url():
    url = os.environ.get("DATABASE_URL", "sqlite:///" + os.path.join(BASE, "bolhas.db"))
    # Render/Heroku entregam "postgres://"; o SQLAlchemy quer o driver explícito.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    # Supabase exige SSL.
    if "supabase" in url and "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


engine = create_engine(db_url(), pool_pre_ping=True, pool_size=3, max_overflow=2, pool_recycle=300, future=True)
meta = MetaData()
users = Table(
    "users", meta,
    Column("id", Integer, primary_key=True),
    Column("email", String(255), unique=True, nullable=False),
    Column("pw_hash", String(255), nullable=False),
    Column("created", BigInteger, nullable=False),
)
notes = Table(
    "notes", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("data", Text, nullable=False),
    Column("updated", BigInteger, nullable=False),
)
files = Table(
    "files", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("id", String(32), primary_key=True),
    Column("name", String(255), nullable=False),
    Column("mime", String(120), nullable=False),
    Column("size", BigInteger, nullable=False),
    Column("created", BigInteger, nullable=False),
)
versions = Table(
    "note_versions", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("note_id", String(64), primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    Column("data", Text, nullable=False),
)
boards = Table(
    "boards", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("data", Text, nullable=False),
    Column("updated", BigInteger, nullable=False),
)
tombstones = Table(
    "tombstones", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("kind", String(10), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("ts", BigInteger, nullable=False),
)
settings = Table(
    "settings", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("data", Text, nullable=False),
)
meta.create_all(engine)

app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") is not None or os.environ.get("SECURE_COOKIES") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
    MAX_CONTENT_LENGTH=50 * 1024 * 1024,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
LT_RE = re.compile(r"^[a-z]{1,20}$")


def err(msg, code=400):
    return jsonify(error=msg), code


@app.before_request
def json_only():
    # Só aceita JSON em rotas que alteram dados: formulários de outros sites
    # não conseguem enviar application/json sem preflight CORS (proteção CSRF).
    if request.path.startswith("/api/") and request.method in ("POST", "PUT", "DELETE"):
        if request.path == "/api/files" and request.headers.get("X-Bolhas") == "1":
            return None  # upload multipart: o cabeçalho próprio também exige preflight CORS
        if not request.is_json:
            return err("Envie JSON", 415)


LOCAL = os.environ.get("BOLHAS_LOCAL") == "1"
LOCAL_EMAIL = "local@bolhas"


def local_uid():
    """No app de desktop não há login: todas as notas são do usuário local."""
    with engine.begin() as c:
        row = c.execute(select(users.c.id).where(users.c.email == LOCAL_EMAIL)).first()
        if row:
            return row.id
        return c.execute(insert(users).values(
            email=LOCAL_EMAIL, pw_hash="!", created=int(time.time() * 1000)
        )).inserted_primary_key[0]


def login_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        if LOCAL and "uid" not in session:
            session["uid"] = local_uid()
        if "uid" not in session:
            return err("Faça login", 401)
        return f(*a, **kw)
    return wrap


def creds():
    body = request.get_json(silent=True) or {}
    email = str(body.get("email", "")).strip().lower()
    pw = str(body.get("password", ""))
    return email, pw


@app.post("/api/register")
def register():
    email, pw = creds()
    if not EMAIL_RE.match(email):
        return err("E-mail inválido")
    if len(pw) < 8:
        return err("A senha precisa ter pelo menos 8 caracteres")
    try:
        with engine.begin() as c:
            uid = c.execute(insert(users).values(
                email=email, pw_hash=generate_password_hash(pw), created=int(time.time() * 1000)
            )).inserted_primary_key[0]
    except IntegrityError:
        return err("Já existe uma conta com esse e-mail", 409)
    session.clear()
    session.permanent = True
    session["uid"] = uid
    return jsonify(email=email)


@app.post("/api/login")
def login():
    email, pw = creds()
    with engine.connect() as c:
        row = c.execute(select(users).where(users.c.email == email)).first()
    if not row or not check_password_hash(row.pw_hash, pw):
        time.sleep(0.4)
        return err("E-mail ou senha incorretos", 401)
    session.clear()
    session.permanent = True
    session["uid"] = row.id
    return jsonify(email=row.email)


@app.post("/api/logout")
def logout():
    session.clear()
    return ("", 204)


@app.get("/api/me")
@login_required
def me():
    with engine.connect() as c:
        row = c.execute(select(users.c.email).where(users.c.id == session["uid"])).first()
    if not row:
        session.clear()
        return err("Faça login", 401)
    return jsonify(email=row.email, local=LOCAL)


@app.get("/api/notes")
@login_required
def list_notes():
    with engine.connect() as c:
        rows = c.execute(select(notes.c.data).where(notes.c.user_id == session["uid"])).all()
    return jsonify([json.loads(r.data) for r in rows])


@app.put("/api/notes/<nid>")
@login_required
def put_note(nid):
    if not ID_RE.match(nid):
        return err("Id inválido")
    n = request.get_json(silent=True)
    if not isinstance(n, dict):
        return err("Nota inválida")
    links = n.get("links") if isinstance(n.get("links"), list) else []
    lt = n.get("lt") if isinstance(n.get("lt"), dict) else {}
    props = n.get("props") if isinstance(n.get("props"), list) else []
    clean = {
        "id": nid,
        "title": str(n.get("title", ""))[:300],
        "body": str(n.get("body", ""))[:200_000],
        "color": str(n.get("color") or "")[:20],
        "size": max(8, min(100, int(n.get("size", 26) or 26))),
        "x": float(n.get("x", 0) or 0),
        "y": float(n.get("y", 0) or 0),
        "pin": bool(n.get("pin")),
        "links": [str(i) for i in links if ID_RE.match(str(i))][:500],
        "updated": int(n.get("updated") or time.time() * 1000),
        "created": int(n.get("created") or n.get("updated") or time.time() * 1000),
        "graph": str(n.get("graph") or "main")[:64] if ID_RE.match(str(n.get("graph") or "main")) else "main",
        "lt": {str(k): str(v)[:20] for k, v in list(lt.items())[:500] if ID_RE.match(str(k)) and LT_RE.match(str(v))},
        "props": [{"k": str(p.get("k", ""))[:80], "v": str(p.get("v", ""))[:500], "t": str(p.get("t", "text"))[:10]}
                  for p in props[:40] if isinstance(p, dict)],
        "font": str(n.get("font") or "")[:20],
        "cw": int(n.get("cw") or 0),
    }
    uid = session["uid"]
    with engine.begin() as c:
        juntou = juntar_claude(c, uid, nid, clean)
        data = json.dumps(clean, ensure_ascii=False)
        snapshot_version(c, uid, nid, clean)
        res = c.execute(update(notes).where(notes.c.user_id == uid, notes.c.id == nid)
                        .values(data=data, updated=clean["updated"]))
        if res.rowcount == 0:
            c.execute(insert(notes).values(user_id=uid, id=nid, data=data, updated=clean["updated"]))
        c.execute(delete(tombstones).where(tombstones.c.user_id == uid, tombstones.c.kind == "note", tombstones.c.id == nid))
    cloud_poke()
    return jsonify(ok=True, **({"nota": clean} if juntou else {}))


def juntar_claude(c, uid, nid, new):
    """A tela salva a nota inteira até quando a bolha só muda de lugar. Se o Claude escreveu depois que a tela
    leu a nota ("cw" mais novo aqui), junta as duas para a cópia antiga da tela não desfazer o que ele fez."""
    row = c.execute(select(notes.c.data).where(notes.c.user_id == uid, notes.c.id == nid)).first()
    old = json.loads(row.data) if row else {}
    if int(old.get("cw") or 0) <= new["cw"]:
        return False
    texto = {"title": new["title"], "body": new["body"]}
    if any(json.loads(r.data) == texto for r in c.execute(
            select(versions.c.data).where(versions.c.user_id == uid, versions.c.note_id == nid))):
        new.update(title=old.get("title", ""), body=old.get("body", ""))  # a pessoa não mexeu no texto
    new["links"] = list(dict.fromkeys([*(old.get("links") or []), *new["links"]]))[:500]
    new["lt"] = {**new["lt"], **(old.get("lt") or {})}
    new["color"] = new["color"] or old.get("color") or ""
    new["cw"] = int(old["cw"])
    new["updated"] = max(new["updated"], int(old.get("updated") or 0) + 1)
    return True


VERSION_GAP = 5 * 60 * 1000  # guarda no máximo uma versão a cada 5 minutos de edição
VERSION_MAX = 60


def snapshot_version(c, uid, nid, new):
    """Antes de salvar, guarda o conteúdo anterior como versão (título/texto mudaram)."""
    row = c.execute(select(notes.c.data).where(notes.c.user_id == uid, notes.c.id == nid)).first()
    if not row:
        return
    old = json.loads(row.data)
    if old.get("title") == new["title"] and old.get("body") == new["body"]:
        return
    last = c.execute(select(versions.c.ts).where(versions.c.user_id == uid, versions.c.note_id == nid)
                     .order_by(versions.c.ts.desc()).limit(1)).first()
    ts = int(old.get("updated") or time.time() * 1000)
    do_claude = old.get("cw") and old["cw"] == old.get("updated")  # o que o Claude escreveu sempre vai para o histórico
    if last and ts - last.ts < (1 if do_claude else VERSION_GAP):
        return
    snap = json.dumps({"title": old.get("title", ""), "body": old.get("body", "")}, ensure_ascii=False)
    c.execute(insert(versions).values(user_id=uid, note_id=nid, ts=ts, data=snap))
    extra = c.execute(select(versions.c.ts).where(versions.c.user_id == uid, versions.c.note_id == nid)
                      .order_by(versions.c.ts.desc()).offset(VERSION_MAX)).all()
    for r in extra:
        c.execute(delete(versions).where(versions.c.user_id == uid, versions.c.note_id == nid, versions.c.ts == r.ts))


@app.get("/api/notes/<nid>/versions")
@login_required
def list_versions(nid):
    with engine.connect() as c:
        rows = c.execute(select(versions).where(versions.c.user_id == session["uid"], versions.c.note_id == nid)
                         .order_by(versions.c.ts.desc())).all()
    return jsonify([{"ts": r.ts, **json.loads(r.data)} for r in rows])


@app.delete("/api/notes/<nid>")
@login_required
def delete_note(nid):
    with engine.begin() as c:
        c.execute(delete(notes).where(notes.c.user_id == session["uid"], notes.c.id == nid))
        c.execute(delete(versions).where(versions.c.user_id == session["uid"], versions.c.note_id == nid))
        tombstone(c, session["uid"], "note", nid)
    cloud_poke()
    return ("", 204)


# ---------- quadros (kanban) ----------
@app.get("/api/boards")
@login_required
def list_boards():
    with engine.connect() as c:
        rows = c.execute(select(boards.c.data).where(boards.c.user_id == session["uid"])).all()
    return jsonify([json.loads(r.data) for r in rows])


@app.put("/api/boards/<bid>")
@login_required
def put_board(bid):
    if not ID_RE.match(bid):
        return err("Id inválido")
    b = request.get_json(silent=True)
    if not isinstance(b, dict):
        return err("Quadro inválido")
    b["id"] = bid
    raw = json.dumps(b, ensure_ascii=False)
    if len(raw) > 2_000_000:
        return err("Quadro grande demais")
    uid, now = session["uid"], int(time.time() * 1000)
    with engine.begin() as c:
        if c.execute(update(boards).where(boards.c.user_id == uid, boards.c.id == bid)
                     .values(data=raw, updated=now)).rowcount == 0:
            c.execute(insert(boards).values(user_id=uid, id=bid, data=raw, updated=now))
        c.execute(delete(tombstones).where(tombstones.c.user_id == uid, tombstones.c.kind == "board", tombstones.c.id == bid))
    cloud_poke()
    return jsonify(ok=True)


@app.delete("/api/boards/<bid>")
@login_required
def delete_board(bid):
    with engine.begin() as c:
        c.execute(delete(boards).where(boards.c.user_id == session["uid"], boards.c.id == bid))
        tombstone(c, session["uid"], "board", bid)
    cloud_poke()
    return ("", 204)


# ---------- preferências (tema, painéis, grafo) ----------
@app.get("/api/settings")
@login_required
def get_settings():
    with engine.connect() as c:
        row = c.execute(select(settings.c.data).where(settings.c.user_id == session["uid"])).first()
    return jsonify(json.loads(row.data) if row else {})


@app.put("/api/settings")
@login_required
def put_settings():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return err("Inválido")
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw) > 100_000:
        return err("Grande demais")
    uid = session["uid"]
    with engine.begin() as c:
        if c.execute(update(settings).where(settings.c.user_id == uid).values(data=raw)).rowcount == 0:
            c.execute(insert(settings).values(user_id=uid, data=raw))
    cloud_poke()
    return jsonify(ok=True)


# ---------- anexos ----------
INLINE = ("image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "application/pdf",
          "text/plain", "audio/mpeg", "audio/ogg", "audio/wav", "video/mp4", "video/webm")


def file_path(uid, fid, name):
    return os.path.join(FILES, str(uid), fid, name)


def file_json(r):
    return {"id": r.id, "name": r.name, "mime": r.mime, "size": r.size, "url": f"/files/{r.id}/{r.name}"}


@app.get("/api/files")
@login_required
def list_files():
    with engine.connect() as c:
        rows = c.execute(select(files).where(files.c.user_id == session["uid"])).all()
    return jsonify([file_json(r) for r in rows])


@app.post("/api/files")
@login_required
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return err("Nenhum arquivo")
    uid = session["uid"]
    base = secure_filename(f.filename.replace(" ", "_")) or "arquivo"
    with engine.connect() as c:
        used = {r.name.lower() for r in c.execute(select(files.c.name).where(files.c.user_id == uid))}
    name, stem, ext, k = base, *os.path.splitext(base), 2
    while name.lower() in used:
        name, k = f"{stem}-{k}{ext}", k + 1
    fid = secrets.token_hex(8)
    path = file_path(uid, fid, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f.save(path)
    mime = (f.mimetype or "application/octet-stream")[:120]
    row = dict(user_id=uid, id=fid, name=name, mime=mime, size=os.path.getsize(path), created=int(time.time() * 1000))
    with engine.begin() as c:
        c.execute(insert(files).values(**row))
    cloud_poke()
    return jsonify({"id": fid, "name": name, "mime": mime, "size": row["size"], "url": f"/files/{fid}/{name}"})


def own_file(fid):
    with engine.connect() as c:
        r = c.execute(select(files).where(files.c.user_id == session["uid"], files.c.id == fid)).first()
    if not r:
        abort(404)
    return r


def ensure_local(r):
    """Anexo criado em outro computador: baixa da nuvem na primeira vez que for aberto."""
    if CLOUD and not os.path.exists(file_path(r.user_id, r.id, r.name)):
        try:
            CLOUD.fetch_file(r)
        except Exception:
            pass
    if not os.path.exists(file_path(r.user_id, r.id, r.name)):
        abort(404)


@app.get("/files/<fid>/<path:name>")
@login_required
def get_file(fid, name):
    r = own_file(fid)
    ensure_local(r)
    resp = send_file(file_path(r.user_id, r.id, r.name), mimetype=r.mime,
                     as_attachment=r.mime not in INLINE, download_name=r.name)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "sandbox"
    return resp


@app.post("/api/files/<fid>/open")
@login_required
def open_file(fid):
    """No app de desktop, abre o anexo no programa padrão do sistema."""
    if not LOCAL:
        return err("Só no app de desktop", 400)
    r = own_file(fid)
    ensure_local(r)
    if sys.platform == "win32":
        os.startfile(file_path(r.user_id, r.id, r.name))  # noqa: abre no programa padrão do Windows
        return jsonify(ok=True)
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    if shutil.which(opener):
        subprocess.Popen([opener, file_path(r.user_id, r.id, r.name)])
    return jsonify(ok=True)


@app.delete("/api/files/<fid>")
@login_required
def delete_file(fid):
    r = own_file(fid)
    shutil.rmtree(os.path.dirname(file_path(r.user_id, r.id, r.name)), ignore_errors=True)
    with engine.begin() as c:
        c.execute(delete(files).where(files.c.user_id == r.user_id, files.c.id == fid))
        tombstone(c, r.user_id, "file", fid)
    cloud_poke()
    return ("", 204)


# ---------- conta na nuvem (sincronização entre computadores) ----------
def tombstone(c, uid, kind, iid):
    c.execute(delete(tombstones).where(tombstones.c.user_id == uid, tombstones.c.kind == kind, tombstones.c.id == iid))
    c.execute(insert(tombstones).values(user_id=uid, kind=kind, id=iid, ts=int(time.time() * 1000)))


CLOUD = None
if LOCAL and os.environ.get("BUBBLE_SYNC", "1") == "1":
    from sync import Sync, CloudError
    CLOUD = Sync(engine, {"notes": notes, "boards": boards, "versions": versions, "settings": settings,
                          "files": files, "tombstones": tombstones},
                 os.environ.get("BOLHAS_DATA") or os.path.dirname(FILES), file_path, local_uid)


def cloud_poke():
    if CLOUD and CLOUD.logged:
        CLOUD.poke()


def cloud_call(fn, *a):
    if not CLOUD:
        return err("A sincronização só existe no app do computador", 400)
    try:
        return jsonify(fn(*a))
    except CloudError as e:
        msg = str(e)
        if "Invalid login credentials" in msg:
            msg = "E-mail ou senha incorretos"
        elif "Email not confirmed" in msg:
            msg = "Confirme o e-mail antes de entrar (veja sua caixa de entrada)"
        elif "already registered" in msg:
            msg = "Já existe uma conta com esse e-mail: use Entrar"
        elif "Password should be" in msg:
            msg = "A senha precisa ter pelo menos 6 caracteres"
        return err(msg.split(": ", 1)[-1], 400)


@app.get("/api/account")
@login_required
def account():
    return jsonify(CLOUD.status() if CLOUD else {"available": False})


@app.post("/api/account/login")
@login_required
def account_login():
    b = request.get_json(silent=True) or {}
    email, pw = str(b.get("email", "")).strip().lower(), str(b.get("password", ""))
    if not EMAIL_RE.match(email) or not pw:
        return err("Preencha e-mail e senha")
    return cloud_call(CLOUD.signup if b.get("signup") else CLOUD.login, email, pw) if CLOUD else cloud_call(None)


@app.post("/api/account/logout")
@login_required
def account_logout():
    return cloud_call(CLOUD.logout) if CLOUD else cloud_call(None)


@app.post("/api/account/sync")
@login_required
def account_sync():
    return cloud_call(CLOUD.sync_now) if CLOUD else cloud_call(None)


# ---------- primeira abertura e conexão com o Claude (só neste computador) ----------
DATA_DIR = os.environ.get("BOLHAS_DATA") or os.path.dirname(FILES)


def conexoes_json():
    return jsonify(**conector.ler_conexoes(DATA_DIR), disponivel=conector.disponivel(), apps=conector.situacao())


@app.get("/api/conexoes")
@login_required
def get_conexoes():
    return conexoes_json() if LOCAL else jsonify(inicio=True, disponivel=False, grafos=[], apps=[])


@app.put("/api/conexoes")
@login_required
def put_conexoes():
    b = request.get_json(silent=True)
    if not LOCAL or not isinstance(b, dict):
        return err("Inválido")
    novo = {}
    if "inicio" in b:
        novo["inicio"] = bool(b["inicio"])
    if "escrever" in b:
        novo["escrever"] = b["escrever"] is True
    if isinstance(b.get("grafos"), list):
        novo["grafos"] = sorted({str(g) for g in b["grafos"][:500] if ID_RE.match(str(g))})
    conector.salvar_conexoes(DATA_DIR, **novo)
    return conexoes_json()


@app.get("/api/mudancas")
@login_required
def get_mudancas():
    """A tela pergunta de tempos em tempos se o Claude escreveu alguma coisa."""
    return jsonify(rev=conector.ultima_mudanca(DATA_DIR) if LOCAL else "")


@app.post("/api/conexoes/claude")
@login_required
def ligar_claude():
    b = request.get_json(silent=True) or {}
    if not LOCAL or not conector.disponivel():
        return err("A conexão com o Claude ainda não funciona neste sistema")
    try:
        conector.conectar() if b.get("ligar") else conector.desconectar()
    except conector.ErroConexao as e:
        return err(str(e))
    return conexoes_json()


# ---------- atualização do app ----------
ATUALIZADOR = atualizar.Atualizador()


@app.get("/api/atualizacao")
@login_required
def get_atualizacao():
    return jsonify(ATUALIZADOR.status() if LOCAL else {"modo": "site"})


@app.post("/api/atualizacao")
@login_required
def post_atualizacao():
    acao = (request.get_json(silent=True) or {}).get("acao")
    if not LOCAL or acao not in ("procurar", "baixar", "reiniciar"):
        return err("Inválido")
    try:
        getattr(ATUALIZADOR, acao)()
    except atualizar.Falha as e:
        return err(str(e))
    return jsonify(ATUALIZADOR.status())


# ---------- correção ortográfica (português) ----------
# Fora do Linux o dicionário vem junto com o app (pasta dicts/hunspell).
if not os.path.exists("/usr/share/hunspell/pt_BR.dic") and os.path.isdir(os.path.join(RES, "dicts", "hunspell")):
    os.environ.setdefault("ENCHANT_CONFIG_DIR", os.path.join(RES, "dicts"))
try:
    import enchant
    SPELL = enchant.Dict("pt_BR")
except Exception:  # sem libenchant/dicionário: a correção fica desligada
    SPELL = None

# Erros comuns que o dicionário não resolve sozinho.
PHRASES = {
    "concerteza": "com certeza", "derrepente": "de repente", "apartir": "a partir", "porisso": "por isso",
    "atravez": "através", "excessão": "exceção", "excessao": "exceção", "previlégio": "privilégio",
    "previlegio": "privilégio", "mendingo": "mendigo", "cabeleleiro": "cabeleireiro", "asterístico": "asterisco",
    "beneficiente": "beneficente", "impecilho": "empecilho", "menas": "menos", "seje": "seja", "esteje": "esteja",
    "adivogado": "advogado", "pobrema": "problema", "iorgute": "iogurte", "metereologia": "meteorologia",
    "mortandela": "mortadela", "salchicha": "salsicha", "bicabornato": "bicarbonato", "frustado": "frustrado",
    "poblema": "problema", "estrupo": "estupro", "cardeneta": "caderneta", "entertido": "entretido",
}


def _strip(w):
    return "".join(c for c in unicodedata.normalize("NFD", w) if unicodedata.category(c) != "Mn")


def _dl(a, b):
    """Distância de Damerau-Levenshtein (troca de letras vizinhas conta 1)."""
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[n][m]


def _case(fix, w):
    return fix[:1].upper() + fix[1:] if w[:1].isupper() else fix


@functools.lru_cache(maxsize=5000)
def correct(w):
    """Só corrige quando há uma correção clara; na dúvida, não mexe."""
    lw = w.lower()
    if lw in PHRASES:
        return _case(PHRASES[lw], w)
    if SPELL is None or len(lw) < 3 or not lw.isalpha() or SPELL.check(w) or SPELL.check(lw):
        return None
    sugs = [x for x in SPELL.suggest(lw)[:6] if x.isalpha() and x[:1].islower()]
    for x in sugs:  # 1) só faltou acento
        if _strip(x) == _strip(lw):
            return _case(x, w)
    for x in sugs[:4]:  # 2) letras trocadas de lugar
        if sorted(x) == sorted(lw) and _dl(x, lw) == 1:
            return _case(x, w)
    if len(lw) < 4:
        return None
    d1 = [x for x in sugs[:4] if _dl(x, lw) == 1 and _strip(x[:1]) == _strip(lw[:1])]  # mesma 1ª letra
    longer = [x for x in d1 if len(x) == len(lw) + 1]
    if len(longer) == 1:  # 3) faltou uma letra
        return _case(longer[0], w)
    if len(d1) == 1 and sugs and sugs[0] == d1[0]:  # 4) um único candidato próximo
        return _case(d1[0], w)
    return None


@app.post("/api/spell")
@login_required
def spell():
    words = (request.get_json(silent=True) or {}).get("words", [])
    words = [str(w)[:40] for w in words[:20] if isinstance(w, str)]
    return jsonify(available=SPELL is not None, fixes={w: correct(w) for w in words})


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/icon.svg")
def icon():
    return send_from_directory(STATIC, "icon.svg", mimetype="image/svg+xml")


@app.get("/healthz")
def health():
    return "ok"


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
