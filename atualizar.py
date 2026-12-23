"""Procura versões novas do Bubble no GitHub e instala quando a pessoa pede.

- AppImage (Linux): baixa ao lado do atual, confere o hash, abre com --versao para ver se funciona e só então troca.
- Windows: baixa o instalador, confere o hash e abre.
As notas ficam em outra pasta e não são tocadas.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from versao import VERSAO

REPO = "FelipeHerrmann/Bubbles"
# versao.json vem junto com cada versão e é baixado como os instaladores, sem o limite de 60 consultas
# por hora que a API do GitHub impõe a quem não tem login. A API fica só para versões antigas, sem o arquivo.
INFO = os.environ.get("BUBBLE_UPDATE_INFO", f"https://github.com/{REPO}/releases/latest/download/versao.json")
API = os.environ.get("BUBBLE_UPDATE_API", f"https://api.github.com/repos/{REPO}/releases/latest")
ORIGEM = os.environ.get("BUBBLE_UPDATE_FILES", f"https://github.com/{REPO}/releases/download/")
MAX = 500 * 1024 * 1024
# variáveis que o AppImage atual cria: a versão nova não pode herdar
SO_DO_APPIMAGE = ("PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "APPDIR", "APPIMAGE", "ARGV0", "OWD")


class Falha(Exception):
    pass


def numeros(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def ambiente():
    return {k: v for k, v in os.environ.items() if k not in SO_DO_APPIMAGE}


class Atualizador:
    def __init__(self):
        self.trava = threading.Lock()
        self.st = {"estado": "parado", "nova": "", "progresso": 0, "erro": ""}
        self.asset = self.pronto = None
        self.fechar = None  # função que fecha a janela; quem define é o desktop.py
        self.antes_de_fechar = None  # guarda onde a janela estava antes de reabrir

    # ---------- como este Bubble foi instalado ----------
    @staticmethod
    def alvo():
        p = os.environ.get("APPIMAGE")
        return os.path.realpath(p) if p and sys.platform.startswith("linux") else None

    def modo(self):
        if self.alvo():
            return "appimage"
        return "windows" if sys.platform == "win32" and getattr(sys, "frozen", False) else "manual"

    def status(self):
        return {"atual": VERSAO, "modo": self.modo(), **self.st}

    # ---------- procurar ----------
    def procurar(self):
        if self.st["estado"] in ("baixando", "pronta") or not self.trava.acquire(blocking=False):
            return self.status()
        try:
            self.asset = None
            self.st["nova"] = ""
            nome = {"appimage": "Bubble.AppImage", "windows": "Bubble-Setup-Windows.exe"}.get(self.modo())
            tag, assets = self._ultima()
            nova = numeros(tag)
            if not nova:
                raise Falha("A versão publicada tem um número que eu não entendi.")
            if nova <= numeros(VERSAO):
                self.st = {"estado": "em_dia", "nova": "", "progresso": 0, "erro": ""}
            else:
                self.asset = next((a for a in assets if a.get("name") == nome), None)
                self.st = {"estado": "disponivel", "nova": ".".join(map(str, nova)), "progresso": 0, "erro": ""}
        except Falha as e:
            self._erro(str(e))
        except urllib.error.HTTPError as e:
            self._erro("O GitHub limitou as consultas desta internet por enquanto. O Bubble tenta de novo sozinho daqui a pouco."
                       if e.code in (403, 429) else f"O GitHub respondeu com erro {e.code}. Tente de novo mais tarde.")
        except (urllib.error.URLError, OSError):
            self._erro("Não consegui falar com o GitHub. Confira a internet e tente de novo.")
        except (ValueError, AttributeError, TypeError):
            self._erro("O GitHub respondeu de um jeito inesperado. Tente de novo mais tarde.")
        finally:
            self.trava.release()
        return self.status()

    @staticmethod
    def _json(url, **h):
        req = urllib.request.Request(url, headers={"User-Agent": "Bubble", **h})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read(2_000_000))

    def _ultima(self):
        """(tag, arquivos) da última versão publicada, no formato da API do GitHub."""
        try:
            d = self._json(INFO)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            d = self._json(API, Accept="application/vnd.github+json")  # versão sem versao.json
            return d.get("tag_name"), d.get("assets") or []
        v, arqs = str(d.get("versao") or ""), d.get("arquivos")
        if not numeros(v) or not isinstance(arqs, dict):
            raise ValueError
        return v, [{"name": n, "size": a.get("tamanho"), "digest": "sha256:" + str(a.get("sha256") or ""),
                    "browser_download_url": f"{ORIGEM}v{v}/{n}"} for n, a in arqs.items() if isinstance(a, dict)]

    def _erro(self, msg):
        self.st = {**self.st, "estado": "erro", "erro": msg, "progresso": 0}

    # ---------- baixar e instalar ----------
    def baixar(self):
        if self.st["estado"] == "disponivel" or (self.st["estado"] == "erro" and self.asset):
            if self.trava.acquire(blocking=False):
                self.st = {**self.st, "estado": "baixando", "progresso": 0, "erro": ""}
                threading.Thread(target=self._baixar, daemon=True).start()
        return self.status()

    def _baixar(self):
        tmp = None
        try:
            a = self.asset
            if not a:
                raise Falha("Essa versão não tem um arquivo para este sistema.")
            url, tam = str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
            m = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest") or ""))
            if not url.startswith(ORIGEM) or not m or not 0 < tam <= MAX:
                raise Falha("Não dá para conferir se o arquivo é o original, então não baixei.")
            alvo = self.alvo()
            try:
                # na mesma pasta do atual, para a troca ser instantânea
                fd, tmp = tempfile.mkstemp(prefix=".bubble-", suffix="" if alvo else ".exe",
                                           dir=os.path.dirname(alvo) if alvo else None)
            except OSError:
                raise Falha("Não tenho permissão para gravar na pasta onde o Bubble está.")
            h, n = hashlib.sha256(), 0
            req = urllib.request.Request(url, headers={"User-Agent": "Bubble"})
            with os.fdopen(fd, "wb") as f, urllib.request.urlopen(req, timeout=30) as r:
                while n <= tam and (b := r.read(256 * 1024)):
                    f.write(b)
                    h.update(b)
                    n += len(b)
                    self.st["progresso"] = min(99, n * 100 // tam)
                f.flush()
                os.fsync(f.fileno())
            if n != tam or h.hexdigest() != m[1]:
                raise Falha("O arquivo chegou incompleto ou diferente do original. Nada foi trocado.")
            if alvo:
                os.chmod(tmp, 0o755)
                self._testar(tmp)
                os.replace(tmp, alvo)
                self.pronto = alvo
            else:
                self.pronto = tmp
            tmp = None
            self.st = {**self.st, "estado": "pronta", "progresso": 100}
        except Falha as e:
            self._erro(str(e))
        except (urllib.error.URLError, OSError):
            self._erro("O download foi interrompido. Nada foi trocado.")
        except Exception as e:
            print("atualizar:", repr(e), file=sys.stderr)
            self._erro("A atualização falhou. Nada foi trocado.")
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            self.trava.release()

    def _testar(self, path):
        try:
            r = subprocess.run([path, "--versao"], env=ambiente(), capture_output=True, text=True, timeout=60,
                               stdin=subprocess.DEVNULL)
            ok = r.returncode == 0 and numeros(r.stdout) == numeros(self.st["nova"])
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if not ok:
            raise Falha("A versão nova não abriu neste computador. Continuei com a atual.")

    def reiniciar(self):
        if self.st["estado"] != "pronta" or not self.pronto or not self.fechar:
            raise Falha("Feche e abra o Bubble de novo para usar a versão nova.")
        if self.alvo():
            # espera este Bubble fechar antes de abrir o novo, para ele usar a mesma porta
            subprocess.Popen(["/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; exec "$2"', "sh",
                              str(os.getpid()), self.pronto], env=ambiente(), start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             cwd=os.path.expanduser("~"))
        else:
            subprocess.Popen([self.pronto])
        if self.antes_de_fechar:
            self.antes_de_fechar()
        threading.Thread(target=lambda: (time.sleep(.4), self.fechar()), daemon=True).start()
