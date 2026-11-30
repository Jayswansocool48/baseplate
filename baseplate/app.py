"""Baseplate GTK4 / libadwaita interface."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

try:
    gi.require_version("GtkSource", "5")
    from gi.repository import GtkSource  # noqa: E402
except (ValueError, ImportError):
    GtkSource = None

from . import assistant, core  # noqa: E402
from .designer import DesignPane  # noqa: E402
from .sounds import Sounds  # noqa: E402
from . import theme  # noqa: E402
from .assistant_ui import AssistantPane  # noqa: E402

LEGAL_DIR = Path(__file__).parent / "legal"
BUSINESS_FILE = Path(__file__).parent / "business.json"
LEGAL_PAGES = [
    ("privacy", "Privacy Policy"),
    ("terms", "Terms of Service"),
    ("refund", "Refund Policy"),
    ("cookies", "Cookie Policy"),
    ("third_party", "Third-Party Software & Licenses"),
    ("accessibility", "Accessibility"),
]


def label(widget: Gtk.Widget, text: str):
    """Give a widget a screen-reader name (the 'alt text' for icons)."""
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
    widget.set_tooltip_text(text)


def business() -> dict:
    try:
        return json.loads(BUSINESS_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def read_legal(key: str) -> str:
    text = (LEGAL_DIR / f"{key}.md").read_text()
    b = business()
    country = f" ({b['country']})" if b.get("country") else ""
    values = {
        "owner_name": (b.get("owner_name") or "the developer") + country,
        "contact": b.get("contact") or "the project's GitHub Issues page",
        "website": b.get("website") or "the project's GitHub page",
    }
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


def open_in_browser(window, uri):
    Gtk.UriLauncher.new(uri).launch(window, None, None, None)


# ---------------------------------------------------------------- dialogs

def ask_text(parent, heading, body, placeholder, on_ok, extra=None):
    dlg = Adw.MessageDialog(transient_for=parent, heading=heading, body=body)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    entry = Gtk.Entry(placeholder_text=placeholder, activates_default=True)
    label(entry, placeholder)
    box.append(entry)
    drop = None
    if extra:
        drop = Gtk.DropDown.new_from_strings(extra[1])
        label(drop, extra[0])
        box.append(Gtk.Label(label=extra[0], xalign=0))
        box.append(drop)
    dlg.set_extra_child(box)
    dlg.add_response("cancel", "Cancel")
    dlg.add_response("ok", "Create")
    dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dlg.set_default_response("ok")
    dlg.set_close_response("cancel")

    def done(_d, resp):
        if resp == "ok":
            on_ok(entry.get_text(), extra[1][drop.get_selected()] if drop else None)
    dlg.connect("response", done)
    dlg.present()


def confirm(parent, heading, body, action_label, on_yes, destructive=True):
    dlg = Adw.MessageDialog(transient_for=parent, heading=heading, body=body)
    dlg.add_response("cancel", "Cancel")
    dlg.add_response("yes", action_label)
    dlg.set_response_appearance(
        "yes", Adw.ResponseAppearance.DESTRUCTIVE if destructive
        else Adw.ResponseAppearance.SUGGESTED)
    dlg.set_default_response("cancel")  # safe choice is the default
    dlg.set_close_response("cancel")
    dlg.connect("response", lambda _d, r: r == "yes" and on_yes())
    dlg.present()


class LegalWindow(Adw.Window):
    def __init__(self, parent, start="privacy"):
        super().__init__(transient_for=parent, modal=True, title="Legal",
                         default_width=720, default_height=560)
        stack = Gtk.Stack()
        for key, title in LEGAL_PAGES:
            view = Gtk.TextView(editable=False, cursor_visible=False,
                                wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                left_margin=18, right_margin=18,
                                top_margin=12, bottom_margin=12)
            view.get_buffer().set_text(read_legal(key))
            label(view, title)
            stack.add_titled(Gtk.ScrolledWindow(child=view, hexpand=True), key, title)
        stack.set_visible_child_name(start)
        box = Gtk.Box()
        box.append(Gtk.StackSidebar(stack=stack))
        box.append(stack)
        tv = Adw.ToolbarView(content=box)
        tv.add_top_bar(Adw.HeaderBar())
        self.set_content(tv)


class ConsentWindow(Adw.Window):
    """First-run consent. Boxes start unticked; Quit is as easy as Continue."""

    def __init__(self, app, on_accept):
        super().__init__(application=app, title="Welcome to Baseplate",
                         default_width=560, resizable=False)
        self.on_accept = on_accept
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=24, margin_bottom=24, margin_start=24, margin_end=24)
        brand = Gtk.Box(spacing=10)
        brand.append(Gtk.Image(icon_name=core.APP_ID, pixel_size=48,
                               accessible_role=Gtk.AccessibleRole.PRESENTATION))
        title = Gtk.Label(label="Welcome to Baseplate", xalign=0)
        title.add_css_class("title-1")
        brand.append(title)
        box.append(brand)
        box.append(Gtk.Label(wrap=True, xalign=0, label=(
            "Baseplate stores your scripts and GUIs only on this computer. "
            "It has no account, no ads, no tracking and no payments. It only goes "
            "online when you use the assistant with Claude or ChatGPT (with your "
            "own API key). The assistant can also run "
            "on this computer with Ollama. Rojo sync only listens on this computer.")))
        self.checks = []
        for text, page in (("I have read and agree to the Terms of Service", "terms"),
                           ("I have read the Privacy Policy", "privacy"),
                           ("I am 13 or older, or my parent or guardian has "
                            "said I can use this app", None)):
            row = Gtk.Box(spacing=8)
            chk = Gtk.CheckButton(label=text, active=False)
            chk.connect("toggled", self._update)
            row.append(chk)
            if page:
                btn = Gtk.Button(label="Read", valign=Gtk.Align.CENTER)
                label(btn, "Read the " + ("Terms of Service" if page == "terms" else "Privacy Policy"))
                btn.connect("clicked", lambda _b, p=page: LegalWindow(self, p).present())
                row.append(btn)
            self.checks.append(chk)
            box.append(row)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.END)
        quit_btn = Gtk.Button(label="Quit")
        quit_btn.connect("clicked", lambda _b: app.quit())
        self.ok = Gtk.Button(label="Continue", sensitive=False)
        self.ok.add_css_class("suggested-action")
        self.ok.connect("clicked", self._accept)
        buttons.append(quit_btn)
        buttons.append(self.ok)
        box.append(buttons)
        self.set_content(box)

    def _update(self, *_):
        self.ok.set_sensitive(all(c.get_active() for c in self.checks))

    def _accept(self, *_):
        self.on_accept(*(c.get_active() for c in self.checks))
        self.close()


# ---------------------------------------------------------------- new file

FILE_KINDS = [  # (id, title, what it's for)
    ("gui", "GUI", "Something players see on screen: a menu, shop, health bar or HUD. "
                   "You design it in the Design tab."),
    ("server", "Server script", "Runs on Roblox's servers: saving data, game rules, "
                                "anything players must not be able to cheat."),
    ("client", "Client script", "Runs on each player's device: input, the camera, "
                                "and making GUIs react."),
    ("shared", "Shared module", "Code that server and client scripts both load with require()."),
]


class NewFileDialog(Adw.AlertDialog):
    """One place to make anything: pick what it is, name it, done."""

    def __init__(self, kind, on_ok):
        super().__init__(heading="Add to this system")
        self.on_ok = on_ok
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        kinds = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        kinds.add_css_class("boxed-list")
        self.checks = {}
        group = None
        for kid, title, desc in FILE_KINDS:
            row = Adw.ActionRow(title=title, subtitle=desc)
            check = Gtk.CheckButton(group=group, active=kid == kind, valign=Gtk.Align.CENTER)
            group = group or check
            check.connect("toggled", self._validate)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            kinds.append(row)
            self.checks[kid] = check
        box.append(kinds)
        self.entry = Adw.EntryRow(title="Name, like ShopMenu or DataStore")
        self.entry.connect("changed", self._validate)
        self.entry.connect("entry-activated", lambda *_: self._activate())
        names = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        names.add_css_class("boxed-list")
        names.append(self.entry)
        box.append(names)
        self.problem = Gtk.Label(xalign=0, wrap=True)
        self.problem.add_css_class("bp-problem")
        box.append(self.problem)
        self.set_extra_child(box)
        self.add_response("cancel", "Cancel")
        self.add_response("ok", "Create")
        self.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        self.set_default_response("ok")
        self.set_close_response("cancel")
        self.set_response_enabled("ok", False)
        self.connect("response", lambda _d, r: r == "ok" and self._done())

    @property
    def kind(self):
        return next(k for k, c in self.checks.items() if c.get_active())

    def _validate(self, *_):
        text = self.entry.get_text()
        problem = ""
        if text.strip():
            try:
                core.validate_name(text)
            except core.BaseplateError as e:
                problem = str(e)
        self.problem.set_label(problem)
        self.set_response_enabled("ok", bool(text.strip()) and not problem)

    def _activate(self):
        if self.get_response_enabled("ok"):
            self._done()
            self.close()

    def _done(self):
        self.on_ok(self.kind, self.entry.get_text())

    def present_on(self, parent):
        self.present(parent)
        self.entry.grab_focus()


# ---------------------------------------------------------------- command menu

class CommandPalette(Adw.Dialog):
    """Ctrl+K: type to find any action."""

    def __init__(self, win, commands):
        super().__init__(title="Commands", content_width=480, content_height=440)
        self.win = win
        self.search = Gtk.SearchEntry(placeholder_text="Type a command, like new GUI or sync",
                                      margin_start=12, margin_end=12, margin_top=12)
        label(self.search, "Search commands")
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.list.add_css_class("navigation-sidebar")
        for name, title, accel in commands:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=12, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
            box.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            if accel:
                _ok, key, mods = Gtk.accelerator_parse(accel)
                hint = Gtk.Label(label=Gtk.accelerator_get_label(key, mods))
                hint.add_css_class("bp-dim")
                box.append(hint)
            row.set_child(box)
            row.action, row.title = name, title.lower()
            self.list.append(row)
        self.list.set_filter_func(self._filter)
        self.list.connect("row-activated", lambda _l, r: self._run(r))
        self.search.connect("search-changed", self._changed)
        self.search.connect("activate", lambda *_: self._run(self.list.get_selected_row()))
        self.search.connect("stop-search", lambda *_: self.close())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.search.add_controller(keys)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(self.search)
        box.append(Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.set_child(box)
        self._changed()

    def _filter(self, row):
        words = self.search.get_text().lower().split()
        return all(w in row.title for w in words)

    def _visible_rows(self):
        i, rows = 0, []
        while (row := self.list.get_row_at_index(i)) is not None:
            if row.get_child_visible():
                rows.append(row)
            i += 1
        return rows

    def _changed(self, *_):
        self.list.invalidate_filter()
        rows = self._visible_rows()
        self.list.select_row(rows[0] if rows else None)

    def _key(self, _c, keyval, _code, _state):
        rows = self._visible_rows()
        if keyval not in (Gdk.KEY_Down, Gdk.KEY_Up) or not rows:
            return False
        cur = self.list.get_selected_row()
        i = rows.index(cur) if cur in rows else -1
        i = (i + (1 if keyval == Gdk.KEY_Down else -1)) % len(rows)
        self.list.select_row(rows[i])
        rows[i].grab_focus()
        self.search.grab_focus_without_selecting()
        return True

    def _run(self, row):
        if row is None:
            return
        self.close()
        GLib.idle_add(lambda: self.win.activate_action(f"win.{row.action}", None) and False)


# ---------------------------------------------------------------- main window

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=core.APP_NAME,
                         default_width=1280, default_height=800)
        self.app = app
        self.sounds = Sounds(app.settings)
        self.project: str | None = None
        self.file: str | None = None
        self.dirty = False
        self._design_timer = 0
        self._from_design = False
        self.rojo = core.RojoServer(
            on_output=lambda l: GLib.idle_add(self._log, l),
            on_exit=lambda c: GLib.idle_add(self._rojo_exited, c))

        self.toasts = Adw.ToastOverlay()

        def flat(icon, tip, action):
            b = Gtk.Button(icon_name=icon, action_name=action)
            b.add_css_class("flat")
            label(b, tip)
            return b

        # ---- header: sidebar toggle | Code / Design | sync, assistant, menu
        header = Adw.HeaderBar()
        self.sidebar_btn = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", active=True)
        label(self.sidebar_btn, "Show systems and files (F9)")
        header.pack_start(self.sidebar_btn)

        self.sync_btn = Gtk.ToggleButton()
        self.sync_btn.set_child(Adw.ButtonContent(icon_name="emblem-synchronizing-symbolic",
                                                  label="Sync"))
        label(self.sync_btn, "Sync with Roblox Studio (Ctrl+R)")
        self.sync_btn.connect("toggled", self._toggle_sync)
        self.ai_btn = Gtk.ToggleButton(active=bool(app.settings.get("ai_open", True)))
        self.ai_btn.set_child(Adw.ButtonContent(icon_name="user-available-symbolic",
                                                label="Assistant"))
        label(self.ai_btn, "Show the AI assistant (Ctrl+J)")
        header.pack_end(self._menu_button())
        header.pack_end(self.ai_btn)
        header.pack_end(self.sync_btn)

        # ---- left sidebar: brand, systems, files
        self.projects = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.projects.add_css_class("navigation-sidebar")
        label(self.projects, "Systems (projects)")
        self.projects.connect("row-selected", self._project_selected)
        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.files.add_css_class("navigation-sidebar")
        label(self.files, "Files in this system")
        self.files.connect("row-selected", self._file_selected)
        self.files.set_header_func(self._file_header)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side.add_css_class("bp-sidebar")
        brand = Gtk.Box(spacing=8, margin_start=14, margin_top=12, margin_bottom=4)
        brand.append(Gtk.Image(icon_name=core.APP_ID, pixel_size=28))
        name = Gtk.Label(label="Baseplate", xalign=0)
        name.add_css_class("bp-brand")
        brand.append(name)
        side.append(brand)

        def section(title, tip, action):
            row = Gtk.Box()
            lbl = Gtk.Label(label=title.upper(), xalign=0, hexpand=True)
            lbl.add_css_class("bp-section")
            row.append(lbl)
            add = flat("list-add-symbolic", tip, action)
            add.set_valign(Gtk.Align.END)
            add.set_margin_end(6)
            row.append(add)
            return row

        side.append(section("Systems", "New system (Ctrl+Shift+N)", "win.new-project"))
        side.append(Gtk.ScrolledWindow(child=self.projects, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        side.append(section("Files", "Add a script or GUI (Ctrl+N)", "win.new-file"))
        side.append(Gtk.ScrolledWindow(child=self.files, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))

        # ---- code editor
        if GtkSource:
            self.buffer = GtkSource.Buffer()
            self.buffer.set_language(GtkSource.LanguageManager.get_default().get_language("lua"))
            self._sm = GtkSource.StyleSchemeManager.get_default()
            Adw.StyleManager.get_default().connect("notify::dark", self._scheme)
            self._scheme()
            self.editor = GtkSource.View(buffer=self.buffer, monospace=True,
                                         show_line_numbers=True, auto_indent=True,
                                         tab_width=4, highlight_current_line=True,
                                         left_margin=8, top_margin=6)
        else:
            self.buffer = Gtk.TextBuffer()
            self.editor = Gtk.TextView(buffer=self.buffer, monospace=True)
        label(self.editor, "Code editor")
        self.editor.set_sensitive(False)
        self.buffer.connect("changed", self._changed)

        # ---- path bar above the tabs: system / file, save, delete
        pathbar = Gtk.Box(spacing=6)
        pathbar.add_css_class("bp-pathbar")
        self.path_dir = Gtk.Label(xalign=0)
        self.path_dir.add_css_class("bp-path")
        self.path_name = Gtk.Label(xalign=0, ellipsize=3)
        self.path_name.add_css_class("bp-path-name")
        self.path_where = Gtk.Label(xalign=0, ellipsize=3)  # where it lands in Roblox
        self.path_where.add_css_class("bp-dim")
        self.file_title = Gtk.Label(label="", xalign=0, hexpand=True)  # unsaved marker
        self.file_title.add_css_class("bp-unsaved")
        pathbar.append(self.path_dir)
        pathbar.append(self.path_name)
        pathbar.append(self.path_where)
        pathbar.append(self.file_title)
        self.file_btns = [flat("document-save-symbolic", "Save (Ctrl+S)", "win.save"),
                          flat("user-trash-symbolic", "Delete this file", "win.delete-file")]
        for b in self.file_btns:
            pathbar.append(b)

        # ---- tabs: Code / Design
        self.designer = DesignPane(self._design_changed, self._test_clicked,
                                   lambda: self.new_file("gui"))
        self.pages = Adw.ViewStack(vexpand=True)
        add_btn = Gtk.Button(label="Add a script or GUI", halign=Gtk.Align.CENTER,
                             action_name="win.new-file")
        add_btn.add_css_class("pill")
        self.code_stack = Gtk.Stack()
        self.code_stack.add_named(Adw.StatusPage(
            icon_name="text-x-generic-symbolic", title="No file open",
            description="Pick a file on the left. Notes are a good place to write down "
                        "what this system does and how it talks to your other systems.",
            child=add_btn), "empty")
        self.code_stack.add_named(Gtk.ScrolledWindow(child=self.editor), "editor")
        self.pages.add_titled_with_icon(self.code_stack, "code",
                                        "Code", "text-x-generic-symbolic")
        self.pages.add_titled_with_icon(self.designer, "design", "Design",
                                        "applications-graphics-symbolic")
        header.set_title_widget(Adw.ViewSwitcher(stack=self.pages,
                                                 policy=Adw.ViewSwitcherPolicy.WIDE))

        # ---- log (slides up from the status bar)
        self.log_view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False,
                                     left_margin=10, top_margin=6)
        self.log_view.add_css_class("bp-log")
        label(self.log_view, "Sync and assistant log")
        self.log_reveal = Gtk.Revealer(child=Gtk.ScrolledWindow(child=self.log_view,
                                                                min_content_height=140))

        work = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        work.append(pathbar)
        work.append(self.pages)
        self.center = Gtk.Stack(vexpand=True,
                                transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.center.add_named(self._welcome(), "welcome")
        self.center.add_named(work, "work")
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        center.append(self.center)
        center.append(self.log_reveal)

        # ---- assistant dock (right)
        self.assistant = AssistantPane(self)
        self.ai_split = Adw.OverlaySplitView(
            content=center, sidebar=self.assistant, sidebar_position=Gtk.PackType.END,
            min_sidebar_width=320, max_sidebar_width=520, sidebar_width_fraction=0.32,
            show_sidebar=self.ai_btn.get_active())
        self.ai_btn.bind_property("active", self.ai_split, "show-sidebar",
                                  GObject.BindingFlags.BIDIRECTIONAL)
        self.ai_split.connect("notify::show-sidebar", lambda *_: app.settings.set(
            "ai_open", self.ai_split.get_show_sidebar()))

        self.side_split = Adw.OverlaySplitView(content=self.ai_split, sidebar=side,
                                               min_sidebar_width=220, max_sidebar_width=300)
        self.sidebar_btn.bind_property("active", self.side_split, "show-sidebar",
                                       GObject.BindingFlags.BIDIRECTIONAL |
                                       GObject.BindingFlags.SYNC_CREATE)

        # ---- status bar
        status = Gtk.Box(spacing=8)
        status.add_css_class("bp-statusbar")
        self.sync_chip = Gtk.Button(label="Studio sync off", action_name="win.help-sync")
        self.sync_chip.add_css_class("bp-chip")
        self.sync_chip.add_css_class("off")
        label(self.sync_chip, "How to connect Roblox Studio")
        self.ai_chip = Gtk.Label()
        self.ai_chip.add_css_class("bp-chip")
        status.append(self.sync_chip)
        status.append(self.ai_chip)
        status.append(Gtk.Box(hexpand=True))
        self.log_btn = Gtk.ToggleButton(label="Log")
        self.log_btn.add_css_class("flat")
        label(self.log_btn, "Show the log (Ctrl+L)")
        self.log_btn.bind_property("active", self.log_reveal, "reveal-child",
                                   GObject.BindingFlags.SYNC_CREATE)
        status.append(self.log_btn)

        tv = Adw.ToolbarView(content=self.side_split)
        tv.add_top_bar(header)
        tv.add_bottom_bar(status)
        self.toasts.set_child(tv)
        self.set_content(self.toasts)
        self.update_status()

        self._actions()
        self.connect("close-request", self._on_close)
        self._reload_projects()

    # --- setup helpers
    def _welcome(self):
        """Shown until a system is open: what Baseplate is, in three steps."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      halign=Gtk.Align.CENTER)
        steps = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        steps.add_css_class("boxed-list")
        for n, title, sub in (
                ("1", "Make a system", "One feature of your game, like InventorySystem or "
                                       "ShopSystem. It keeps that feature's scripts, GUIs and notes together."),
                ("2", "Add scripts and GUIs", "Write Luau in the Code tab. Draw menus and HUDs "
                                              "in the Design tab. The assistant can help with both."),
                ("3", "Send it to Roblox Studio", "Press Sync and connect the Rojo plugin in Studio. "
                                                  "Every save shows up in your game.")):
            row = Adw.ActionRow(title=title, subtitle=sub)
            num = Gtk.Label(label=n, valign=Gtk.Align.CENTER)
            num.add_css_class("bp-step")
            row.add_prefix(num)
            steps.append(row)
        box.append(steps)
        self.welcome_btn = Gtk.Button(label="Make a system", halign=Gtk.Align.CENTER,
                                      action_name="win.new-project")
        self.welcome_btn.add_css_class("pill")
        self.welcome_btn.add_css_class("suggested-action")
        box.append(self.welcome_btn)
        tip = Gtk.Label(label="Tip: press Ctrl+K any time to find a command.")
        tip.add_css_class("bp-dim")
        box.append(tip)
        self.welcome = Adw.StatusPage(icon_name=core.APP_ID,
                                      title="Build your Roblox game one system at a time",
                                      child=Adw.Clamp(maximum_size=560, child=box))
        return self.welcome

    def _menu_button(self):
        menu = Gio.Menu()
        top = Gio.Menu()
        top.append("Find a command…", "win.commands")
        top.append("Add a script or GUI…", "win.new-file")
        top.append("New system…", "win.new-project")
        menu.append_section(None, top)
        sec = Gio.Menu()
        sec.append("Delete current file", "win.delete-file")
        sec.append("Delete current system", "win.delete-project")
        sec.append("Open project folder", "win.open-folder")
        menu.append_section(None, sec)
        ai = Gio.Menu()
        ai.append("Show assistant", "win.assistant")
        ai.append("Assistant settings…", "win.assistant-settings")
        menu.append_section("Assistant", ai)
        tools = Gio.Menu()
        tools.append("Build place file…", "win.build")
        menu.append_section(None, tools)
        sec2 = Gio.Menu()
        sec2.append("Setting up sync", "win.help-sync")
        sec2.append("Keyboard shortcuts", "win.shortcuts")
        sec2.append("Legal & privacy", "win.legal")
        sec2.append("Sound effects", "win.sounds")
        sec2.append("About Baseplate", "win.about")
        menu.append_section(None, sec2)
        sec3 = Gio.Menu()
        sec3.append("Delete all my data…", "win.delete-all")
        sec3.append("Uninstall Baseplate…", "win.uninstall")
        menu.append_section(None, sec3)
        b = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        label(b, "Main menu (F10)")
        return b

    def _actions(self):
        # name: (title shown in the command menu, or None; function; shortcuts)
        table = {
            "commands": (None, self.commands, ["<Ctrl>k"]),
            "new-project": ("New system", self.new_project, ["<Ctrl><Shift>n"]),
            "new-file": ("Add a script or GUI", lambda: self.new_file("server"), ["<Ctrl>n"]),
            "new-script": (None, lambda: self.new_file("server"), []),
            "new-gui": ("New GUI", lambda: self.new_file("gui"), ["<Ctrl>g"]),
            "save": ("Save", self.save, ["<Ctrl>s"]),
            "build": ("Build place file (.rbxl)", self.build, ["<Ctrl>b"]),
            "sync": ("Start or stop sync with Roblox Studio",
                     lambda: self.sync_btn.set_active(not self.sync_btn.get_active()), ["<Ctrl>r"]),
            "page-code": ("Go to the Code tab", lambda: self.show_page("code"), ["<Alt>1"]),
            "page-design": ("Go to the Design tab", lambda: self.show_page("design"), ["<Alt>2"]),
            "delete-file": ("Delete this file", self.delete_file, []),
            "delete-project": ("Delete this system…", self.delete_project, []),
            "open-folder": ("Open project folder", self.open_folder, []),
            "help-sync": ("How to connect Roblox Studio", self.help_sync, []),
            "shortcuts": ("Keyboard shortcuts", self.shortcuts, ["<Ctrl>question"]),
            "legal": ("Legal and privacy", lambda: LegalWindow(self).present(), []),
            "delete-all": ("Delete all my data…", self.delete_all, []),
            "uninstall": ("Uninstall Baseplate…", self.uninstall, []),
            "about": ("About Baseplate", self.about, []),
            "assistant": ("Show or hide the assistant", self.toggle_assistant, ["<Ctrl>j"]),
            "assistant-settings": ("Assistant settings",
                                   lambda: self.assistant.open_settings(), []),
            "sidebar": ("Show or hide systems and files",
                        lambda: self.sidebar_btn.set_active(not self.sidebar_btn.get_active()),
                        ["F9"]),
            "log": ("Show or hide the log",
                    lambda: self.log_btn.set_active(not self.log_btn.get_active()),
                    ["<Ctrl>l"]),
        }
        self._commands = [(n, t, (a or [None])[0]) for n, (t, _f, a) in table.items() if t]
        for name, (_title, fn, accels) in table.items():
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_a, f=fn: f())
            self.add_action(act)
            if accels:
                self.app.set_accels_for_action(f"win.{name}", accels)
        # on/off checkbox in the menu
        snd = Gio.SimpleAction.new_stateful(
            "sounds", None, GLib.Variant.new_boolean(self.sounds.enabled))

        def toggle(action, _p):
            on = not action.get_state().get_boolean()
            action.set_state(GLib.Variant.new_boolean(on))
            self.sounds.set_enabled(on)
            self.toast("Sound effects on." if on else "Sound effects off.",
                       "success" if on else None)
        snd.connect("activate", toggle)
        self.add_action(snd)

    def _scheme(self, *_):
        dark = Adw.StyleManager.get_default().get_dark()
        s = self._sm.get_scheme("Adwaita-dark" if dark else "Adwaita")
        if s:
            self.buffer.set_style_scheme(s)

    def show_page(self, name):
        self.pages.set_visible_child_name(name)
        if name == "design" and self._is_gui(self.file):
            self.designer.area.grab_focus()

    def commands(self):
        CommandPalette(self, self._commands).present(self)

    def toast(self, text, sound=None, undo=None):
        """Show a message. A sound, if any, only ever accompanies the text.
        undo: a function; adds an Undo button that calls it."""
        t = Adw.Toast(title=GLib.markup_escape_text(str(text)), timeout=6 if undo else 5)
        if undo:
            t.set_button_label("Undo")
            t.connect("button-clicked", lambda *_: undo())
        self.toasts.add_toast(t)
        if sound:
            self.sounds.play(sound)

    def guard(self, fn, *args):
        """Run fn; show errors as a toast. Returns fn's result, or None on error."""
        try:
            return fn(*args)
        except core.BaseplateError as e:
            self.toast(str(e), "error")
        except OSError as e:
            self.toast(f"File error: {e.strerror or e}", "error")

    def attempt(self, fn, *args) -> bool:
        """Like guard, for functions that return nothing: True if it worked."""
        try:
            fn(*args)
            return True
        except core.BaseplateError as e:
            self.toast(str(e), "error")
        except OSError as e:
            self.toast(f"File error: {e.strerror or e}", "error")
        return False

    def in_background(self, work, on_done):
        """Run network work off the UI thread so the window never freezes.
        on_done(result, error) runs back on the UI thread; error is an exception."""
        def run():
            try:
                result, err = work(), None
            except core.BaseplateError as e:
                result, err = None, e
            except Exception as e:  # noqa: BLE001 - never crash on odd network replies
                result, err = None, core.BaseplateError(f"Something unexpected happened: {e}")
            GLib.idle_add(on_done, result, err)
        threading.Thread(target=run, daemon=True).start()

    # --- lists
    GROUPS = {"notes": "Notes", "server": "Server scripts", "client": "Client scripts",
              "shared": "Shared modules", "gui": "GUIs"}
    GROUP_TIPS = {"server": "Run on Roblox's servers (ServerScriptService)",
                  "client": "Run on each player's device (StarterPlayerScripts)",
                  "shared": "Loaded by both with require() (ReplicatedStorage)",
                  "gui": "Shown on players' screens (StarterGui). Open one to design it."}
    ICONS = {"notes": "accessories-text-editor-symbolic", "server": "network-server-symbolic",
             "client": "input-gaming-symbolic", "shared": "emblem-shared-symbolic",
             "gui": "view-grid-symbolic", "system": "folder-symbolic"}

    @staticmethod
    def _group(rel):
        parts = rel.split("/")
        return parts[1] if len(parts) > 2 and parts[0] == "src" else "notes"

    @classmethod
    def _row(cls, text, data, icon=None, extra=None):
        row = Gtk.ListBoxRow()
        box = Gtk.Box(spacing=8, margin_start=6, margin_top=5, margin_bottom=5)
        if icon:
            img = Gtk.Image(icon_name=cls.ICONS.get(icon, icon),
                            accessible_role=Gtk.AccessibleRole.PRESENTATION)
            img.add_css_class("bp-row-icon")
            box.append(img)
        box.append(Gtk.Label(label=text, xalign=0, ellipsize=3, hexpand=True))
        if extra:
            tag = Gtk.Label(label=extra, margin_end=6)
            tag.add_css_class("bp-chip")
            box.append(tag)
        row.set_child(box)
        row.data = data
        row.group = icon
        label(row, text + (f" ({extra})" if extra else ""))
        return row

    def _file_header(self, row, before):
        if before is None or before.group != row.group:
            h = Gtk.Label(label=self.GROUPS.get(row.group, "").upper(), xalign=0)
            h.add_css_class("bp-group-header")
            h.set_tooltip_text(self.GROUP_TIPS.get(row.group))
            row.set_header(h)
        else:
            row.set_header(None)

    def _reload_projects(self, select=None):
        self.projects.remove_all()
        names = core.list_projects()
        self.welcome.set_title("Build your Roblox game one system at a time" if not names
                               else "Pick a system on the left")
        self.welcome_btn.set_label("Make your first system" if not names else "Make a new system")
        if not self.project:
            self.center.set_visible_child_name("welcome")
        for name in names:
            row = self._row(name, name, "system")
            self.projects.append(row)
            if name == select:
                self.projects.select_row(row)

    def _reload_files(self, select=None):
        self.files.remove_all()
        if not self.project:
            return
        for rel in core.list_files(self.project):
            group = self._group(rel)
            name = Path(rel).name
            if group == "gui":
                name = name.removesuffix(".model.json")
            row = self._row(name, rel, group)
            self.files.append(row)
            if rel == select:
                self.files.select_row(row)

    def _project_selected(self, _lb, row):
        if row:
            self._leave_file(lambda: self._open_project(row.data))

    def _open_project(self, name):
        self.project, self.file = name, None
        self.center.set_visible_child_name("work")
        self._set_editor(None, "")
        self.assistant.clear()
        self._reload_files(select="notes.md")

    def _file_selected(self, _lb, row):
        if row and row.data != self.file:
            self._leave_file(lambda: self._open_file(row.data))

    def _open_file(self, rel):
        text = self.guard(core.read_file, self.project, rel)
        if text is not None:
            self.file = rel
            self._set_editor(rel, text)

    def _is_gui(self, rel):
        return bool(rel) and rel.endswith(".model.json")

    def _set_editor(self, rel, text):
        if GtkSource:  # opening a file isn't something Ctrl+Z should undo
            self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        if GtkSource:
            self.buffer.end_irreversible_action()
        self.dirty = False
        self.editor.set_sensitive(rel is not None)
        self.code_stack.set_visible_child_name("editor" if rel is not None else "empty")
        self._update_path()
        gui = self._is_gui(rel)
        self.designer.set_text(text if gui else None, fresh=True)
        if rel is not None:  # GUIs open in Design, everything else in Code
            self.show_page("design" if gui else "code")

    def _update_path(self):
        if self.file:
            folder, _, name = f"{self.project}/{self.file}".rpartition("/")
            self.path_dir.set_label(folder + "/")
            self.path_name.set_label(name)
            where = core.FOLDERS.get(self._group(self.file))
            self.path_where.set_label(f"→ {where} in Roblox" if where else "")
        else:
            self.path_dir.set_label(self.project + "/" if self.project else "")
            self.path_name.set_label("")
            self.path_where.set_label("Pick a file on the left" if self.project else "")
        for b in self.file_btns:
            b.set_visible(bool(self.file))
        self.file_title.set_label("• unsaved" if self.dirty else "")

    def _changed(self, *_):
        if not self.file:
            return
        self.dirty = True
        self.file_title.set_label("• unsaved")
        if self._is_gui(self.file) and not self._from_design:  # typed JSON: redraw (debounced)
            if self._design_timer:
                GLib.source_remove(self._design_timer)
            self._design_timer = GLib.timeout_add(300, self._update_design)

    def _update_design(self):
        self._design_timer = 0
        start, end = self.buffer.get_bounds()
        self.designer.set_text(self.buffer.get_text(start, end, False))
        return False

    def _design_changed(self, text):
        """The Design tab edited the GUI: put the new JSON in the editor (Ctrl+Z
        in the Code tab can undo it too) and mark the file unsaved."""
        if not self.file:
            return
        self._from_design = True
        try:
            self.buffer.begin_user_action()
            self.buffer.set_text(text)
            self.buffer.end_user_action()
        finally:
            self._from_design = False

    def _test_clicked(self, it):
        self.toast(f'{it.cls} "{it.name}" clicked. Make it do something with '
                   f"a LocalScript (.MouseButton1Click).", "click")

    def _leave_file(self, then):
        """Never lose edits silently."""
        if not self.dirty:
            return then()
        dlg = Adw.MessageDialog(transient_for=self, heading="Save changes?",
                                body=f"{self.file} has unsaved changes.")
        dlg.add_response("discard", "Discard")
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("save", "Save")
        dlg.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("save")
        dlg.set_close_response("cancel")

        def done(_d, r):
            if r == "save":
                self.save()
            if r in ("save", "discard"):
                self.dirty = False
                then()
        dlg.connect("response", done)
        dlg.present()

    # --- actions
    def need_project(self):
        if not self.project:
            self.toast("Pick a system on the left first, or press + to make one.")
            return False
        return True

    def new_project(self):
        def ok(name, _c):
            if self.guard(core.create_project, name):
                self._reload_projects(select=name.strip())
                self.toast(f'System "{name.strip()}" created.', "success")
        ask_text(self, "New system", "Each system is its own Rojo project, like "
                 "InventorySystem or ShopSystem.", "System name", ok)

    def new_script(self, code: str | None = None):
        """New script; with code (from the assistant) it starts with that code."""
        self.new_file("server", code)

    SCRIPT_TYPES = {"server": "Script", "client": "LocalScript", "shared": "ModuleScript"}

    def new_file(self, kind="server", code: str | None = None):
        if not self.need_project():
            return

        def ok(kind, name):
            if kind == "gui":
                rel = self.guard(core.create_gui, self.project, name)
            else:
                rel = self.guard(core.create_script, self.project, kind, name,
                                 self.SCRIPT_TYPES[kind])
            if not rel:
                return
            if code is not None and kind != "gui" and \
                    not self.attempt(core.write_file, self.project, rel, code):
                return
            self._leave_file(lambda: self._reload_files(select=rel))
            self.sounds.play("success")
        self._leave_file(lambda: NewFileDialog(kind, ok).present_on(self))

    # --- assistant hooks
    def assistant_context(self, with_file: bool, with_project: bool) -> str:
        text = None
        if with_file and self.file:
            text = self.buffer.get_text(*self.buffer.get_bounds(), False)
        files, notes = [], None
        if with_project and self.project:
            files = core.list_files(self.project)
            try:
                notes = core.read_file(self.project, "notes.md")
            except (OSError, core.BaseplateError):
                notes = None
        return assistant.build_context(self.project if (with_file or with_project) else None,
                                       files, self.file if with_file else None, text, notes)

    def apply_code(self, code: str):
        """Replace the open file with the assistant's code. Undo with Ctrl+Z."""
        if not self.file:
            return self.toast("Open a file first, or use New script…")
        self.buffer.begin_user_action()
        self.buffer.delete(*self.buffer.get_bounds())
        self.buffer.insert(self.buffer.get_start_iter(), code)
        self.buffer.end_user_action()
        self.show_page("code")
        self.toast("Applied. Check it, then save (Ctrl+S). Ctrl+Z undoes it.", "success")

    def insert_code(self, code: str):
        if not self.file:
            return self.toast("Open a file first.")
        self.buffer.begin_user_action()
        self.buffer.insert_at_cursor(code)
        self.buffer.end_user_action()
        self.show_page("code")

    def update_status(self):
        if not hasattr(self, "ai_chip"):
            return
        a = self.assistant
        self.ai_chip.set_label(f"AI · {assistant.PROVIDERS[a.provider].short} · "
                               f"{a.model or 'no model'}")
        if self.rojo.running:
            self.sync_chip.set_label(f"● Syncing {self.rojo.project} · localhost:"
                                     f"{self.app.settings.port}")
            self.sync_chip.remove_css_class("off")
            self.sync_chip.add_css_class("on")
        else:
            self.sync_chip.set_label("Sync off")
            self.sync_chip.remove_css_class("on")
            self.sync_chip.add_css_class("off")

    def toggle_assistant(self):
        show = not self.ai_split.get_show_sidebar()
        self.ai_split.set_show_sidebar(show)
        if show:
            self.assistant.focus_input()

    def save(self):
        if not (self.project and self.file):
            return
        start, end = self.buffer.get_bounds()
        text = self.buffer.get_text(start, end, False)
        if self.file.endswith(".json"):
            try:
                json.loads(text)
            except json.JSONDecodeError as e:
                self.toast(f"Not saved: JSON error on line {e.lineno}.", "error")
                return
        if self.attempt(core.write_file, self.project, self.file, text):
            self.dirty = False
            self.file_title.set_label("")
            if self.file.startswith("src/gui/"):
                core.write_project_file(self.project)

    def delete_file(self):
        """Deletes at once; the toast's Undo puts the file back."""
        if not (self.project and self.file):
            return
        project, rel = self.project, self.file
        start, end = self.buffer.get_bounds()
        text = self.buffer.get_text(start, end, False)
        if not self.attempt(core.delete_file, project, rel):
            return
        self.sounds.play("delete")
        self.file, self.dirty = None, False
        self._set_editor(None, "")
        self._reload_files()

        def undo():
            if self.attempt(core.restore_file, project, rel, text):
                if self.project == project:
                    self._leave_file(lambda: self._reload_files(select=rel))
                self.toast(f"{Path(rel).name} is back.", "success")
        self.toast(f"Deleted {Path(rel).name}.", undo=undo)

    def delete_project(self):
        if not self.project:
            return
        name = self.project

        def yes():
            if self.rojo.project == name:
                self.sync_btn.set_active(False)
            if not self.attempt(core.delete_project, name):
                return
            self.sounds.play("delete")
            self.project = self.file = None
            self.dirty = False
            self._set_editor(None, "")
            self._reload_files()
            self._reload_projects()
        confirm(self, f'Delete "{name}"?', "Every script and GUI in it will be "
                "deleted permanently.", "Delete project", yes)

    def open_folder(self):
        if self.need_project():
            Gtk.FileLauncher.new(
                Gio.File.new_for_path(str(core.project_path(self.project)))
            ).launch(self, None, None)

    # --- sync / build
    def _toggle_sync(self, btn):
        if btn.get_active():
            if not self.need_project():
                btn.set_active(False)
                return
            self.save()
            port = self.app.settings.port
            if self.attempt(self.rojo.start, self.project, port):
                self._log(f"--- Syncing {self.project} on localhost:{port}. "
                          "In Studio: Plugins → Rojo → Connect.\n")
                self.sounds.play("sync_on")
                self.update_status()
            else:
                btn.set_active(False)
        elif self.rojo.running:
            self.rojo.stop()
            self.sounds.play("sync_off")
            self.update_status()

    def _rojo_exited(self, code):
        self._log(f"--- Rojo stopped (exit code {code}).\n")
        self.sync_btn.set_active(False)
        self.update_status()

    def _log(self, line):
        buf = self.log_view.get_buffer()
        buf.insert(buf.get_end_iter(), line)
        if buf.get_line_count() > 500:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(100)[1])
        self.log_view.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)

    def build(self):
        if not self.need_project():
            return
        self.save()
        dialog = Gtk.FileDialog(title="Save place file", initial_name=f"{self.project}.rbxl")

        def done(d, res):
            try:
                f = d.save_finish(res)
            except GLib.Error:
                return
            out = self.guard(core.rojo_build, self.project, f.get_path())
            if out:
                self.toast(f"Built {Path(out).name}. Open it in Studio.", "success")
        dialog.save(self, None, done)

    def help_sync(self):
        rojo = core.find_rojo()
        dlg = Adw.MessageDialog(transient_for=self, heading="Setting up sync", body=(
            f"Rojo: {'built in (' + rojo + ')' if rojo else 'NOT found'}\n\n"
            "1. Run Roblox Studio. On Linux, install Vinegar (org.vinegarhq.Vinegar) "
            "from Flathub in your software center.\n"
            "2. In Studio, get the Rojo plugin from the Creator Store.\n"
            "3. Make sure the plugin's version matches the Rojo shown above.\n"
            "4. Click the sync button here, then in Studio press "
            "Plugins → Rojo → Connect.\n\n"
            "Every save here, from the Code or Design tab, then appears in Studio."))
        dlg.add_response("ok", "OK")
        dlg.present()

    def shortcuts(self):
        lines = ("Ctrl+K  Find any command\n"
                 "Alt+1 / Alt+2  Code / Design tabs\n"
                 "Ctrl+N  Add a script or GUI\nCtrl+G  New GUI\nCtrl+Shift+N  New system\n"
                 "Ctrl+S  Save\nCtrl+R  Start/stop sync\nCtrl+B  Build place file\n"
                 "Ctrl+J  Show/hide the assistant (Enter sends, Shift+Enter new line)\n"
                 "F9  Show/hide systems and files\nCtrl+L  Show/hide the log\nF10  Main menu\n\n"
                 "Design tab (click the canvas first)\n"
                 "V Select · F Frame · T Text · B Button · X Text box · I Image\n"
                 "P  Try it like a player\nArrows  Nudge (Shift: 10 px)\n"
                 "Ctrl+D  Duplicate · Delete  Remove\nCtrl+] / Ctrl+[  Forward / backward\n"
                 "Ctrl+Z / Ctrl+Shift+Z  Undo / redo\nAlt while dragging  Don't snap\n"
                 "Ctrl+click  Select the frame behind\nEsc  Back to Select / deselect")
        dlg = Adw.MessageDialog(transient_for=self, heading="Keyboard shortcuts", body=lines)
        dlg.add_response("ok", "OK")
        dlg.present()

    def uninstall(self):
        def yes():
            self.rojo.stop()
            self.sounds.play("delete")
            removing = self.attempt(core.uninstall_app) and core.can_reach_host()
            if removing:
                GLib.timeout_add(400, lambda: self.app.quit() or False)
                return
            # Sandbox can't remove itself: data is gone, finish in the store.
            dlg = Adw.MessageDialog(
                transient_for=self, heading="Your data is deleted",
                body="One last step: in your software center (Discover, GNOME "
                     "Software or the COSMIC Store) open Installed, find Baseplate "
                     "and press Uninstall.")
            dlg.add_response("ok", "Close Baseplate")
            dlg.connect("response", lambda *_: self.app.quit())
            dlg.present()
        confirm(self, "Uninstall Baseplate?",
                "This removes the app and its icon, and permanently deletes every "
                "project, script, GUI, note, setting and saved API key, including "
                "anything left by the older zip version. Export anything you want to keep first (Menu → Open "
                "project folder). This can't be undone.",
                "Uninstall and delete everything", yes)

    def delete_all(self):
        def yes():
            self.rojo.stop()
            if self.attempt(core.delete_all_data):
                self.app.quit()
        confirm(self, "Delete all my data?",
                "This permanently deletes every project, script, GUI, note, "
                "setting and saved API key from this computer, then closes the "
                "app. It can't be undone.",
                "Delete everything", yes)

    def about(self):
        b = business()
        about = Adw.AboutWindow(
            transient_for=self, application_name=core.APP_NAME,
            application_icon=core.APP_ID, version=core.APP_VERSION,
            developer_name=b.get("owner_name") or "Unknown",
            license_type=Gtk.License.MIT_X11, website=b.get("website") or "",
            issue_url=b.get("contact") or "",
            comments="Write, design and sync your Roblox systems.\n"
                     "Not affiliated with or endorsed by Roblox Corporation.")
        about.add_legal_section("Rojo", "Copyright the Rojo developers",
                                Gtk.License.MPL_2_0, None)
        about.add_legal_section("Icon and sound effects",
                                "Original work made for Baseplate",
                                Gtk.License.MIT_X11, None)
        about.present()

    def _on_close(self, *_):
        if self.dirty:
            self._leave_file(self.close)
            return True
        self.rojo.stop()
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=core.APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.settings = None
        self.win = None

    def do_activate(self):
        if self.win:
            return self.win.present()
        self.settings = core.Settings()
        if self.settings.has_consent:
            self._main()
        else:
            ConsentWindow(self, self._consented).present()

    def _consented(self, terms, privacy, age):
        self.settings.record_consent(terms, privacy, age)
        self._main()

    def _main(self):
        self.win = MainWindow(self)
        self.win.present()
        try:
            moved = core.migrate_legacy_projects()
        except OSError:
            moved = 0
        try:
            core.remove_figma_leftovers()  # Figma was replaced by the Design tab
        except OSError:
            pass
        if moved:
            self.win._reload_projects()
            self.win.toast(f"Brought over {moved} system(s) from Roblox Vault.", "success")
        if not self.settings.get("asked_remove_old"):
            self.win.in_background(core.old_app_installed, self._offer_remove_old)

    def _offer_remove_old(self, installed, _err):
        """Roblox Vault is this app's old name. Offer to remove it, once."""
        if not installed:
            return
        self.settings.set("asked_remove_old", True)
        dlg = Adw.AlertDialog(
            heading="Remove Roblox Vault?",
            body="Baseplate is the new version of Roblox Vault, and your systems "
                 "have been copied into it. Remove the old app and its data?")
        dlg.add_response("keep", "Keep it")
        dlg.add_response("remove", "Remove Roblox Vault")
        dlg.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("keep")
        dlg.set_close_response("keep")

        def done(_d, r):
            if r != "remove":
                return
            self.win.in_background(core.remove_old_app, lambda ok, _e: self.win.toast(
                "Roblox Vault removed." if ok else
                "Couldn't remove Roblox Vault. Uninstall it from your software center.",
                "delete" if ok else "error"))
        dlg.connect("response", done)
        dlg.present(self.win)

    def do_startup(self):
        Adw.Application.do_startup(self)
        theme.apply()
        # Running from source: find the icon next to the code.
        icons = Path(__file__).resolve().parent.parent / "data" / "icons"
        display = Gdk.Display.get_default()
        if icons.is_dir() and display:
            Gtk.IconTheme.get_for_display(display).add_search_path(str(icons))
        Gtk.Window.set_default_icon_name(core.APP_ID)


def main():
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
