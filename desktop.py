"""Bubble como app de desktop: servidor local + janela GTK/WebKit.
As notas continuam em ~/.local/share/bolhas (pasta antiga mantida para não perder dados)."""
import os
import threading

DATA = os.path.join(os.path.expanduser("~"), ".local", "share", "bolhas")
os.makedirs(DATA, exist_ok=True)
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(DATA, "bolhas.db"))
os.environ["BOLHAS_LOCAL"] = "1"
os.environ.setdefault("BOLHAS_FILES", os.path.join(DATA, "anexos"))

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, GLib, Gtk, WebKit2  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from app import app  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    GLib.set_prgname("bubble")
    GLib.set_application_name("Bubble")
    # Porta fixa: assim o navegador interno guarda as preferências entre aberturas.
    try:
        srv = make_server("127.0.0.1", 47321, app, threaded=True)
    except OSError:
        srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    win = Gtk.Window(title="Bubble")
    win.set_default_size(1280, 800)
    try:
        win.set_icon_from_file(os.path.join(HERE, "static", "icon.svg"))
    except Exception:
        pass
    view = WebKit2.WebView()
    view.load_uri(f"http://127.0.0.1:{srv.server_port}/")
    win.add(view)
    win.connect("destroy", lambda *_: (srv.shutdown(), Gtk.main_quit()))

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


if __name__ == "__main__":
    main()
