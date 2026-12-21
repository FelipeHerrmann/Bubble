"""Bubble como app de desktop: servidor local + janela com o app.

- Linux: janela GTK com WebKit (a mesma de sempre).
- Windows (e Mac): janela do pywebview, que usa o Edge WebView2 no Windows.
O layout é o mesmo nos dois, porque a janela só mostra a página static/index.html.
"""
import os
import sys
import threading


def data_dir():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Bubble")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Bubble")
    # Linux: pasta antiga mantida para não perder as notas de quem já usa
    return os.path.join(os.path.expanduser("~"), ".local", "share", "bolhas")


if "--versao" in sys.argv[1:]:  # usado pela atualização para conferir se a versão nova abre
    from versao import VERSAO
    print(VERSAO)
    sys.exit(0)
DATA = data_dir()
if "--claude" in sys.argv[1:]:  # aberto pelo Claude: só responde consultas, sem janela nem servidor
    from conector import servir
    servir(DATA)
    sys.exit(0)
os.makedirs(DATA, exist_ok=True)
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(DATA, "bolhas.db"))
os.environ["BOLHAS_LOCAL"] = "1"
os.environ.setdefault("BOLHAS_FILES", os.path.join(DATA, "anexos"))
os.environ.setdefault("BOLHAS_DATA", DATA)

from werkzeug.serving import make_server  # noqa: E402

from app import ATUALIZADOR, app  # noqa: E402

RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def start_server():
    # Porta fixa: assim a janela guarda as preferências (como o tema) entre aberturas.
    # (o werkzeug encerra o programa se a porta estiver ocupada, então testamos antes)
    import socket
    port = 47321
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            port = 0
    srv = make_server("127.0.0.1", port, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def use_gtk():
    if os.environ.get("BUBBLE_WINDOW") == "pywebview" or not sys.platform.startswith("linux"):
        return False
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("WebKit2", "4.1")
        return True
    except Exception:
        return False


def run_gtk(srv):
    from gi.repository import Gdk, GLib, Gtk, WebKit2
    GLib.set_prgname("bubble")
    GLib.set_application_name("Bubble")
    win = Gtk.Window(title="Bubble")
    win.set_default_size(1280, 800)
    try:
        win.set_icon_from_file(os.path.join(RES, "static", "icon.svg"))
    except Exception:
        pass
    ctx = WebKit2.WebContext.get_default()
    ctx.set_spell_checking_enabled(True)  # sublinha palavras duvidosas (clique direito mostra sugestões)
    ctx.set_spell_checking_languages(["pt_BR"])
    view = WebKit2.WebView()
    view.load_uri(f"http://127.0.0.1:{srv.server_port}/")
    win.add(view)
    win.connect("destroy", lambda *_: (srv.shutdown(), Gtk.main_quit()))

    ATUALIZADOR.fechar = lambda: GLib.idle_add(win.destroy)
    state = {"full": False}
    win.connect("window-state-event", lambda w, e: state.update(
        full=bool(e.new_window_state & Gdk.WindowState.FULLSCREEN)))

    def on_key(_w, ev):
        if ev.keyval == Gdk.KEY_F11:  # F11 entra/sai da tela cheia
            win.unfullscreen() if state["full"] else win.fullscreen()
            return True
        return False
    win.connect("key-press-event", on_key)

    win.maximize()
    win.show_all()
    win.fullscreen()
    Gtk.main()


class Api:
    """Funções que a página chama pela janela do pywebview (window.pywebview.api)."""
    def __init__(self):
        self._window = None

    def toggle_full(self):
        if self._window:
            self._window.toggle_fullscreen()


def run_pywebview(srv):
    import webview
    api = Api()
    api._window = webview.create_window(
        "Bubble", f"http://127.0.0.1:{srv.server_port}/", js_api=api,
        width=1280, height=800, min_size=(820, 520), fullscreen=True, background_color="#262624")
    ATUALIZADOR.fechar = api._window.destroy
    icon = os.path.join(RES, "static", "icon.ico" if sys.platform == "win32" else "icon.png")
    webview.start(private_mode=False, storage_path=os.path.join(DATA, "janela"),
                  icon=icon if os.path.exists(icon) else None)
    srv.shutdown()


def main():
    srv = start_server()
    if use_gtk():
        run_gtk(srv)
    else:
        run_pywebview(srv)


if __name__ == "__main__":
    main()
