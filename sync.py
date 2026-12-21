"""Sincronização do Bubble com o Supabase (conta na nuvem).

O app continua salvando tudo no computador (SQLite). Quando há uma conta conectada,
uma thread em segundo plano envia o que mudou aqui e baixa o que mudou em outros
computadores. Regras:
- Vale a edição mais recente (campo "updated", em milissegundos).
- Exclusões viram "lápides" (tombstones) e também chegam nos outros computadores.
- Antes de sobrescrever uma nota com a versão da nuvem, o conteúdo local vira uma
  versão no histórico, então nada se perde.
- Anexos sobem para o Storage do Supabase e descem só quando forem abertos.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from sqlalchemy import delete, insert, select, update

SUPA_URL = os.environ.get("BUBBLE_SUPABASE_URL", "https://xgzdcvaywriqcxlwhrmp.supabase.co")
# Chave pública (publishable): pode ir dentro do app; quem protege os dados são as regras (RLS) do banco.
SUPA_KEY = os.environ.get("BUBBLE_SUPABASE_KEY", "sb_publishable_cvOwtuSSs4zwTPvLzSnGJQ_QLIhlFOU")
BUCKET = "anexos"
EPOCH = "1970-01-01T00:00:00+00:00"


class CloudError(Exception):
    pass


def _now_ms():
    return int(time.time() * 1000)


class Sync:
    def __init__(self, engine, t, data_dir, file_path, local_uid):
        self.engine, self.t = engine, t  # t: dict com as tabelas locais
        self.state_path = os.path.join(data_dir, "conta.json")
        self.file_path, self.local_uid = file_path, local_uid
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.rev = 0           # aumenta quando chegam mudanças da nuvem (a tela recarrega)
        self.busy = False
        self.error = ""
        self.st = self._load()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---------- estado salvo (sessão e marcadores) ----------
    def _load(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except Exception:
            return {}

    def _save(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.st, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.state_path)

    @property
    def logged(self):
        return bool(self.st.get("refresh"))

    def status(self):
        return {"logged": self.logged, "email": self.st.get("email", ""), "last": self.st.get("last", 0),
                "busy": self.busy, "error": self.error, "rev": self.rev}

    # ---------- HTTP ----------
    def _http(self, method, path, body=None, headers=None, auth=True, raw=False, timeout=30):
        h = {"apikey": SUPA_KEY}
        if body is not None and not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        if auth:
            h["Authorization"] = "Bearer " + self._token()
        h.update(headers or {})
        req = urllib.request.Request(SUPA_URL + path, data=body, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            try:
                j = json.loads(msg)
                msg = j.get("msg") or j.get("error_description") or j.get("message") or j.get("error") or msg
            except Exception:
                pass
            raise CloudError(f"{e.code}: {msg}"[:300])
        except urllib.error.URLError as e:
            raise CloudError("Sem conexão com a nuvem")
        if raw:
            return data
        return json.loads(data) if data else None

    def _token(self):
        if self.st.get("exp", 0) - 60 > time.time() and self.st.get("access"):
            return self.st["access"]
        if not self.st.get("refresh"):
            raise CloudError("Não conectado")
        d = self._http("POST", "/auth/v1/token?grant_type=refresh_token",
                       {"refresh_token": self.st["refresh"]}, auth=False)
        self._set_session(d)
        return self.st["access"]

    def _set_session(self, d):
        self.st.update(access=d["access_token"], refresh=d["refresh_token"],
                       exp=time.time() + int(d.get("expires_in", 3600)),
                       uid=d["user"]["id"], email=d["user"].get("email", ""))
        self._save()

    # ---------- conta ----------
    def login(self, email, password):
        d = self._http("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": password}, auth=False)
        with self.lock:
            fresh = self.st.get("uid") != d["user"]["id"]
            if fresh:  # outra conta: começa do zero (envia tudo e baixa tudo)
                self.st = {"cfg_nova": True}
            self._set_session(d)
        self.error = ""
        self.poke(0)
        return self.status()

    def signup(self, email, password):
        d = self._http("POST", "/auth/v1/signup", {"email": email, "password": password}, auth=False)
        if d and d.get("access_token"):
            with self.lock:
                self.st = {}
                self._set_session(d)
            self.poke(0)
            return {"confirm": False, **self.status()}
        return {"confirm": True, **self.status()}

    def logout(self):
        try:
            if self.logged:
                self._http("POST", "/auth/v1/logout", {})
        except Exception:
            pass
        with self.lock:
            self.st = {}
            self._save()
        self.error = ""
        return self.status()

    # ---------- agendamento ----------
    def poke(self, delay=4):
        self._due = time.time() + delay
        self.wake.set()

    def _loop(self):
        self._due = time.time() + 2
        while True:
            self.wake.wait(timeout=30)
            self.wake.clear()
            wait = getattr(self, "_due", 0) - time.time()
            if wait > 0:
                time.sleep(min(wait, 5))
                if getattr(self, "_due", 0) > time.time():
                    self.wake.set()
                    continue
            if self.logged:
                self.sync_now()

    def sync_now(self):
        if not self.lock.acquire(blocking=False):
            return self.status()
        self.busy = True
        try:
            changed = self._sync()
            self.error = ""
            self.st["last"] = _now_ms()
            self._save()
            if changed:
                self.rev += 1
        except CloudError as e:
            self.error = str(e)
            if e.args and str(e.args[0]).startswith(("400:", "401:")) and "refresh" in str(e).lower():
                self.st = {}
                self._save()
        except Exception as e:  # nunca derruba o app por causa da nuvem
            self.error = "Erro na sincronização: " + str(e)[:200]
        finally:
            self.busy = False
            self.lock.release()
        return self.status()

    # ---------- sincronização ----------
    def _pull(self, table, cols):
        cur = self.st.get("cur_" + table, EPOCH)
        out = []
        while True:
            q = (f"/rest/v1/{table}?select={cols},modified_at&modified_at=gt.{urllib.parse.quote(cur)}"
                 f"&order=modified_at.asc&limit=500")
            rows = self._http("GET", q) or []
            out += rows
            if rows:
                cur = rows[-1]["modified_at"]
            if len(rows) < 500:
                break
        return out, cur

    def _upsert(self, table, rows, ignore=False):
        for i in range(0, len(rows), 200):
            conflict = {"note_versions": "user_id,note_id,ts", "user_settings": "user_id"}.get(table, "user_id,id")
            self._http("POST", f"/rest/v1/{table}?on_conflict={conflict}", rows[i:i + 200],
                       headers={"Prefer": ("resolution=ignore-duplicates" if ignore else "resolution=merge-duplicates")
                                + ",return=minimal"})

    def _sync(self):
        uid, cuid, T, changed = self.local_uid(), self.st["uid"], self.t, False
        tomb = T["tombstones"]

        def tombs(kind):
            with self.engine.connect() as c:
                return {r.id: r.ts for r in c.execute(select(tomb).where(tomb.c.user_id == uid, tomb.c.kind == kind))}

        # 1) baixar notas e quadros
        for kind, table, lt in (("note", "notes", T["notes"]), ("board", "boards", T["boards"])):
            rows, cur = self._pull(table, "id,data,updated,deleted")
            dead = tombs(kind)
            with self.engine.begin() as c:
                for r in rows:
                    rid, rup = r["id"], int(r["updated"] or 0)
                    loc = c.execute(select(lt).where(lt.c.user_id == uid, lt.c.id == rid)).first()
                    if r["deleted"]:
                        if loc and loc.updated <= rup:
                            c.execute(delete(lt).where(lt.c.user_id == uid, lt.c.id == rid))
                            changed = True
                        continue
                    if rid in dead and dead[rid] >= rup:
                        continue  # apagado aqui depois da última edição de lá
                    if loc and loc.updated >= rup:
                        continue  # a versão daqui é mais nova
                    data = json.dumps(r["data"], ensure_ascii=False)
                    if loc:
                        if kind == "note":  # guarda o conteúdo daqui no histórico antes de trocar
                            old = json.loads(loc.data)
                            if old.get("body") != r["data"].get("body") or old.get("title") != r["data"].get("title"):
                                v = T["versions"]
                                ts = int(loc.updated)
                                if not c.execute(select(v.c.ts).where(v.c.user_id == uid, v.c.note_id == rid, v.c.ts == ts)).first():
                                    c.execute(insert(v).values(user_id=uid, note_id=rid, ts=ts, data=json.dumps(
                                        {"title": old.get("title", ""), "body": old.get("body", "")}, ensure_ascii=False)))
                        c.execute(update(lt).where(lt.c.user_id == uid, lt.c.id == rid).values(data=data, updated=rup))
                    else:
                        c.execute(insert(lt).values(user_id=uid, id=rid, data=data, updated=rup))
                    c.execute(delete(tomb).where(tomb.c.user_id == uid, tomb.c.kind == kind, tomb.c.id == rid))
                    changed = True
            self.st["cur_" + table] = cur

        # 2) baixar versões e anexos (só os dados; o arquivo desce quando for aberto)
        rows, cur = self._pull("note_versions", "note_id,ts,data")
        v = T["versions"]
        with self.engine.begin() as c:
            for r in rows:
                if not c.execute(select(v.c.ts).where(v.c.user_id == uid, v.c.note_id == r["note_id"], v.c.ts == r["ts"])).first():
                    c.execute(insert(v).values(user_id=uid, note_id=r["note_id"], ts=r["ts"],
                                               data=json.dumps(r["data"], ensure_ascii=False)))
        self.st["cur_note_versions"] = cur
        rows, cur = self._pull("files", "id,name,mime,size,created,deleted")
        F = T["files"]
        with self.engine.begin() as c:
            for r in rows:
                loc = c.execute(select(F).where(F.c.user_id == uid, F.c.id == r["id"])).first()
                if r["deleted"]:
                    if loc:
                        c.execute(delete(F).where(F.c.user_id == uid, F.c.id == r["id"]))
                        changed = True
                elif not loc:
                    c.execute(insert(F).values(user_id=uid, id=r["id"], name=r["name"], mime=r["mime"],
                                               size=r["size"], created=r["created"]))
                    changed = True
        self.st["cur_files"] = cur

        # 3) configurações (tema, grafos, fontes...): vale a mais recente
        S = T["settings"]
        remote = self._http("GET", "/rest/v1/user_settings?select=data,updated") or []
        with self.engine.begin() as c:
            loc = c.execute(select(S.c.data).where(S.c.user_id == uid)).first()
            ldata = json.loads(loc.data) if loc else {}
            lup = int(ldata.get("updated") or 0)
            rup = int(remote[0]["updated"]) if remote else -1
            if remote and rup > lup:
                raw = json.dumps(remote[0]["data"], ensure_ascii=False)
                if loc:
                    c.execute(update(S).where(S.c.user_id == uid).values(data=raw))
                else:
                    c.execute(insert(S).values(user_id=uid, data=raw))
                changed = True
            if remote and self.st.get("cfg_nova"):
                # primeiro login neste computador: valem as configurações da conta, mesmo que as daqui sejam
                # mais novas (o app grava as padrão ao abrir). Os grafos criados aqui entram na lista.
                rdata = dict(remote[0]["data"])
                graphs = list(rdata.get("graphs") or [])
                ids = {g.get("id") for g in graphs}
                rdata["graphs"] = graphs + [g for g in ldata.get("graphs") or [] if g.get("id") not in ids]
                lup = max(_now_ms(), lup + 1, rup + 1)
                ldata = {**rdata, "updated": lup}
                raw = json.dumps(ldata, ensure_ascii=False)
                if loc:
                    c.execute(update(S).where(S.c.user_id == uid).values(data=raw))
                else:
                    c.execute(insert(S).values(user_id=uid, data=raw))
                loc = changed = True
        self.st.pop("cfg_nova", None)
        if loc and lup > rup:
            self._upsert("user_settings", [{"user_id": cuid, "data": ldata, "updated": lup}])

        # 4) enviar o que mudou aqui
        for kind, table, lt in (("note", "notes", T["notes"]), ("board", "boards", T["boards"])):
            mark = int(self.st.get("push_" + table, 0))
            with self.engine.connect() as c:
                rows = c.execute(select(lt.c.id, lt.c.data, lt.c.updated)
                                 .where(lt.c.user_id == uid, lt.c.updated > mark)).all()
            dead = {k: ts for k, ts in tombs(kind).items() if ts > mark}
            out = [{"user_id": cuid, "id": r.id, "data": json.loads(r.data), "updated": int(r.updated), "deleted": False}
                   for r in rows]
            out += [{"user_id": cuid, "id": k, "data": {}, "updated": ts, "deleted": True} for k, ts in dead.items()]
            if out:
                self._upsert(table, out)
                self.st["push_" + table] = max(o["updated"] for o in out)
                self._save()
        mark = int(self.st.get("push_versions", 0))
        with self.engine.connect() as c:
            rows = c.execute(select(v).where(v.c.user_id == uid, v.c.ts > mark)).all()
        if rows:
            self._upsert("note_versions", [{"user_id": cuid, "note_id": r.note_id, "ts": int(r.ts),
                                            "data": json.loads(r.data)} for r in rows], ignore=True)
            self.st["push_versions"] = max(int(r.ts) for r in rows)
        # anexos novos: sobe o arquivo e depois os dados dele
        mark = int(self.st.get("push_files", 0))
        with self.engine.connect() as c:
            rows = c.execute(select(F).where(F.c.user_id == uid, F.c.created > mark)).all()
        for r in rows:
            p = self.file_path(uid, r.id, r.name)
            if os.path.exists(p):
                with open(p, "rb") as f:
                    self._http("POST", f"/storage/v1/object/{BUCKET}/{cuid}/{r.id}/{urllib.parse.quote(r.name)}", f.read(),
                               headers={"Content-Type": r.mime or "application/octet-stream", "x-upsert": "true"}, timeout=120)
            self._upsert("files", [{"user_id": cuid, "id": r.id, "name": r.name, "mime": r.mime, "size": int(r.size),
                                    "created": int(r.created), "deleted": False}])
            self.st["push_files"] = max(int(self.st.get("push_files", 0)), int(r.created))
            self._save()
        dead = {k: ts for k, ts in tombs("file").items() if ts > int(self.st.get("push_filedel", 0))}
        if dead:
            self._upsert("files", [{"user_id": cuid, "id": k, "name": "-", "deleted": True} for k in dead])
            self.st["push_filedel"] = max(dead.values())
        # lápides que já foram para a nuvem não precisam mais ficar aqui
        with self.engine.begin() as c:
            for kind, key in (("note", "push_notes"), ("board", "push_boards"), ("file", "push_filedel")):
                c.execute(delete(tomb).where(tomb.c.user_id == uid, tomb.c.kind == kind,
                                             tomb.c.ts <= int(self.st.get(key, 0)) - 7 * 86400 * 1000))
        return changed

    # ---------- anexos que só existem na nuvem ----------
    def fetch_file(self, r):
        p = self.file_path(r.user_id, r.id, r.name)
        if os.path.exists(p) or not self.logged:
            return os.path.exists(p)
        data = self._http("GET", f"/storage/v1/object/authenticated/{BUCKET}/{self.st['uid']}/{r.id}/{urllib.parse.quote(r.name)}",
                          raw=True, timeout=120)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return True
