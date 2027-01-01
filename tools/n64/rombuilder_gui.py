"""Halo 64 ROM Builder: the Windows program around tools/n64/rombuilder.py.

One window: drop Halo's Xbox disc image (or its maps folder) on it, tick
the cartridges (and add Custom Edition maps for a cartridge of them: drop
their .map or .zip files on it), choose where they go (this computer, an SD
card or both: sd_card.py), Build. The build runs on a thread of
its own (each conversion a process: rombuilder.py), its progress and log
posted to the window through a queue. tkinterdnd2 gives the window its
drag and drop (without it, the buttons still choose); sv_ttk its look.
"""

import copy
import functools
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import sd_card
from .pc_input import PC_MAPS
from .rombuilder import (BuildError, Cancelled, CARTRIDGES, CUSTOM_MAP_LIMIT, MapSource, RomBuilder, default_work_folder, payload_root,
                         port_config)
from .version import VERSION

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # (no drag and drop: the buttons alone)
    TkinterDnD = None

TITLE = f"Halo 64 ROM Builder v{VERSION}"
CARTRIDGE_TEXT = {
    "multiplayer": ("Multiplayer", "halo-n64.z64", "Blood Gulch and twelve more maps, split screen for four, bots, Firefight"),
    "campaign": ("Campaign: Halo", "halo-campaign.z64", "the level \"Halo\" on a cartridge of its own"),
    "pc_expansion": ("PC Expansion", "halo-pc-expansion.z64",
                     "Halo PC's six maps with its weapons and vehicles, and six of the Xbox maps, on a cartridge of their "
                     "own; also needs your copy of Halo for PC"),
    "sd_maps": ("Maps on the SD card", "halo-sd.z64",
                "one ROM with all thirteen Xbox maps, and Halo PC's six when you give your copy of Halo for PC. Also writes "
                "the folder HALO64, a file for each map. Tick \"On an SD card\" below, or copy both to the top of the card "
                "yourself. Tried on a SummerCart64 only"),
    "custom": ("Custom Edition maps", "halo-custom-edition.z64",
               f"Halo Custom Edition multiplayer maps you add (up to {CUSTOM_MAP_LIMIT}) on a cartridge of their own"),
    "online": ("Online (Halo 64 Online)", "halo-online.z64",
               "the multiplayer maps played online, on an N64 with a SummerCart64 wired to your PC; also writes "
               "the Halo64Online folder with Halo 64 Link and the rest it needs (its README.txt says how)"),
}
FIRST_STEP = "Choose your cartridges and source files, then build."
OTHER_FOLDER = "Another folder…"
# what a Custom Edition map comes as
CE_FILES = (".map", ".zip")


def included(program, tools=False):
    """whether this copy can make a cartridge: run from the repository (its
    conversion tools chosen in the window), or a package that has the
    cartridge's program and, for maps that must be made Xbox maps first, the
    conversion tools (package_rombuilder.py). Else its box is greyed out"""
    root = payload_root()
    return root is None or ((root / "elf" / program).is_dir() and (not tools or (root / "ce-tools").is_dir()))


def custom_included():
    return included("custom", tools=True)


def online_included():
    return included("online")


def pc_expansion_included():
    return included("pc-expansion", tools=True)


def sd_maps_included():
    return included("map-packs")


def settings_path():
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) / "Halo64RomBuilder" if local else Path.home() / ".config" / "halo64-rombuilder"
    return base / "settings.json"


def load_settings():
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(values):
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(values, indent=1), encoding="utf-8")
    except OSError:
        pass


def default_output():
    documents = Path.home() / "Documents"
    return str((documents if documents.is_dir() else Path.home()) / "Halo 64")


def clock_text(fraction, elapsed):
    """the share done, the time so far, and the time left from both: rough,
    as the shares are, so only once a twentieth is done. The bar moves when a
    map is ready: until the first ones are it stands still for minutes, and
    the text says so (a player took that for a hang)"""
    text = f"{int(fraction * 100)}%    {elapsed // 60}:{elapsed % 60:02d}"
    if fraction < 0.05:
        if elapsed >= 30:
            text += "    the first maps take several minutes"
    elif elapsed >= 60 and fraction < 1.0:
        left = elapsed * (1.0 - fraction) / fraction
        text += f"    about {int(left / 60 + 0.5)} min left" if left >= 90 else "    about a minute left"
    return text


def box_text(text, most=1500):
    """a message for a box, which has no room for a long one: the rest is in
    the log"""
    if len(text) <= most:
        return text
    return text[:most].rsplit(" ", 1)[0] + " …\n\n(All of it: tick \"Show details\".)"


