# The look of the desktop installer window.
# A dark palette for ttk, and the window icon.
# The ttk toolkit has no dark mode of its own, so the 'clam' theme (the one whose colours can be set) is used.
# Every widget class then gets the palette.
from typing import Any, Dict
import os
import sys

# The window's dark palette.
# Background, raised surface (entry fields, log), text, muted text (hints), accent (selection, progress) and disabled text.
DARK: Dict[str, str] = {"bg": "#1e1e1e", "surface": "#2b2b2b", "fg": "#e6e6e6", "muted": "#9a9a9a", "accent": "#4fa3a5", "off": "#6b6b6b"}
# The background of a button the pointer is over, a little lighter than the surface.
HOVER = "#3a3a3a"
# Text colour on the accent colour.
ON_ACCENT = "#ffffff"
# Heights and sizes of the styled widgets.
# The choice buttons are large on purpose, because they are the first thing a player sees.
BIG_BUTTON_PADDING, BIG_BUTTON_FONT, TITLE_FONT, TREE_ROW_HEIGHT = (48, 22), ("TkDefaultFont", 14), ("TkDefaultFont", 18), 24


# The path of the file `name` in the assets/ folder: next to the source, or inside the frozen executable.
# PyInstaller unpacks the --add-data files under sys._MEIPASS.
def asset_path(name: str) -> str:
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets", name)


# Puts the installer's icon on the window and the task bar: the .ico on Windows, the PNG elsewhere (assets/).
# A missing icon is not an error.
def set_window_icon(root: Any) -> None:
    try:
        if sys.platform.startswith("win"):
            root.iconbitmap(default=asset_path("ce_icon.ico"))
        else:
            import tkinter
            root.iconphoto(True, tkinter.PhotoImage(file=asset_path("ce_icon.png")))
    except Exception:
        pass


# Gives every ttk widget class the DARK palette; the plain tk Text log is coloured by the window itself.
def apply_dark(root: Any, ttk: Any) -> None:
    c = DARK
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=c["bg"])
    style.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["surface"], bordercolor=c["off"], lightcolor=c["surface"], darkcolor=c["surface"],
                    troughcolor=c["surface"], insertcolor=c["fg"], selectbackground=c["accent"], selectforeground=ON_ACCENT)
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["off"])
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["fg"])
    style.configure("Muted.TLabel", foreground=c["muted"])
    style.configure("TButton", background=c["surface"], foreground=c["fg"], bordercolor=c["off"], padding=4)
    style.configure("Big.TButton", padding=BIG_BUTTON_PADDING, font=BIG_BUTTON_FONT)
    style.configure("Title.TLabel", font=TITLE_FONT)
    style.map("TButton", background=[("active", HOVER), ("disabled", c["bg"])], foreground=[("disabled", c["off"])])
    style.configure("TEntry", fieldbackground=c["surface"], foreground=c["fg"])
    style.configure("TSpinbox", fieldbackground=c["surface"], foreground=c["fg"], arrowcolor=c["fg"])
    style.map("TEntry", fieldbackground=[("disabled", c["bg"])], foreground=[("disabled", c["off"])])
    for k in ("TCheckbutton", "TRadiobutton"):
        style.configure(k, background=c["bg"], foreground=c["fg"], indicatorbackground=c["surface"], indicatorforeground=c["accent"])
        style.map(k, background=[("active", c["bg"])], foreground=[("disabled", c["off"])], indicatorbackground=[("selected", c["surface"])])
    style.configure("Horizontal.TProgressbar", background=c["accent"], troughcolor=c["surface"], bordercolor=c["off"])
    style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["fg"], bordercolor=c["off"], rowheight=TREE_ROW_HEIGHT)
    style.configure("Treeview.Heading", background=c["bg"], foreground=c["fg"], bordercolor=c["off"])
    style.map("Treeview", background=[("selected", c["accent"])], foreground=[("selected", ON_ACCENT)])
    style.configure("Vertical.TScrollbar", background=c["surface"], troughcolor=c["bg"], bordercolor=c["bg"], arrowcolor=c["fg"])
