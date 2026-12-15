"""Bolhas — app de notas com grafo. Backend Flask com login e notas por usuário."""
import json
import os
import re
import secrets
import time
from functools import wraps

from flask import Flask, jsonify, request, send_from_directory, session
from sqlalchemy import (Column, ForeignKey, Integer, MetaData, String, Table, Text,
                        BigInteger, create_engine, delete, insert, select, update)
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")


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
meta.create_all(engine)

app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") is not None or os.environ.get("SECURE_COOKIES") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def err(msg, code=400):
    return jsonify(error=msg), code


@app.before_request
def json_only():
    # Só aceita JSON em rotas que alteram dados: formulários de outros sites
    # não conseguem enviar application/json sem preflight CORS (proteção CSRF).
    if request.path.startswith("/api/") and request.method in ("POST", "PUT", "DELETE"):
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
    clean = {
        "id": nid,
        "title": str(n.get("title", ""))[:300],
        "body": str(n.get("body", ""))[:200_000],
        "color": str(n.get("color", "#7c95ff"))[:20],
        "size": max(8, min(100, int(n.get("size", 26) or 26))),
        "x": float(n.get("x", 0) or 0),
        "y": float(n.get("y", 0) or 0),
        "pin": bool(n.get("pin")),
        "links": [str(i) for i in links if ID_RE.match(str(i))][:500],
        "updated": int(n.get("updated") or time.time() * 1000),
    }
    data = json.dumps(clean, ensure_ascii=False)
    uid = session["uid"]
    with engine.begin() as c:
        res = c.execute(update(notes).where(notes.c.user_id == uid, notes.c.id == nid)
                        .values(data=data, updated=clean["updated"]))
        if res.rowcount == 0:
            c.execute(insert(notes).values(user_id=uid, id=nid, data=data, updated=clean["updated"]))
    return jsonify(ok=True)


@app.delete("/api/notes/<nid>")
@login_required
def delete_note(nid):
    with engine.begin() as c:
        c.execute(delete(notes).where(notes.c.user_id == session["uid"], notes.c.id == nid))
    return ("", 204)


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/healthz")
def health():
    return "ok"


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