def open_folder(path):
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606 (the user's own folder)
    else:
        subprocess.Popen(["xdg-open", str(path)])


class OldFiles:
    """the list of old map files on the card, and the question"""

    def __init__(self, root, style, card, changes, then):
        self.rows, self.changes, self.result = changes.rows, changes, None
        self.ticks = [row.tick for row in changes.rows]
        self.then = {"build": " and build", "copy": " and copy", "": ""}[then]
        self.box = box = tk.Toplevel(root, highlightthickness=1, highlightbackground="#8a8a8a",
                                     bg=style.lookup("TFrame", "background") or "#1c1c1c")
        box.title("Old files on the card")
        box.transient(root)
        box.resizable(False, False)
        inner = ttk.Frame(box, padding=(20, 16))
        inner.pack(fill="both", expand=True)
        ttk.Label(inner, text="Old files on the card", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        if self.rows:
            ttk.Label(inner, text="The new ROM does not need these map files. Delete the ticked ones?" if then == "build" else
                      "Delete the ticked ones?").grid(row=1, column=0, sticky="w", pady=(4, 8))
            listing = ttk.Frame(inner)
            listing.grid(row=2, column=0, sticky="ew", pady=(0, 10))
            self.table = ttk.Treeview(listing, columns=("file", "size", "why"), show="headings", height=min(8, len(self.rows)),
                                      selectmode="none")
            for name, text, width, side in (("file", "File", 270, "w"), ("size", "Size", 80, "e"), ("why", "", 270, "w")):
                self.table.heading(name, text=text, anchor=side)
                self.table.column(name, width=width, anchor=side)
            for i, row in enumerate(self.rows):
                self.table.insert("", "end", iid=str(i), values=("", sd_card.size_text(row.found.size), "   " + row.why))
            self.table.grid(row=0, column=0)
            if len(self.rows) > 8:
                bar = ttk.Scrollbar(listing, orient="vertical", command=self.table.yview)
                bar.grid(row=0, column=1, sticky="ns")
                self.table.configure(yscrollcommand=bar.set)
            self.table.bind("<Button-1>", self.toggle)
        ttk.Label(inner, text="\n".join(sd_card.changes_text(card, changes)), wraplength=620, justify="left").grid(row=3, column=0, sticky="w", pady=(4, 14))
        buttons = ttk.Frame(inner)
        buttons.grid(row=4, column=0, sticky="e")
        self.names = [card.name_on(row.found.path) for row in self.rows]
        # (deleting is never what the Return key or the bright button does)
        self.delete_button = ttk.Button(buttons, command=lambda: self.close(True))
        self.keep_button = ttk.Button(buttons, text=(f"Keep them{self.then}" if self.rows else self.then[5:].capitalize() or "OK"),
                                      command=lambda: self.close(False))
        try:
            self.keep_button.configure(style="Accent.TButton")
        except tk.TclError:
            pass
        if self.rows:
            self.delete_button.pack(side="left")
        self.keep_button.pack(side="left", padx=8)
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=box.destroy)
        self.cancel_button.pack(side="left")
        box.bind("<Return>", lambda e: self.close(False))
        box.bind("<Escape>", lambda e: box.destroy())
        self.show()
        box.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - box.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + max(0, (root.winfo_height() - box.winfo_reqheight()) // 3)
        box.geometry(f"+{max(0, x)}+{max(0, y)}")

    def toggle(self, event):
        row = self.table.identify_row(event.y)
        # (one that a ROM may need stays)
        if row and not self.rows[int(row)].held:
            self.ticks[int(row)] = not self.ticks[int(row)]
            self.show()

    def show(self):
        for i, tick in enumerate(self.ticks):
            self.table.set(str(i), "file", ("☑  " if tick else "☐  ") + self.names[i])
        ticked = [row.found.size for row, tick in zip(self.rows, self.ticks) if tick]
        self.delete_button.configure(state="normal" if ticked else "disabled",
                                     text=f"Delete {len(ticked)} file{'s' * (len(ticked) != 1)} "
                                          f"({sd_card.size_text(sum(ticked))}){self.then}")

    def close(self, delete):
        self.result = [row for row, tick in zip(self.rows, self.ticks) if tick and delete]
        self.box.destroy()

    def answer(self):
        """the Rows whose files may go, or None: stop"""
        self.box.wait_visibility()
        self.box.grab_set()
        self.keep_button.focus_set()
        self.box.wait_window()
        return self.result


class App:
    # why the build button is off
    off = ""

    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.source = None
        self.pc_source = None
        # (run from the repository: the conversion tools of the PC maps and of the
        # Custom Edition maps, one folder, two before; a package has its own)
        self.ce_tools = tk.StringVar(value=(self.settings.get("ce_tools") or os.environ.get("N64_CE_TOOLS") or
                                            self.settings.get("pc_tools", "")) if payload_root() is None else "")
        self.custom_maps = [p for p in self.settings.get("custom_maps", []) if Path(p).is_file()]
        self.builder_thread = None
        self.cancel = threading.Event()
        self.messages = queue.Queue()
        self.started = None
        self.outputs = []
        # the SD card: its top folder, once chosen; the cards that are in; what
        # is on it, once looked at (sd_card.Card and Look); a number for each
        # look, so that an old one's result is known
        self.card_top = None
        self.card_volumes = []
        self.card_seen = None
        self.card_look = 0
        # finished ROMs that wait for the card: (their folder, the ROMs' names,
        # are they saved nowhere else)
        self.waiting = None

        self.fraction = 0.0

        root.title(TITLE)
        root.minsize(720, 480)
        root.geometry(self.settings.get("geometry", "760x700"))
        self.fit_to_screen()
        try:
            import sv_ttk
            sv_ttk.set_theme("dark")
        except ImportError:
            ttk.Style().theme_use("clam")
        self.style = ttk.Style()
        self.style.configure("Title.TLabel", font=("Segoe UI Semibold", 20))
        self.style.configure("Subtitle.TLabel", font=("Segoe UI", 10))
        self.style.configure("Section.TLabel", font=("Segoe UI Semibold", 12))
        self.style.configure("Small.TLabel", font=("Segoe UI", 9))
        self.style.configure("Build.TButton", font=("Segoe UI Semibold", 12), padding=(24, 8))

        outer = ttk.Frame(root, padding=(20, 16, 20, 12))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)

        # the header
        ttk.Label(outer, text="HALO 64", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(outer, style="Subtitle.TLabel", wraplength=700, justify="left",
                  text="Makes the Halo 64 cartridges for your Nintendo 64 or the ares emulator from your own copy of "
                       "Halo: Combat Evolved for the original Xbox, and Halo Custom Edition maps you add."
                  ).grid(row=1, column=0, sticky="w", pady=(0, 12))

        # sections 1 to 3 in a part that scrolls (with every cartridge and
        # its inputs shown they are taller than many screens, and the window
        # cut off the build button and the progress bar), the build and its
        # progress under it, always in sight
        outer.rowconfigure(2, weight=1)
        body = ttk.Frame(outer)
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, highlightthickness=0, bd=0, yscrollincrement=24,
                                bg=self.style.lookup("TFrame", "background") or "#1c1c1c")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(6, 0))
        self.canvas.configure(yscrollcommand=scrollbar.set)
        section = ttk.Frame(self.canvas)
        section.columnconfigure(0, weight=1)
        sections = self.canvas.create_window(0, 0, window=section, anchor="nw")
        section.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(sections, width=e.width))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind_all(sequence, self.wheel, add="+")

        # 1. Halo
        ttk.Label(section, text="1   Your Halo", style="Section.TLabel").grid(row=2, column=0, sticky="w")
        drop = tk.Frame(section, highlightthickness=2, highlightbackground="#5a5a5a", bd=0, height=110,
                        cursor="hand2")
        drop.grid(row=3, column=0, sticky="ew", pady=(6, 4))
        drop.columnconfigure(0, weight=1)
        self.drop = drop
        self.drop_text = tk.Label(drop, text="Drag your Halo Xbox disc image (.iso) or its maps folder here",
                                  font=("Segoe UI", 11), pady=10)
        self.drop_text.grid(row=0, column=0, pady=(18, 4))
        buttons = ttk.Frame(drop)
        buttons.grid(row=1, column=0, pady=(0, 14))
        ttk.Button(buttons, text="Choose disc image…", command=self.choose_image).pack(side="left", padx=6)
        ttk.Button(buttons, text="Choose maps folder…", command=self.choose_folder).pack(side="left", padx=6)
        # (a plain label: the theme keeps a ttk label's colour its own)
        self.source_label = tk.Label(section, text="", font=("Segoe UI", 10), wraplength=680, justify="left",
                                     anchor="w")
        self.source_label.grid(row=4, column=0, sticky="w", pady=(0, 10))
        self.match_drop_colours()

        # 2. the cartridges
        ttk.Label(section, text="2   Cartridges", style="Section.TLabel").grid(row=5, column=0, sticky="w")
        choices = ttk.Frame(section)
        choices.grid(row=6, column=0, sticky="ew", pady=(6, 10))
        self.choice = {}
        pc_included = pc_expansion_included()
        rows = {}
        row = 0
        for key, (name, file, description) in CARTRIDGE_TEXT.items():
            included = ((key != "pc_expansion" or pc_included) and (key != "custom" or custom_included()) and
                        (key != "online" or online_included()) and (key != "sd_maps" or sd_maps_included()))
            var = tk.BooleanVar(value=included and self.settings.get(key, key in ("multiplayer", "campaign")))
            self.choice[key] = var
            ttk.Checkbutton(choices, text=f"{name}   ({file})", variable=var, command=self.toggle_pc_inputs,
                            state="normal" if included else "disabled").grid(row=row, column=0, sticky="w")
            if not included:
                description += " (not in this download)"
            ttk.Label(choices, text=description, style="Small.TLabel", wraplength=640).grid(row=row + 1, column=0, sticky="w",
                                                                            padx=(28, 0), pady=(0, 6))
            # (each optional cartridge's own inputs under it)
            rows[key] = row + 2
            row += 3

        # The PC source is part of the optional cartridge's existing flow.
        self.pc_panel = ttk.Frame(choices, padding=(28, 4, 0, 6))
        self.pc_panel.grid(row=rows["pc_expansion"], column=0, sticky="ew")
        ttk.Label(self.pc_panel, text="Your Halo: Combat Evolved for PC", style="Section.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(self.pc_panel, text="Choose a PC retail ISO with loose maps, or the installed game's maps folder. "
                  "Installer-only discs: install your copy first, then choose its maps folder. The Custom Edition "
                  "cartridge, when the PC data is given, takes from it the shared textures no Xbox map has; Maps on the "
                  "SD card then has the PC maps too.",
                  style="Small.TLabel", wraplength=630).grid(row=1, column=0, sticky="w", pady=(2, 6))
        pc_buttons = ttk.Frame(self.pc_panel)
        pc_buttons.grid(row=2, column=0, sticky="w")
        ttk.Button(pc_buttons, text="Choose PC disc image…", command=self.choose_pc_image).pack(side="left", padx=(0, 12))
        ttk.Button(pc_buttons, text="Choose PC maps folder…", command=self.choose_pc_folder).pack(side="left")
        self.pc_source_label = ttk.Label(self.pc_panel, text="No PC source selected", style="Small.TLabel", wraplength=630)
        self.pc_source_label.grid(row=3, column=0, sticky="w", pady=(6, 0))
        if payload_root() is None:
            tools_row = ttk.Frame(self.pc_panel)
            tools_row.grid(row=4, column=0, sticky="ew", pady=(6, 0))
            ttk.Label(tools_row, text="Local conversion tools:", style="Small.TLabel").pack(side="left")
            ttk.Entry(tools_row, textvariable=self.ce_tools, width=36).pack(side="left", padx=6)
            ttk.Button(tools_row, text="Browse…", command=self.choose_ce_tools).pack(side="left")

        # the Custom Edition maps: a list, added by button or dropped
        self.custom_panel = ttk.Frame(choices, padding=(28, 4, 0, 6))
        self.custom_panel.grid(row=rows["custom"], column=0, sticky="ew")
        self.custom_panel.columnconfigure(0, weight=1)
        ttk.Label(self.custom_panel, text="Your Custom Edition maps", style="Section.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(self.custom_panel, style="Small.TLabel", wraplength=660,
                  text="Add Halo Custom Edition multiplayer maps (.map files, or the .zip files maps come in), or "
                       "drag them onto this window. Each is made an Xbox map with your Xbox maps' tags filling in "
                       "Custom Edition's shared ones; maps their authors protected can't be converted.").grid(
            row=1, column=0, sticky="w", pady=(2, 6))
        listing = ttk.Frame(self.custom_panel)
        listing.grid(row=2, column=0, sticky="ew")
        listing.columnconfigure(0, weight=1)
        self.custom_list = tk.Listbox(listing, height=4, selectmode="extended", activestyle="none",
                                      font=("Segoe UI", 9), bd=0, highlightthickness=1)
        self.custom_list.grid(row=0, column=0, sticky="ew")
        # (in the theme's colours: a plain tk widget keeps its own)
        background = self.style.lookup("TFrame", "background") or "#1c1c1c"
        foreground = self.style.lookup("TLabel", "foreground") or "#ffffff"
        self.custom_list.configure(bg=background, fg=foreground, selectbackground="#2f5f86",
                                   selectforeground=foreground, highlightbackground="#5a5a5a")
        custom_buttons = ttk.Frame(listing)
        custom_buttons.grid(row=0, column=1, sticky="n", padx=(8, 0))
        ttk.Button(custom_buttons, text="Add maps…", command=self.choose_custom_maps).pack(fill="x")
        ttk.Button(custom_buttons, text="Remove", command=self.remove_custom_maps).pack(fill="x", pady=(4, 0))
        ttk.Button(custom_buttons, text="Clear", command=self.clear_custom_maps).pack(fill="x", pady=(4, 0))
        self.custom_label = ttk.Label(self.custom_panel, text="", style="Small.TLabel", wraplength=630)
        self.custom_label.grid(row=3, column=0, sticky="w", pady=(6, 0))
        if payload_root() is None:
            ce_row = ttk.Frame(self.custom_panel)
            ce_row.grid(row=4, column=0, sticky="ew", pady=(6, 0))
            ttk.Label(ce_row, text="Local conversion tools:", style="Small.TLabel").pack(side="left")
            ttk.Entry(ce_row, textvariable=self.ce_tools, width=36).pack(side="left", padx=6)
            ttk.Button(ce_row, text="Browse…", command=self.choose_ce_tools).pack(side="left")
        self.show_custom_maps()
        self.toggle_pc_inputs()

        # 3. where they go: this computer, an SD card, or both
        ttk.Label(section, text="3   Save the ROMs", style="Section.TLabel").grid(row=7, column=0, sticky="w")
        where = ttk.Frame(section)
        where.grid(row=8, column=0, sticky="ew", pady=(6, 12))
        where.columnconfigure(0, weight=1)
        self.on_computer = tk.BooleanVar(value=self.settings.get("on_computer", True))
        self.on_card = tk.BooleanVar(value=self.settings.get("on_card", False))
        ttk.Checkbutton(where, text="On this computer", variable=self.on_computer, command=self.show_places).grid(
            row=0, column=0, sticky="w")
        self.computer_panel = ttk.Frame(where, padding=(28, 2, 0, 6))
        self.computer_panel.grid(row=1, column=0, sticky="ew")
        self.computer_panel.columnconfigure(0, weight=1)
        self.output = tk.StringVar(value=self.settings.get("output", default_output()))
        ttk.Entry(self.computer_panel, textvariable=self.output).grid(row=0, column=0, sticky="ew")
        ttk.Button(self.computer_panel, text="Browse…", command=self.choose_output).grid(row=0, column=1, padx=(8, 0))
        ttk.Checkbutton(where, text="On an SD card", variable=self.on_card, command=self.card_ticked).grid(
            row=2, column=0, sticky="w")
        self.card_panel = ttk.Frame(where, padding=(28, 2, 0, 0))
        self.card_panel.grid(row=3, column=0, sticky="ew")
        self.card_panel.columnconfigure(0, weight=1)
        self.card_name = tk.StringVar()
        self.card_list = ttk.Combobox(self.card_panel, textvariable=self.card_name, state="readonly", postcommand=self.find_cards)
        self.card_list.grid(row=0, column=0, sticky="ew")
        self.card_list.bind("<<ComboboxSelected>>", self.card_chosen)
        self.check_button = ttk.Button(self.card_panel, text="Check card…", command=self.check_card)
        self.check_button.grid(row=0, column=1, padx=(8, 0))
        # (with a card chosen: its state, its folders)
        self.card_details = ttk.Frame(self.card_panel)
        self.card_details.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.card_details.columnconfigure(1, weight=1)
        self.card_state = tk.Label(self.card_details, text="", font=("Segoe UI", 10), wraplength=640, justify="left", anchor="w",
                                   bg=self.style.lookup("TFrame", "background") or "#1c1c1c")
        self.card_state.grid(row=0, column=0, columnspan=3, sticky="w")
        self.card_text = ttk.Label(self.card_details, text="", style="Small.TLabel", wraplength=640, justify="left")
        self.card_text.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self.card_folders = {}
        for row, (key, name, first) in enumerate((("card_roms", "ROMs in", ""), ("card_maps", "Maps in", sd_card.FOLDER)), 2):
            # (the folders on the card are remembered, the card is not)
            value = tk.StringVar(value=self.settings.get(key, first))
            parts = (ttk.Label(self.card_details, text=name), ttk.Entry(self.card_details, textvariable=value),
                     ttk.Button(self.card_details, text="Browse…", command=lambda k=key: self.choose_card_folder(k)))
            for sequence in ("<Return>", "<FocusOut>"):
                parts[1].bind(sequence, lambda e: self.look_at_card())
            for column, part in enumerate(parts):
                part.grid(row=row, column=column, sticky="ew", padx=(10 * (column > 0), 0), pady=2)
            self.card_folders[key] = (value, parts)
        ttk.Label(section, style="Small.TLabel", wraplength=680, justify="left",
                  text="No Halo files come with this program: it converts your own copy.").grid(
            row=9, column=0, sticky="w", pady=(0, 4))

        # build, progress, details: under the sections, always in sight
        bottom = ttk.Frame(outer)
        bottom.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        bottom.columnconfigure(0, weight=1)
        actions = ttk.Frame(bottom)
        actions.grid(row=0, column=0, sticky="ew")
        actions.columnconfigure(2, weight=1)
        self.build_button = ttk.Button(actions, text="Build ROMs", style="Build.TButton", command=self.build)
        try:
            self.build_button.configure(style="Accent.TButton")
        except tk.TclError:
            pass
        self.build_button.grid(row=0, column=0, sticky="w")
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self.cancel_build, state="disabled")
        self.cancel_button.grid(row=0, column=1, padx=(10, 0))
        self.open_button = ttk.Button(actions, text="Open folder", command=self.open_output)
        self.open_button.grid(row=0, column=3, sticky="e")
        self.open_button.grid_remove()
        # (for finished ROMs that the card has not)
        self.waiting_buttons = ttk.Frame(actions)
        self.waiting_buttons.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.again_button = ttk.Button(self.waiting_buttons, text="Try again", command=self.check_card)
        self.again_button.pack(side="left")
        self.save_button = ttk.Button(self.waiting_buttons, text="Save on this computer…", command=self.save_waiting)
        self.drop_button = ttk.Button(self.waiting_buttons, text="Delete them", command=self.drop_waiting)
        self.waiting_buttons.grid_remove()
        self.progress = ttk.Progressbar(bottom, mode="determinate", maximum=1000)
        self.progress.grid(row=1, column=0, sticky="ew", pady=(12, 4))
        status = ttk.Frame(bottom)
        status.grid(row=2, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)
        self.step = ttk.Label(status, text=FIRST_STEP, style="Small.TLabel", wraplength=680, justify="left")
        self.step.grid(row=0, column=0, sticky="w")
        self.clock = ttk.Label(status, text="", style="Small.TLabel")
        self.clock.grid(row=0, column=1, sticky="e")
        self.details_shown = tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom, text="Show details", variable=self.details_shown,
                        command=self.toggle_details).grid(row=3, column=0, sticky="w", pady=(6, 0))
        logs = ttk.Frame(bottom)
        logs.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        logs.columnconfigure(0, weight=1)
        logs.rowconfigure(0, weight=1)
        self.log_frame = logs
        self.log = tk.Text(logs, height=10, wrap="none", font=("Consolas", 9), state="disabled", bd=0)
        scroll = ttk.Scrollbar(logs, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        logs.grid_remove()

        # drag and drop: on the drop box and anywhere on the window
        if TkinterDnD is not None:
            for widget in (root, drop, self.drop_text):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self.dropped)
                widget.dnd_bind("<<DropEnter>>", lambda e: self.highlight(True))
                widget.dnd_bind("<<DropLeave>>", lambda e: self.highlight(False))
        else:
            self.drop_text.configure(text="Choose your Halo Xbox disc image (.iso) or its maps folder")
        for widget in (drop, self.drop_text):
            widget.bind("<Button-1>", lambda e: self.choose_image())

        root.protocol("WM_DELETE_WINDOW", self.close)
        if self.settings.get("source") and Path(self.settings["source"]).exists():
            self.set_source(self.settings["source"], quiet=True)
        if self.settings.get("pc_source") and self.pc_data_used():
            self.set_pc_source(self.settings["pc_source"], quiet=True)
        if self.on_card.get():
            self.find_cards()
        self.show_places()
        kept = sd_card.kept_builds()
        if kept:
            self.wait_for_card(*kept[-1], True, "The finished ROMs of your last build are not on a card yet.")
        self.root.after(100, self.poll)
        self.root.after(2000, self.watch_cards)

    # ---------- the source

    def match_drop_colours(self):
        background = self.style.lookup("TFrame", "background") or "#1c1c1c"
        foreground = self.style.lookup("TLabel", "foreground") or "#ffffff"
        self.drop.configure(bg=background)
        self.drop_text.configure(bg=background, fg=foreground)
        self.source_label.configure(bg=background, fg=foreground)

    def highlight(self, on):
        self.drop.configure(highlightbackground="#4cc2ff" if on else "#5a5a5a")
        return "copy"

    def dropped(self, event):
        self.highlight(False)
        paths = self.root.tk.splitlist(event.data)
        # (Custom Edition maps and their .zip files: the custom cartridge's;
        # anything else: Halo's Xbox disc image or maps folder)
        custom = [p for p in paths if Path(p).is_file() and Path(p).suffix.lower() in CE_FILES]
        if custom:
            self.add_custom_maps(custom)
        elif paths:
            self.set_source(paths[0])
        return "copy"

    def choose_image(self):
        if self.busy():
            return
        path = filedialog.askopenfilename(title="Your Halo: Combat Evolved Xbox disc image",
                                          filetypes=[("Xbox disc images", "*.iso *.xiso"), ("All files", "*.*")])
        if path:
            self.set_source(path)

    def choose_folder(self):
        if self.busy():
            return
        path = filedialog.askdirectory(title="Halo's maps folder (from the Xbox disc)")
        if path:
            self.set_source(path)

    def set_source(self, path, quiet=False):
        if self.busy():
            return
        try:
            source = MapSource(path)
            try:
                source.validate(["ui", "a30", "bloodgulch"])
            finally:
                source.close()
        except (BuildError, ValueError, OSError) as error:
            self.source = None
            if not quiet:
                self.show_source(f"✖  {error}", False)
            return
        needed = {"ui", "a30", "bloodgulch"}
        missing = source.missing(sorted(needed))
        source.close()
        if missing:
            self.source = None
            self.show_source(f"✖  {Path(path).name}: no {', '.join(missing)} map -- Halo 64 needs Halo: Combat "
                             "Evolved for the original Xbox", False)
            return
        self.source = str(path)
        self.show_source(f"✔  {Path(path).name}: {source.describe()}", True)
        self.drop_text.configure(text=Path(path).name)

    def show_source(self, text, good):
        self.source_label.configure(text=text, fg="#6ccb5f" if good else "#ff6b6b")

    def pc_data_used(self):
        """whether a ticked cartridge takes Halo PC's data: PC Expansion (it
        needs it), the maps on the SD card (Halo PC's six too) and the Custom
        Edition cartridge (its shared textures no Xbox map has)"""
        return any(self.choice[key].get() for key in ("pc_expansion", "sd_maps", "custom"))

    def toggle_pc_inputs(self):
        if not hasattr(self, "pc_panel") or not hasattr(self, "custom_panel"):
            return
        if hasattr(self, "waiting_buttons"):
            self.show_places()
        shown = 0
        for wanted, panel in ((self.pc_data_used(), self.pc_panel), (self.choice["custom"].get(), self.custom_panel)):
            if wanted:
                panel.grid()
                shown += 1
            else:
                panel.grid_remove()
        if shown:
            # (room for the optional inputs, as the screen allows: the
            # sections scroll, the build button and progress stay in sight)
            height = min(760 + 170 * shown, self.root.winfo_screenheight() - 80)
            self.root.geometry(f"{max(760, self.root.winfo_width())}x{max(height, self.root.winfo_height())}")
            self.fit_to_screen()

    # ---------- the window

    def fit_to_screen(self):
        """the window no taller or wider than the screen (less the taskbar's
        room), and on it: a saved size from a bigger screen, or the
        optional inputs' growth"""
        self.root.update_idletasks()
        width, height = self.root.winfo_width(), self.root.winfo_height()
        if width <= 1 or height <= 1:
            # (not yet shown: the size asked for)
            size = self.root.geometry().split("+")[0]
            width, height = (int(n) for n in size.split("x"))
        most_width, most_height = self.root.winfo_screenwidth() - 40, self.root.winfo_screenheight() - 80
        if width > most_width or height > most_height:
            self.root.geometry(f"{min(width, most_width)}x{min(height, most_height)}+20+20")

    def wheel(self, event):
        """the mouse wheel scrolls the sections when the pointer is over them
        (the Custom Edition list and the log scroll themselves)"""
        widget = event.widget
        if not isinstance(widget, tk.Misc) or isinstance(widget, (tk.Listbox, tk.Text)):
            return
        if not str(widget).startswith(str(self.canvas)):
            return
        first, last = self.canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return
        if event.num == 4 or event.delta > 0:
            self.canvas.yview_scroll(-1, "units")
        elif event.num == 5 or event.delta < 0:
            self.canvas.yview_scroll(1, "units")

    # ---------- the Custom Edition maps

    def choose_custom_maps(self):
        if self.busy():
            return
        paths = filedialog.askopenfilenames(title="Halo Custom Edition maps",
                                            filetypes=[("Custom Edition maps", "*.map *.zip"), ("All files", "*.*")])
        if paths:
            self.add_custom_maps(paths)

    def add_custom_maps(self, paths):
        if self.busy():
            return
        known = {str(Path(p).resolve()).lower() for p in self.custom_maps}
        for path in paths:
            if str(Path(path).resolve()).lower() not in known:
                self.custom_maps.append(str(path))
                known.add(str(Path(path).resolve()).lower())
        if self.choice["custom"].get() is False and custom_included():
            self.choice["custom"].set(True)
            self.toggle_pc_inputs()
        self.show_custom_maps()

    def remove_custom_maps(self):
        if self.busy():
            return
        for index in reversed(self.custom_list.curselection()):
            del self.custom_maps[index]
        self.show_custom_maps()

    def clear_custom_maps(self):
        if self.busy():
            return
        self.custom_maps = []
        self.show_custom_maps()

    def show_custom_maps(self):
        """the list, each map checked as it is shown (a Custom Edition
        multiplayer map, not protected)"""
        from .ce_prepare import CEPrepareError, read_ce_map
        from .rombuilder import zip_maps
        self.custom_list.delete(0, "end")
        problems = 0
        for path in map(Path, self.custom_maps):
            try:
                if path.suffix.lower() == ".zip":
                    count = len(zip_maps(path))
                    text = f"✔  {path.name}  ({count} map{'s' if count != 1 else ''} inside)"
                else:
                    text = f"✔  {path.name}  (\"{read_ce_map(path)[0]}\")"
            except (BuildError, CEPrepareError, OSError) as error:
                text = f"✖  {path.name}: {error}"
                problems += 1
            self.custom_list.insert("end", text)
        if not self.custom_maps:
            self.custom_label.configure(text="No Custom Edition maps added yet")
        else:
            self.custom_label.configure(text=f"{len(self.custom_maps)} file{'s' if len(self.custom_maps) != 1 else ''}"
                                        + (f"; {problems} can't be used (remove {'it' if problems == 1 else 'them'})"
                                           if problems else ""))

    def choose_ce_tools(self):
        if self.busy():
            return
        path = filedialog.askdirectory(title="Invader's tools and ogg2wav (tools/n64/invader_lite)")
        if path:
            self.ce_tools.set(path)

    def choose_pc_image(self):
        if self.busy():
            return
        path = filedialog.askopenfilename(title="Your Halo: Combat Evolved PC retail disc image",
                                         filetypes=[("PC disc images", "*.iso"), ("All files", "*.*")])
        if path:
            self.set_pc_source(path)

    def choose_pc_folder(self):
        if self.busy():
            return
        path = filedialog.askdirectory(title="Halo PC's installed maps folder")
        if path:
            self.set_pc_source(path)

    def set_pc_source(self, path, quiet=False):
        if self.busy():
            return
        from .pc_input import PCMapSource, PC_MAPS
        try:
            source = PCMapSource(path)
            try:
                source.validate([*PC_MAPS, "ui"])
                names = source.names()
                description = f"{Path(path).name}: {len(names)} PC maps"
                if "bitmaps" not in names:
                    # (not required for the PC Expansion; the Custom Edition
                    # cartridge takes its shared textures from it)
                    description += "; no bitmaps.map: the Custom Edition cartridge keeps its stand-in textures"
            finally:
                source.close()
        except (ValueError, OSError) as error:
            self.pc_source = None
            self.pc_source_label.configure(text=f"✖  {error}")
            return
        self.pc_source = str(path)
        self.pc_source_label.configure(text=f"✔  {description}")

    # ---------- where the ROMs go

    def choose_output(self):
        path = filedialog.askdirectory(title="Save the ROMs in", initialdir=self.output.get() or None)
        if path:
            self.output.set(path)

    def show_places(self):
        """step 3's inputs: each only when what needs it is ticked or chosen"""
        def show(widget, wanted):
            (widget.grid if wanted else widget.grid_remove)()

        card = self.on_card.get()
        show(self.computer_panel, self.on_computer.get())
        show(self.card_panel, card)
        for widget in (self.card_details, self.check_button):
            show(widget, card and self.card_top)
        for part in self.card_folders["card_maps"][1]:
            show(part, self.choice["sd_maps"].get())
        if not self.card_top:
            self.card_name.set("Choose your card" if self.card_volumes else "Put the card in")
        if self.card_top:
            self.show_card()
        # why the build is off, in one sentence
        off = "" if card or self.on_computer.get() else "Tick where to save the ROMs: on this computer, on an SD card, or both."
        if not off and self.choice["online"].get() and not self.on_computer.get():
            off = "The Online cartridge needs \"On this computer\": its folder is for this computer."
        if not off and card and not self.card_top:
            off = f"{'Choose your card' if self.card_volumes else 'Put the card in'}, or untick \"On an SD card\"."
        if not self.busy():
            self.build_button.configure(state="disabled" if off else "normal")
            if off or self.step.cget("text") == self.off:
                self.step.configure(text=off or (self.waiting_text if self.waiting else FIRST_STEP))
        self.off = off

    # ---------- the SD card

    def card_ticked(self):
        self.find_cards()
        self.show_places()
        self.scroll_to_places()

    def scroll_to_places(self):
        """step 3 is the last: what has just come up there is in sight"""
        self.root.update_idletasks()
        self.canvas.yview_moveto(1.0)

    def find_cards(self):
        """the list: the cards that are in, and any other folder"""
        try:
            self.card_volumes = sd_card.cards()
        except OSError:
            self.card_volumes = []
        self.card_list.configure(values=[*(v.label() for v in self.card_volumes), OTHER_FOLDER])

    def watch_cards(self):
        """a card put in shows by itself, as long as none is chosen"""
        if self.on_card.get() and not self.card_top and not self.busy():
            self.find_cards()
            self.show_places()
        self.root.after(2000, self.watch_cards)

    def card_chosen(self, _event=None):
        index = self.card_list.current()
        self.card_list.selection_clear()
        if self.busy():
            return
        if 0 <= index < len(self.card_volumes):
            self.set_card(self.card_volumes[index].top, self.card_volumes[index].label())
            return
        path = filedialog.askdirectory(title="The card's top folder")
        card = sd_card.card_around(path) if path else None
        if card:
            # (a folder on the card: that is where the ROMs go)
            self.set_card(card.top, card.label(), Path(path).resolve().relative_to(card.top))
        elif path:
            self.set_card(Path(path), str(Path(path)))
        else:
            self.card_name.set(self.card_label if self.card_top else "")
            self.show_places()

    def set_card(self, top, label, roms=None):
        folders = self.folders_on_card()
        if roms:
            folders["card_roms"] = roms
        self.card_top, self.card_label, self.card_seen = Path(top), label, None
        self.card_name.set(label)
        for key, (value, _) in self.card_folders.items():
            # (shown with the card's own path before them)
            value.set(str(self.card_top / folders.get(key, sd_card.FOLDER if key == "card_maps" else "")))
        self.show_places()
        self.scroll_to_places()
        self.look_at_card()

    def folders_on_card(self):
        """{"card_roms", "card_maps": the folder from the card's top}, those
        that can be one"""
        folders = {}
        for key, (value, _) in self.card_folders.items():
            try:
                folders[key] = sd_card.folder_on(self.card_top or Path(), value.get())
            except BuildError:
                pass
        return folders

    def choose_card_folder(self, key):
        value = self.card_folders[key][0]
        path = filedialog.askdirectory(title="A folder on the card", initialdir=value.get() or str(self.card_top))
        if path:
            value.set(str(Path(path)))
            self.look_at_card()

    def the_card(self):
        """what makes the chosen card with its folders (sd_card.Card, or a
        CardError), for a thread: the window's fields are read here"""
        return functools.partial(sd_card.Card, self.card_top, self.card_folders["card_roms"][0].get(),
                                 self.card_folders["card_maps"][0].get())

    def roms(self):
        """(the ticked cartridges' ROMs, the maps that the one with its maps
        on the card has)"""
        ticked = [key for key, var in self.choice.items() if var.get()]
        maps = [*port_config()["maps"], *(PC_MAPS if self.pc_source else [])] if "sd_maps" in ticked else []
        return [CARTRIDGES[key]["rom"] for key in ticked], maps

    def look_at_card(self):
        """what is on the card, read on a thread: show_card() has it then"""
        self.card_look += 1
        self.card_seen = None
        number = self.card_look
        if self.busy() or not self.card_top:
            return
        the_card = self.the_card()
        self.show_card()

        def look():
            try:
                card = the_card()
                self.messages.put(("card", (number, (card, card.look(whole=False)))))
            except (BuildError, OSError) as error:
                self.messages.put(("card", (number, str(error))))

        threading.Thread(target=look, daemon=True).start()

    def show_card(self):
        """the card's state in a line, and what the build will do there"""
        seen = self.card_seen
        if seen is None or isinstance(seen, str):
            self.card_state.configure(text=f"✖  {seen}" if seen else "Looking at the card…",
                                      fg="#ff6b6b" if seen else self.style.lookup("TLabel", "foreground") or "#ffffff")
            self.card_text.configure(text="")
            return
        card, look = seen
        roms, maps = self.roms()
        self.card_state.configure(text=f"✔  {sd_card.size_text(look.free)} free", fg="#6ccb5f")
        # (what a build would do: the Card itself stays as it is)
        card = copy.copy(card)
        try:
            card.make_way(look, roms, maps)
        except BuildError as error:
            self.card_text.configure(text=str(error))
            return
        changes = card.changes(look, roms, maps)
        lines = [card.note] if card.note else []
        count = len(changes.replaced) + len(changes.rows)
        if count:
            lines.append(f"{count} map file{'s of earlier builds are' if count > 1 else ' of an earlier build is'} on it. You are "
                         "asked before one is deleted.")
        if changes.roms:
            lines.append(f"{' and '.join(changes.roms)} on the card {'are' if len(changes.roms) > 1 else 'is'} replaced. The old "
                         f"one{'s stay' if len(changes.roms) > 1 else ' stays'} until the new one is copied and checked.")
        self.card_text.configure(text="\n".join([*lines, "Leave the card in until the build is done."]))

    def check_card(self):
        """without a build: the finished ROMs that wait for the card, or those
        in this computer's folder, copied to the card where it has not the same,
        and its old files"""
        if self.busy() or not self.card_top:
            if not self.busy():
                self.on_card.set(True)
                self.show_places()
                messagebox.showinfo(TITLE, "Put the card in and choose it under \"On an SD card\".")
            return
        if self.waiting:
            source, roms, _ = self.waiting
        else:
            source = Path(self.on_computer.get() and self.output.get().strip() or ".")
            if not self.may_save_in(source):
                return
            roms = [name for name in self.roms()[0] if self.on_computer.get() and (source / name).is_file()]
        self.start_card(source, roms, None)

    def may_save_in(self, folder):
        """a folder for the ROMs is not one where finished ROMs wait for a card"""
        try:
            sd_card.check_output(folder)
        except BuildError as error:
            messagebox.showinfo(TITLE, str(error))
            return False
        return True

    def start_card(self, source, roms, build):
        """the card read to the end on a thread, then the question if there is
        one (asked()). build: what starts the build then, or None: the copy"""
        maps, the_card = self.roms()[1], self.the_card()
        output = self.output.get().strip() if self.on_computer.get() else ""

        def look():
            card = the_card()
            if build and output:
                card.check_apart(output)
            card.check_writable()
            new = card.wanted(source, roms)[1] if build is None else None
            seen = card.look(True, lambda f, text: self.messages.put(("progress", (f, text))), self.cancel)
            if build:
                card.make_way(seen, roms, maps)
                card.check_start(seen, roms, maps)
            else:
                card.check_free(seen, roms, new)
            return "asked", (card, seen, card.changes(seen, roms, maps if new is None else new, new), source, roms, build)

        self.begin()
        self.run(look)

    def asked(self, card, look, changes, source, roms, build):
        self.card_seen = (card, look)
        delete = []
        if changes.question or not build and changes.rows:
            delete = OldFiles(self.root, self.style, card, changes, "build" if build else "copy" if roms else "").answer()
            if delete is None:
                self.finished(False, "Stopped. Nothing was changed.")
                return
        elif not build and not roms:
            good = sum(f.state == sd_card.GOOD for f in look.files)
            self.finished(True, f"The card is good: {good} map file{'s' * (good != 1)} checked, no old ones." if look.complete else
                          f"{good} map file{'s' * (good != 1)} checked and good. Not all of the card could be read, so there may be old ones.")
            return
        if build:
            build(card, delete)
        else:
            self.begin()
            self.run(lambda: self.copy_to_card(card, source, roms, delete))

    def copy_to_card(self, card, source, roms, delete, start=0.0):
        """(on the thread) the copy; the message that ends it"""
        def progress(fraction, text):
            self.messages.put(("progress", (start + (1.0 - start) * fraction, text)))
        try:
            return "copied", (source, card.copy(source, roms, delete, log=lambda text: self.messages.put(("log", text)),
                                                progress=progress, cancel=self.cancel))
        except Cancelled:
            return "not copied", (source, roms, "Stopped.")
        except BuildError as error:
            return "not copied", (source, roms, f"{error}.")

    def wait_for_card(self, source, roms, alone, text):
        """finished ROMs that the card has not: what one can do"""
        self.waiting = (Path(source), roms, alone)
        self.waiting_text = text + (" The finished ROMs are kept until you copy or save them." if alone else
                                    " The ROMs are saved on this computer. \"Try again\" or \"Check card…\" copies them.")
        self.waiting_buttons.grid()
        for button in (self.save_button, self.drop_button):
            button.pack_forget()
            if alone:
                button.pack(side="left", padx=(8, 0))
        self.step.configure(text=self.waiting_text)

    def no_waiting(self):
        self.waiting = None
        self.waiting_buttons.grid_remove()

    def save_waiting(self):
        if self.busy() or not self.waiting:
            return
        path = filedialog.askdirectory(title="Save the ROMs in", initialdir=self.output.get() or None)
        if not path:
            return
        source, roms, _ = self.waiting

        def save():
            sd_card.save_kept(source, roms, path, lambda f, text: self.messages.put(("progress", (f, text))))
            sd_card.drop_kept(source)
            return "saved", Path(path)

        self.begin()
        self.run(save)

    def drop_waiting(self):
        if self.busy() or not self.waiting:
            return
        folder, roms, _ = self.waiting
        maps = len(list((folder / sd_card.SD_FOLDER).glob("*.h64")))
        what = " and ".join(roms) + (f" with {maps} map files" if maps else "")
        if messagebox.askyesno(TITLE, f"Delete {what}? They are saved nowhere else: you would have to build them again.",
                               default="no"):
            sd_card.drop_kept(folder)
            self.no_waiting()
            self.step.configure(text=FIRST_STEP)

    def open_output(self):
        target = Path(self.output.get())
        if target.is_dir():
            open_folder(target)

    # ---------- the build

    def busy(self):
        return self.builder_thread is not None and self.builder_thread.is_alive()

    def build(self):
        if self.busy():
            return
        if not self.source:
            messagebox.showinfo(TITLE, "First choose your Halo Xbox disc image, or its maps folder.")
            return
        cartridges = [key for key, var in self.choice.items() if var.get()]
        if not cartridges:
            messagebox.showinfo(TITLE, "Tick at least one cartridge to build.")
            return
        if "pc_expansion" in cartridges and not self.pc_source:
            messagebox.showinfo(TITLE, "Choose your Halo PC retail disc image or installed maps folder for the PC Expansion cartridge.")
            return
        if "custom" in cartridges and not self.custom_maps:
            messagebox.showinfo(TITLE, "Add your Custom Edition maps (.map or .zip files) for the Custom Edition cartridge.")
            return
        output = self.output.get().strip() if self.on_computer.get() else None
        if self.on_computer.get() and not output:
            messagebox.showinfo(TITLE, "Choose a folder for the ROMs.")
            return
        if output and not self.may_save_in(output):
            return
        if self.on_card.get() and not self.card_top:
            messagebox.showinfo(TITLE, "Put the card in and choose it under \"On an SD card\".")
            return
        if not self.enough_room(output, cartridges):
            return
        given_up = None
        if self.waiting and self.waiting[2]:
            given_up = self.waiting[0]
            if not messagebox.askyesno(TITLE, f"The finished ROMs of your last build ({', '.join(self.waiting[1])}) are saved "
                                       "nowhere else. Delete them and build again?", default="no"):
                return
        self.remember()
        pc_source = self.pc_source if self.pc_data_used() else None
        arguments = (self.source, output, cartridges, pc_source, list(self.custom_maps) if "custom" in cartridges else None,
                     self.ce_tools.get().strip() or None)
        if self.on_card.get():
            self.clear_log()
            self.start_card(None, self.roms()[0], lambda card, delete: self.start_build(given_up, *arguments, (card, delete)))
        else:
            self.start_build(given_up, *arguments)

    def enough_room(self, output, cartridges):
        """or the player's yes to a build on a disk that may be too full"""
        try:
            # (without a folder the ROMs wait in the work folder for the card)
            builder = RomBuilder(self.source, output or default_work_folder(), cartridges, log=self.append_log,
                                 pc_source=self.pc_source if self.pc_data_used() else None,
                                 custom_maps=list(self.custom_maps) if "custom" in cartridges else None,
                                 ce_tools=self.ce_tools.get().strip() or None)
            try:
                short = builder.short_of_room()
            finally:
                builder.source.close()
        except (BuildError, ValueError, OSError):
            # (the build says what is wrong)
            return True
        return not short or messagebox.askyesno(TITLE, f"{short}\n\nBuild anyway? If the disk gets full, the build stops. "
                                                "It leaves no half-written ROM.", default="no")

    def start_build(self, given_up, *arguments):
        # (not before the card's look and its question: these can stop the build.
        # Only those that the player said yes to: others can wait by now)
        if given_up:
            sd_card.drop_kept(given_up)
        self.no_waiting()
        self.begin()
        self.clear_log()
        self.builder_thread = threading.Thread(target=self.run_build, args=arguments, daemon=True)
        self.builder_thread.start()

    def begin(self):
        """the window while a thread works"""
        self.cancel.clear()
        self.outputs = []
        self.fraction = 0.0
        self.progress.configure(value=0)
        self.open_button.grid_remove()
        self.build_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        for button in (self.check_button, self.again_button, self.save_button, self.drop_button):
            button.configure(state="disabled")
        self.started = time.time()

    def run(self, work):
        """work() on a thread; it returns the message that it ends with"""
        def thread():
            try:
                self.messages.put(work())
            except Cancelled:
                self.messages.put(("cancelled", None))
            except (BuildError, OSError) as error:
                self.messages.put(("card failed", str(error)))
            except Exception as error:  # noqa: BLE001 (shown to the player)
                import traceback
                self.messages.put(("log", traceback.format_exc()))
                self.messages.put(("card failed", f"{type(error).__name__}: {error}"))

        self.builder_thread = threading.Thread(target=thread, daemon=True)
        self.builder_thread.start()

    def run_build(self, source, output, cartridges, pc_source=None, custom_maps=None, ce_tools=None, to_card=None):
        def log(text):
            self.messages.put(("log", text))

        # (the copy to a card is the bar's last piece)
        share = 0.97 if to_card else 1.0

        def progress(fraction, step):
            self.messages.put(("progress", (fraction * share, step)))

        kept = None
        try:
            if not output:
                output = kept = sd_card.new_kept(default_work_folder(), [CARTRIDGES[c]["rom"] for c in cartridges])
            builder = RomBuilder(source, output, cartridges, log=log, progress=progress, cancel=self.cancel, pc_source=pc_source,
                                 custom_maps=custom_maps, ce_tools=ce_tools,
                                 **({"maps_folder": to_card[0].maps_folder, "to_card": True} if to_card else {}))
            made = builder.run()
            if to_card and builder.beside:
                self.messages.put(("built", (made, list(builder.notes))))
                self.messages.put(("card failed", builder.not_for_card() + " Then \"Check card…\" copies them."))
            elif to_card:
                roms = [Path(p).name for p in made if Path(p).suffix == ".z64"]
                if kept:
                    kept = None
                    sd_card.keep(Path(output))
                result = self.copy_to_card(to_card[0], Path(output), roms, to_card[1], share)
                self.messages.put(("built", (made, list(builder.notes))))
                self.messages.put(result)
            else:
                self.messages.put(("done", (made, list(builder.notes))))
        except Cancelled:
            self.messages.put(("cancelled", None))
        except BuildError as error:
            self.messages.put(("failed", str(error)))
        except Exception as error:  # noqa: BLE001 (shown to the player)
            import traceback
            log(traceback.format_exc())
            self.messages.put(("failed", f"{type(error).__name__}: {error}"))
        finally:
            # (a build that did not end well has nothing to keep)
            if kept:
                sd_card.end_kept(kept)

    def cancel_build(self):
        if self.busy():
            self.cancel.set()
            self.step.configure(text="Stopping…")
            self.cancel_button.configure(state="disabled")

    def poll(self):
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == "log":
                    self.append_log(value)
                elif kind == "progress":
                    fraction, step = value
                    self.fraction = fraction
                    self.progress.configure(value=int(fraction * 1000))
                    if not self.cancel.is_set():
                        self.step.configure(text=step)
                elif kind == "done":
                    made, notes = value
                    self.finished(True, "Your ROMs are ready: " + ", ".join(Path(p).name for p in made))
                    self.outputs = made
                    self.open_button.grid()
                    if notes:
                        messagebox.showwarning(TITLE, box_text("\n\n".join(notes)))
                elif kind == "card":
                    number, seen = value
                    if number == self.card_look:
                        self.card_seen = seen
                        self.show_card()
                elif kind == "asked":
                    # (the thread is done: this is its last message)
                    self.builder_thread.join()
                    self.asked(*value)
                elif kind == "built":
                    self.outputs, notes = value
                    if notes:
                        for note in notes:
                            self.append_log(note)
                        messagebox.showwarning(TITLE, box_text("\n\n".join(notes)))
                elif kind == "copied":
                    source, lines = value
                    for line in lines:
                        self.append_log(line)
                    # (the card has these now, and no others)
                    sd_card.drop_kept(source)
                    self.no_waiting()
                    self.finished(True, "Your card is ready" + ": " * bool(lines) + "; ".join(lines) + ". Eject it before you take it out.")
                    if self.outputs and self.on_computer.get():
                        self.open_button.grid()
                    self.look_at_card()
                elif kind == "not copied":
                    source, roms, why = value
                    self.finished(False, f"✖  {why}")
                    # (a check of old files alone leaves no ROMs that wait)
                    if roms:
                        self.wait_for_card(source, roms, sd_card.is_kept(source), "Not on the card: " + why)
                elif kind == "saved":
                    self.no_waiting()
                    self.output.set(str(value))
                    self.finished(True, f"Your ROMs are saved in {value}.")
                    self.open_button.grid()
                elif kind == "card failed":
                    self.finished(False, f"✖  {value}")
                    if self.outputs:
                        self.open_button.grid()
                    messagebox.showerror(TITLE, box_text(value))
                elif kind == "cancelled":
                    self.finished(False, "Stopped.")
                elif kind == "failed":
                    self.finished(False, "The build failed.")
                    self.details_shown.set(True)
                    self.toggle_details()
                    self.append_log(value)
                    messagebox.showerror(TITLE, box_text(value))
        except queue.Empty:
            pass
        if self.busy() and self.started:
            elapsed = int(time.time() - self.started)
            self.clock.configure(text=clock_text(self.fraction, elapsed))
        self.root.after(150, self.poll)

    def finished(self, success, text):
        self.build_button.configure(state="disabled" if self.off else "normal")
        self.cancel_button.configure(state="disabled")
        for button in (self.check_button, self.again_button, self.save_button, self.drop_button):
            button.configure(state="normal")
        self.step.configure(text=text)
        if self.started:
            elapsed = int(time.time() - self.started)
            self.clock.configure(text=f"{elapsed // 60}:{elapsed % 60:02d}")
        if success:
            self.progress.configure(value=1000)

    # ---------- the log

    def toggle_details(self):
        if self.details_shown.get():
            self.log_frame.grid()
        else:
            self.log_frame.grid_remove()

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def append_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---------- closing

    def remember(self):
        values = {"output": self.output.get(), "geometry": self.root.geometry(), "on_computer": self.on_computer.get(),
                  "on_card": self.on_card.get()}
        # (the folders on the card, not the card: another one may be there next time)
        values.update(self.folders_on_card())
        if self.source:
            values["source"] = self.source
        if self.pc_source:
            values["pc_source"] = self.pc_source
        if self.ce_tools.get().strip():
            values["ce_tools"] = self.ce_tools.get().strip()
        values["custom_maps"] = list(self.custom_maps)
        for key, var in self.choice.items():
            values[key] = var.get()
        save_settings(values)

    def close(self):
        if self.busy():
            if not messagebox.askyesno(TITLE, "A build is running. Stop it and quit?"):
                return
            self.cancel.set()
            self.builder_thread.join(timeout=10)
        self.remember()
        self.root.destroy()


def main():
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    icon = (payload_root() or Path(__file__).parent) / "rombuilder.png"
    if icon.is_file():
        try:
            root.iconphoto(True, tk.PhotoImage(file=str(icon)))
        except tk.TclError:
            pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
