"""Bubble como app de desktop: servidor local + janela com o app.

- Linux: janela GTK com WebKit (a mesma de sempre).
- Windows (e Mac): janela do pywebview, que usa o Edge WebView2 no Windows.
O layout é o mesmo nos dois, porque a janela só mostra a página static/index.html.
"""
import json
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
    st = ler_janela()
    estado = {"full": False, "max": False, "pronto": False}

    def no_estado(_w, ev):
        estado["full"] = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)
        estado["max"] = bool(ev.new_window_state & Gdk.WindowState.MAXIMIZED)
    win.connect("window-state-event", no_estado)

    def no_tamanho(_w, _ev):
        if estado["pronto"] and not (estado["full"] or estado["max"]):  # guarda o tamanho de janela normal, para voltar a ele
            x, y = win.get_position()
            w, h = win.get_size()
            st.update(x=x, y=y, w=w, h=h)
    win.connect("configure-event", no_tamanho)

    def telas():
        d = Gdk.Display.get_default()
        return [d.get_monitor(i).get_geometry() for i in range(d.get_n_monitors())]

    def tela_atual():
        d = Gdk.Display.get_default()
        m = d.get_monitor_at_window(win.get_window()) if win.get_window() else None
        geo = m.get_geometry() if m else None
        return next((i for i, g in enumerate(telas()) if geo and (g.x, g.y) == (geo.x, geo.y)), 0)

    def colocar(i, full, maxi):
        g = telas()[i]
        w, h = min(st.get("w", 1280), g.width - 80), min(st.get("h", 800), g.height - 80)
        estado["pronto"] = False
        win.unfullscreen()
        win.unmaximize()
        win.resize(w, h)
        win.move(g.x + (g.width - w) // 2, g.y + (g.height - h) // 2)

        def depois():
            if full or maxi:
                win.maximize()  # ao sair da tela cheia (F11), volta maximizado
            if full:
                win.fullscreen()
            GLib.timeout_add(800, lambda: estado.update(pronto=True) or False)
            return False
        GLib.timeout_add(120, depois)  # o gerenciador de janelas precisa ver a janela na tela nova antes

    def on_key(_w, ev):
        if ev.keyval == Gdk.KEY_F11:  # F11 entra/sai da tela cheia
            win.unfullscreen() if estado["full"] else win.fullscreen()
            return True
        mods = Gtk.accelerator_get_default_mod_mask() & ev.state
        if ev.keyval in (Gdk.KEY_m, Gdk.KEY_M) and mods == Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK:
            n = len(telas())  # Ctrl+Shift+M: passa para a próxima tela, do jeito que estiver
            if n > 1:
                colocar((tela_atual() + 1) % n, estado["full"], estado["max"])
            return True
        return False
    win.connect("key-press-event", on_key)

    def ao_fechar(*_):
        st.update(tela=tela_atual(), full=estado["full"], max=estado["max"])
        salvar_janela(st)
    win.connect("delete-event", lambda *_: ao_fechar() or False)
    ATUALIZADOR.antes_de_fechar = ao_fechar

    # abre onde ficou da última vez; na primeira vez (ou se aquela tela sumiu), maximizado na tela principal
    n = len(telas())
    i = st.get("tela") if isinstance(st.get("tela"), int) and 0 <= st.get("tela", -1) < n else None
    if i is None:
        d = Gdk.Display.get_default()
        p = d.get_primary_monitor() or d.get_monitor(0)
        g = p.get_geometry()
        i = next((k for k, t in enumerate(telas()) if (t.x, t.y) == (g.x, g.y)), 0)
    win.show_all()
    colocar(i, bool(st.get("full")), st.get("max", True) is not False)
    Gtk.main()


def ler_janela():
    try:
        with open(os.path.join(DATA, "posicao-janela.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def salvar_janela(d):
    try:
        tmp = os.path.join(DATA, "posicao-janela.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in d.items() if isinstance(v, (int, bool))}, f)
        os.replace(tmp, os.path.join(DATA, "posicao-janela.json"))
    except OSError:
        pass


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
        width=1280, height=800, min_size=(820, 520), maximized=True, background_color="#262624")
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
