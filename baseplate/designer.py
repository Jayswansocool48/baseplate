"""The Design tab: draw, move and style a ScreenGui on a pretend Roblox screen.

Works straight on the GUI's .model.json. Every change is written back to the
Code tab's text, so saving and Rojo sync work the same for both tabs.
"""
from __future__ import annotations

import json
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import design, preview  # noqa: E402

ACCENT = (0.24, 0.86, 0.59)
GUIDE = (0.98, 0.35, 0.62)
HANDLE = 8          # handle size on screen, in window pixels
SNAP = 6            # snap distance, in window pixels

TOOLS = [  # (id, label, key, hint while active)
    ("select", "Select", "v", "Click to select. Drag to move, drag a corner to resize. "
                              "Arrow keys nudge (Shift: 10 px). Ctrl+D duplicates."),
    ("Frame", "Frame", "f", "Drag on the screen to draw a frame (a box that holds other things)."),
    ("TextLabel", "Text", "t", "Drag to draw a text label."),
    ("TextButton", "Button", "b", "Drag to draw a button. Use Try it to click it."),
    ("TextBox", "Text box", "x", "Drag to draw a box players can type into."),
    ("ImageLabel", "Image", "i", "Drag to draw an image. Paste its Roblox asset ID on the right."),
]
TOOL_KEYS = {t[2]: t[0] for t in TOOLS}
CURSORS = {"n": "n-resize", "s": "s-resize", "e": "e-resize", "w": "w-resize",
           "ne": "ne-resize", "nw": "nw-resize", "se": "se-resize", "sw": "sw-resize"}


def _rgba(c):
    r, g, b = (c or (0, 0, 0))[:3]
    return Gdk.RGBA(red=float(r), green=float(g), blue=float(b), alpha=1)


def _label(widget, text):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
    widget.set_tooltip_text(text)


class DesignPane(Gtk.Box):
    def __init__(self, on_change, on_test_click, on_new_gui):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.on_change = on_change          # (json_text) -> None
        self.on_test_click = on_test_click  # (item) -> None
        self.model = None
        self.items: list[preview.Item] = []
        self.notes: list[str] = []
        self.sel: tuple | None = None
        self.hover = self.pressed = None
        self.tool = "select"
        self.screen = preview.DEVICES[0][1:]
        self.history = design.History()
        self._fit = (1.0, 0.0, 0.0)
        self._drag = None
        self._guides = (None, None)
        self._ghost = None
        self._last_emit = None
        self._coalesce = (None, 0.0)
        self._syncing = False
        self._fields = {}

        # ---- toolbar: tools | screen size | try it | undo redo
        bar = Gtk.Box(spacing=8, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        bar.add_css_class("bp-designbar")
        tools = Gtk.Box()
        tools.add_css_class("linked")
        self.tool_btns = {}
        first = None
        for tid, text, key, _hint in TOOLS:
            b = Gtk.ToggleButton(label=text, group=first)
            first = first or b
            _label(b, f"{text} ({key.upper()})")
            b.connect("toggled", lambda btn, t=tid: btn.get_active() and self.set_tool(t))
            self.tool_btns[tid] = b
            tools.append(b)
        bar.append(tools)
        bar.append(Gtk.Box(hexpand=True))
        self.device = Gtk.DropDown.new_from_strings([d[0] for d in preview.DEVICES])
        _label(self.device, "Screen size to design for")
        self.device.connect("notify::selected", self._device_changed)
        bar.append(self.device)
        self.test_btn = Gtk.ToggleButton()
        self.test_btn.set_child(Adw.ButtonContent(icon_name="media-playback-start-symbolic",
                                                  label="Try it"))
        _label(self.test_btn, "Try the GUI: hover and click buttons like a player (P)")
        self.test_btn.connect("toggled", self._test_toggled)
        bar.append(self.test_btn)
        undo = Gtk.Box()
        undo.add_css_class("linked")
        self.undo_btn = Gtk.Button(icon_name="edit-undo-symbolic", sensitive=False)
        _label(self.undo_btn, "Undo (Ctrl+Z)")
        self.undo_btn.connect("clicked", lambda *_: self.undo())
        self.redo_btn = Gtk.Button(icon_name="edit-redo-symbolic", sensitive=False)
        _label(self.redo_btn, "Redo (Ctrl+Shift+Z)")
        self.redo_btn.connect("clicked", lambda *_: self.redo())
        undo.append(self.undo_btn)
        undo.append(self.redo_btn)
        bar.append(undo)

        # ---- canvas
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, focusable=True)
        _label(self.area, "Design canvas. The Layers list on the right names every element.")
        self.area.set_draw_func(self._draw)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        motion.connect("leave", lambda *_: self._set_hover(None))
        self.area.add_controller(motion)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.area.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.area.add_controller(keys)

        self.hint = Gtk.Label(xalign=0, ellipsize=3, margin_start=10, margin_end=10,
                              margin_top=4, margin_bottom=4)
        self.hint.add_css_class("bp-dim")
        canvas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        canvas.add_css_class("bp-canvas")
        canvas.append(self.area)
        canvas.append(self.hint)

        # ---- right panel: layers over properties
        self.layers = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.layers.add_css_class("navigation-sidebar")
        _label(self.layers, "Layers in this GUI")
        self._layer_handler = self.layers.connect("row-selected", self._layer_selected)
        layer_head = Gtk.Box(margin_start=4, margin_end=4)
        lh = Gtk.Label(label="LAYERS", xalign=0, hexpand=True)
        lh.add_css_class("bp-section")
        layer_head.append(lh)
        for icon, tip, fn in (("go-up-symbolic", "Bring forward (Ctrl+])", lambda: self.arrange(1)),
                              ("go-down-symbolic", "Send backward (Ctrl+[)", lambda: self.arrange(-1)),
                              ("edit-copy-symbolic", "Duplicate (Ctrl+D)", self.duplicate),
                              ("user-trash-symbolic", "Delete (Delete)", self.delete)):
            b = Gtk.Button(icon_name=icon, valign=Gtk.Align.END)
            b.add_css_class("flat")
            _label(b, tip)
            b.connect("clicked", lambda *_a, f=fn: f())
            layer_head.append(b)
        layers_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        layers_box.append(layer_head)
        layers_box.append(Gtk.ScrolledWindow(child=self.layers, vexpand=True,
                                             hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.inspector = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                                 margin_start=10, margin_end=10, margin_top=10,
                                 margin_bottom=16)
        inspect_scroll = Gtk.ScrolledWindow(child=self.inspector, vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER)
        right = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, start_child=layers_box,
                          end_child=inspect_scroll, position=220,
                          shrink_start_child=False, shrink_end_child=False)
        right.add_css_class("bp-inspector")
        right.set_size_request(300, -1)

        body = Gtk.Paned(start_child=canvas, end_child=right, resize_end_child=False,
                         shrink_end_child=False, shrink_start_child=False)

        new_btn = Gtk.Button(label="New GUI", halign=Gtk.Align.CENTER)
        new_btn.add_css_class("pill")
        new_btn.add_css_class("suggested-action")
        new_btn.connect("clicked", lambda *_: on_new_gui())
        self.empty = Adw.StatusPage(
            icon_name="view-grid-symbolic", title="Design a GUI",
            description="Menus, shops, health bars: anything players see on screen. "
                        "Open a GUI from the GUI group on the left, or make a new one.",
            child=new_btn)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.empty, "empty")
        self.stack.add_named(body, "design")
        self.append(bar)
        self.append(self.stack)
        self._update_hint()

    # ---------------------------------------------------------------- loading

    def set_text(self, text: str | None, fresh: bool = False):
        """Show a GUI file's text. fresh=True means a different file was opened."""
        if text is None:
            self.model = None
            self.stack.set_visible_child_name("empty")
            self.history.clear()
            self._update_undo()
            return
        if text == self._last_emit and not fresh:
            return  # our own change coming back from the Code tab
        try:
            model = json.loads(text)
        except json.JSONDecodeError as e:
            self.hint.set_label(f"Can't show this GUI: JSON error on line {e.lineno}. "
                                "Fix it in the Code tab.")
            return  # keep showing the last good version
        if fresh:
            self.history.clear()
            self.sel = None
        self.model = model
        self._last_emit = text
        if self.sel and not design.exists(model, self.sel):
            self.sel = None
        self.stack.set_visible_child_name("design")
        self._relayout(layers=True)
        self._build_inspector()
        self._update_undo()

    def _relayout(self, layers=False):
        if self.model is None:
            return
        sw, sh = self.screen
        self.items, self.notes = preview.layout(self.model, sw, sh, include_hidden=True)
        self.hover = self.pressed = None
        if layers:
            self._fill_layers()
        self._update_hint()
        self.area.queue_draw()

    def _emit(self, layers=False):
        """The model changed: redraw, and write it back to the Code tab."""
        text = design.dumps(self.model)
        self._last_emit = text
        self._relayout(layers=layers)
        self._update_undo()
        self.on_change(text)

    def _before(self, key=None):
        """Remember the model for undo. Edits to one field in a row count as one step."""
        now = time.monotonic()
        last_key, last_t = self._coalesce
        if key is not None and key == last_key and now - last_t < 1.2:
            self._coalesce = (key, now)
            return
        self._coalesce = (key, now)
        self.history.push(self.model)

    def _update_undo(self):
        self.undo_btn.set_sensitive(bool(self.history.undo_stack))
        self.redo_btn.set_sensitive(bool(self.history.redo_stack))

    # ---------------------------------------------------------------- helpers

    def selected_item(self):
        if self.sel is None:
            return None
        return next((it for it in self.items if it.ipath == self.sel), None)

    def selected_node(self):
        return design.node_at(self.model, self.sel) if self.sel is not None else None

    def _to_screen(self, x, y):
        s, ox, oy = self._fit
        return (x - ox) / s, (y - oy) / s

    def set_tool(self, tool):
        self.tool = tool
        if not self.tool_btns[tool].get_active():
            self.tool_btns[tool].set_active(True)
        if tool != "select" and self.test_btn.get_active():
            self.test_btn.set_active(False)
        self.area.set_cursor_from_name("crosshair" if tool != "select" else None)
        self._update_hint()

    def _update_hint(self):
        if self.test_btn.get_active():
            text = "Trying it: hover and click like a player. Press P or Esc to go back to editing."
        else:
            text = next(t[3] for t in TOOLS if t[0] == self.tool)
        if self.notes:
            text = " ".join(self.notes) + "  " + text
        self.hint.set_label(text)

    def _device_changed(self, *_):
        self.screen = preview.DEVICES[self.device.get_selected()][1:]
        self._relayout()
        self._refresh_rect_fields()

    def _test_toggled(self, btn):
        if btn.get_active():
            self.set_tool("select")
        self._update_hint()
        self.area.queue_draw()

    def select(self, ipath, focus_text=False):
        self.sel = tuple(ipath) if ipath is not None else None
        self._sync_layer_selection()
        self._build_inspector(focus_text=focus_text)
        self.area.queue_draw()

    # ---------------------------------------------------------------- drawing

    def _draw(self, _area, cr, w, h):
        if self.model is None:
            return
        sw, sh = self.screen
        s = min(w / sw, h / sh) * 0.94
        ox, oy = (w - sw * s) / 2, (h - sh * s) / 2
        self._fit = (s, ox, oy)
        cr.save()
        cr.translate(ox, oy)
        cr.scale(s, s)
        cr.rectangle(0, 0, sw, sh)
        cr.clip()
        top = not preview.prop(self.model.get("Properties") or {}, "IgnoreGuiInset", False)
        testing = self.test_btn.get_active()
        preview.draw(cr, self.items, sw, sh, top, self.hover if testing else None,
                     self.pressed, hover_outline=False)
        cr.restore()

        def box(x, y, bw, bh):
            return ox + x * s, oy + y * s, bw * s, bh * s

        if testing:
            return
        if self.hover and (self.sel is None or self.hover.ipath != self.sel):
            cr.set_source_rgba(*ACCENT, 0.6)
            cr.set_line_width(1)
            cr.rectangle(*box(self.hover.x, self.hover.y, self.hover.w, self.hover.h))
            cr.stroke()
        it = self.selected_item()
        if it:
            x, y, bw, bh = box(it.x, it.y, it.w, it.h)
            cr.set_source_rgba(*ACCENT, 1)
            cr.set_line_width(1.5)
            cr.rectangle(x, y, bw, bh)
            cr.stroke()
            for hx, hy in self._handles(x, y, bw, bh).values():
                cr.rectangle(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE)
                cr.set_source_rgb(1, 1, 1)
                cr.fill_preserve()
                cr.set_source_rgba(*ACCENT, 1)
                cr.set_line_width(1.5)
                cr.stroke()
            size = f"{round(it.w)} × {round(it.h)}"
            cr.select_font_face("Sans")
            cr.set_font_size(11)
            ext = cr.text_extents(size)
            tx, ty = x + bw / 2 - ext.width / 2 - 5, y + bh + 6
            cr.set_source_rgba(*ACCENT, 1)
            cr.rectangle(tx, ty, ext.width + 10, 16)
            cr.fill()
            cr.set_source_rgb(0.02, 0.13, 0.06)
            cr.move_to(tx + 5, ty + 12)
            cr.show_text(size)
        gx, gy = self._guides
        cr.set_source_rgba(*GUIDE, 0.9)
        cr.set_line_width(1)
        if gx is not None:
            cr.move_to(ox + gx * s, oy)
            cr.line_to(ox + gx * s, oy + sh * s)
        if gy is not None:
            cr.move_to(ox, oy + gy * s)
            cr.line_to(ox + sw * s, oy + gy * s)
        cr.stroke()
        if self._ghost:
            cr.set_source_rgba(*ACCENT, 0.18)
            cr.rectangle(*box(*self._ghost))
            cr.fill_preserve()
            cr.set_source_rgba(*ACCENT, 1)
            cr.stroke()

    @staticmethod
    def _handles(x, y, w, h):
        return {"nw": (x, y), "n": (x + w / 2, y), "ne": (x + w, y),
                "e": (x + w, y + h / 2), "se": (x + w, y + h), "s": (x + w / 2, y + h),
                "sw": (x, y + h), "w": (x, y + h / 2)}

    def _handle_at(self, wx, wy):
        it = self.selected_item()
        if not it:
            return None
        s, ox, oy = self._fit
        for name, (hx, hy) in self._handles(ox + it.x * s, oy + it.y * s,
                                            it.w * s, it.h * s).items():
            if abs(wx - hx) <= HANDLE and abs(wy - hy) <= HANDLE:
                return name
        return None

    # ---------------------------------------------------------------- pointer

    def _set_hover(self, it):
        if it is not self.hover:
            self.hover = it
            self.area.queue_draw()

    def _motion(self, _c, x, y):
        if self.model is None or self._drag:
            return
        if self.tool == "select" and not self.test_btn.get_active():
            handle = self._handle_at(x, y)
            self.area.set_cursor_from_name(CURSORS[handle] if handle else None)
        self._set_hover(preview.hit(self.items, *self._to_screen(x, y)))

    def _drag_begin(self, gesture, x, y):
        if self.model is None:
            return
        self.area.grab_focus()
        sx, sy = self._to_screen(x, y)
        if self.test_btn.get_active():
            it = preview.hit(self.items, sx, sy)
            self.pressed = it if it and it.clickable else None
            self.area.queue_draw()
            return
        if self.tool != "select":
            self._drag = {"mode": "create", "x": sx, "y": sy, "parent":
                          design.container_at(self.items, sx, sy)}
            return
        handle = self._handle_at(x, y)
        it = self.selected_item()
        if handle and it:
            self._drag = {"mode": "resize", "handle": handle, "item": it,
                          "rect": (it.x, it.y, it.w, it.h), "started": False}
            return
        it = preview.hit(self.items, sx, sy)
        if gesture.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK and it:
            # Ctrl-click picks the container under the top element
            parents = [p for p in self.items if p.ipath == it.ipath[:-1]]
            it = parents[0] if parents else it
        if it is None:
            self.select(None)
            return
        if it.ipath != self.sel:
            self.select(it.ipath)
        self._drag = {"mode": "move", "item": it, "rect": (it.x, it.y, it.w, it.h),
                      "started": False}

    def _drag_update(self, gesture, dx, dy):
        d = self._drag
        if not d:
            return
        s = self._fit[0]
        ddx, ddy = dx / s, dy / s
        free = bool(gesture.get_current_event_state() & Gdk.ModifierType.ALT_MASK)
        if d["mode"] == "create":
            x0, y0 = d["x"], d["y"]
            self._ghost = (min(x0, x0 + ddx), min(y0, y0 + ddy), abs(ddx), abs(ddy))
            self.area.queue_draw()
            return
        if not d["started"]:
            if abs(dx) < 3 and abs(dy) < 3:
                return  # a click, not a drag
            d["started"] = True
            self._before()
        x, y, w, h = d["rect"]
        if d["mode"] == "move":
            x, y = x + ddx, y + ddy
        else:
            hd = d["handle"]
            if "w" in hd:
                x, w = x + min(ddx, w - 1), w - min(ddx, w - 1)
            if "e" in hd:
                w = max(1, w + ddx)
            if "n" in hd:
                y, h = y + min(ddy, h - 1), h - min(ddy, h - 1)
            if "s" in hd:
                h = max(1, h + ddy)
        rect = (x, y, w, h)
        self._guides = (None, None)
        if not free:
            xs, ys = design.snap_lines(self.items, d["item"].ipath, d["item"].parent_box)
            snapped, gx, gy = design.snap(rect, xs, ys, SNAP / s)
            if d["mode"] == "move":
                rect = snapped
            else:  # only the dragged edges snap
                rect = self._snap_edges(rect, snapped, d["handle"])
            self._guides = (gx, gy)
        design.set_rect(self.selected_node(), d["item"], *rect)
        self._relayout()
        self._refresh_rect_fields()

    @staticmethod
    def _snap_edges(rect, snapped, handle):
        x, y, w, h = rect
        sx, sy = snapped[0] - x, snapped[1] - y
        if "w" in handle:
            x, w = x + sx, w - sx
        elif "e" in handle:
            w += sx
        if "n" in handle:
            y, h = y + sy, h - sy
        elif "s" in handle:
            h += sy
        return x, y, max(1, w), max(1, h)

    def _drag_end(self, _g, dx, dy):
        if self.test_btn.get_active():
            sx, sy = self._to_screen(*_g.get_start_point()[1:])
            it = preview.hit(self.items, sx + dx / self._fit[0], sy + dy / self._fit[0])
            if self.pressed and it is self.pressed:
                self.on_test_click(it)
            self.pressed = None
            self.area.queue_draw()
            return
        d, self._drag = self._drag, None
        self._guides = (None, None)
        if not d:
            return
        if d["mode"] == "create":
            self._create(d)
        elif d["started"]:
            self._emit()
        self.area.queue_draw()

    def _create(self, d):
        cls = self.tool
        ghost, self._ghost = self._ghost, None
        if ghost and ghost[2] >= 6 and ghost[3] >= 6:
            x, y, w, h = ghost
        else:  # a click: default size, centred on the pointer
            w, h = design.KINDS[cls]["size"]
            x, y = d["x"] - w / 2, d["y"] - h / 2
        parent = d["parent"]
        parent_item = next((it for it in self.items if it.ipath == parent), None)
        if parent_item:
            box = (parent_item.x, parent_item.y, parent_item.w, parent_item.h)
        else:
            sw, sh = self.screen
            top = 0 if design.get(self.model, "IgnoreGuiInset", False) else preview.TOPBAR_INSET
            box = (0, top, sw, sh - top)
        self._before()
        node = design.make(cls, x, y, w, h, box)
        ipath = design.insert(self.model, parent, node)
        self.set_tool("select")
        self._emit(layers=True)
        self.select(ipath, focus_text=cls in preview.TEXT_CLASSES)

    # ---------------------------------------------------------------- keys

    def _key(self, _c, keyval, _code, state):
        if self.model is None:
            return False
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        name = (Gdk.keyval_name(keyval) or "").lower()
        if ctrl and name == "z":
            self.redo() if shift else self.undo()
        elif ctrl and name == "y":
            self.redo()
        elif ctrl and name == "d":
            self.duplicate()
        elif ctrl and name == "bracketright":
            self.arrange(1)
        elif ctrl and name == "bracketleft":
            self.arrange(-1)
        elif name in ("delete", "backspace"):
            self.delete()
        elif name == "escape":
            if self.test_btn.get_active():
                self.test_btn.set_active(False)
            elif self.tool != "select":
                self.set_tool("select")
            else:
                self.select(None)
        elif name == "p" and not ctrl:
            self.test_btn.set_active(not self.test_btn.get_active())
        elif name in TOOL_KEYS and not ctrl:
            self.set_tool(TOOL_KEYS[name])
        elif name in ("left", "right", "up", "down") and self.sel is not None:
            step = 10 if shift else 1
            dx = {"left": -step, "right": step}.get(name, 0)
            dy = {"up": -step, "down": step}.get(name, 0)
            it = self.selected_item()
            if it:
                self._before("nudge")
                design.set_rect(self.selected_node(), it, it.x + dx, it.y + dy, it.w, it.h)
                self._emit()
                self._refresh_rect_fields()
        else:
            return False
        return True

    # ---------------------------------------------------------------- commands

    def undo(self):
        model = self.history.undo(self.model) if self.model is not None else None
        if model is not None:
            self._restore(model)

    def redo(self):
        model = self.history.redo(self.model) if self.model is not None else None
        if model is not None:
            self._restore(model)

    def _restore(self, model):
        self.model = model
        self._coalesce = (None, 0.0)
        if self.sel and not design.exists(model, self.sel):
            self.sel = None
        self._emit(layers=True)
        self._build_inspector()

    def delete(self):
        if self.sel is None:
            return
        self._before()
        design.remove(self.model, self.sel)
        self.sel = None
        self._emit(layers=True)
        self._build_inspector()

    def duplicate(self):
        if self.sel is None:
            return
        self._before()
        ipath = design.duplicate(self.model, self.sel)
        self._emit(layers=True)
        self.select(ipath)

    def arrange(self, delta):
        if self.sel is None:
            return
        self._before()
        self.sel = design.reorder(self.model, self.sel, delta)
        self._emit(layers=True)
        self._sync_layer_selection()

    # ---------------------------------------------------------------- layers

    def _fill_layers(self):
        self.layers.handler_block(self._layer_handler)
        self.layers.remove_all()
        root = Gtk.ListBoxRow()
        root.set_child(Gtk.Label(label="Screen", xalign=0, margin_start=6,
                                 margin_top=3, margin_bottom=3))
        root.ipath = None
        _label(root, "Screen: settings for the whole GUI")
        self.layers.append(root)
        # layers list in tree order (parents before children), top-most first
        for it in sorted(self.items, key=lambda i: i.ipath):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=6, margin_start=6 + 14 * (it.depth + 1),
                          margin_top=3, margin_bottom=3)
            name = Gtk.Label(label=it.name, xalign=0, ellipsize=3)
            if it.hidden:
                name.add_css_class("bp-dim")
            box.append(name)
            kind = Gtk.Label(label=design.KINDS.get(it.cls, {}).get("label", it.cls),
                             xalign=0, hexpand=True)
            kind.add_css_class("bp-dim")
            box.append(kind)
            row.set_child(box)
            row.ipath = it.ipath
            _label(row, f"{it.name}, {it.cls}")
            self.layers.append(row)
        self.layers.handler_unblock(self._layer_handler)
        self._sync_layer_selection()

    def _sync_layer_selection(self):
        self.layers.handler_block(self._layer_handler)
        i = 0
        while (row := self.layers.get_row_at_index(i)) is not None:
            if row.ipath == self.sel:
                self.layers.select_row(row)
                break
            i += 1
        self.layers.handler_unblock(self._layer_handler)

    def _layer_selected(self, _lb, row):
        if row is not None:
            self.select(row.ipath)

    # ---------------------------------------------------------------- inspector

    def _build_inspector(self, focus_text=False):
        child = self.inspector.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.inspector.remove(child)
            child = nxt
        self._fields = {}
        if self.model is None:
            return
        node = self.selected_node()
        it = self.selected_item()
        self._syncing = True
        try:
            if node is None or it is None:
                self._screen_section()
            else:
                self._layer_section(node, it)
                self._rect_section(node, it)
                self._look_section(node, it)
                if it.cls in preview.TEXT_CLASSES:
                    self._text_section(node, it)
                if it.cls in ("ImageLabel", "ImageButton"):
                    self._image_section(node)
        finally:
            self._syncing = False
        if focus_text and "text" in self._fields:
            GLib.idle_add(lambda: self._fields["text"].grab_focus() and False)

    def _group(self, title, description=None):
        g = Adw.PreferencesGroup(title=title, description=description)
        self.inspector.append(g)
        return g

    def _edit(self, key, fn, layers=False):
        """Wrap a field change: undo step, apply, write back."""
        def handler(*args):
            if self._syncing or self.model is None:
                return
            self._before(key)
            fn(*args)
            self._emit(layers=layers)
        return handler

    def _spin(self, group, title, value, lo, hi, step, key, fn, digits=0, subtitle=None):
        row = Adw.SpinRow.new_with_range(lo, hi, step)
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_digits(digits)
        row.set_value(value)
        row.connect("notify::value", self._edit(key, lambda *_: fn(row.get_value())))
        group.add(row)
        self._fields[key] = row
        return row

    def _switch(self, group, title, active, key, fn, subtitle=None, layers=False):
        row = Adw.SwitchRow(title=title, active=bool(active))
        if subtitle:
            row.set_subtitle(subtitle)
        row.connect("notify::active", self._edit(key, lambda *_: fn(row.get_active()), layers))
        group.add(row)
        return row

    def _color(self, group, title, rgb, key, fn):
        row = Adw.ActionRow(title=title)
        btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False),
                                    valign=Gtk.Align.CENTER, rgba=_rgba(rgb))
        _label(btn, title)
        btn.connect("notify::rgba", self._edit(key, lambda *_: fn(
            [btn.get_rgba().red, btn.get_rgba().green, btn.get_rgba().blue])))
        row.add_suffix(btn)
        row.set_activatable_widget(btn)
        group.add(row)
        return row

    def _entry(self, group, title, text, key, fn, layers=False):
        row = Adw.EntryRow(title=title, text=str(text or ""))
        row.connect("changed", self._edit(key, lambda *_: fn(row.get_text()), layers))
        group.add(row)
        self._fields[key] = row
        return row

    def _combo(self, group, title, names, selected, key, fn):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(names), selected=selected)
        row.connect("notify::selected", self._edit(key, lambda *_: fn(row.get_selected())))
        group.add(row)
        return row

    def _screen_section(self):
        g = self._group("Screen", "Settings for the whole GUI. Click an element on the "
                                  "canvas, or pick a tool above to add one.")
        m = self.model
        self._switch(g, "Cover the top bar", design.get(m, "IgnoreGuiInset", False),
                     "inset", lambda on: design.put(m, "IgnoreGuiInset", "Bool", on),
                     "Lets the GUI use the strip behind Roblox's menu buttons")
        self._switch(g, "Reset when the player respawns", design.get(m, "ResetOnSpawn", True),
                     "reset", lambda on: design.put(m, "ResetOnSpawn", "Bool", on))
        self._switch(g, "Visible", design.get(m, "Enabled", True), "enabled",
                     lambda on: design.put(m, "Enabled", "Bool", on))

    def _layer_section(self, node, it):
        g = self._group(design.KINDS.get(it.cls, {}).get("label", it.cls))

        def rename(text):
            node["Name"] = text.strip() or it.cls
        self._entry(g, "Name", node.get("Name", it.cls), "name", rename, layers=True)
        self._switch(g, "Visible", design.get(node, "Visible", True), "visible",
                     lambda on: design.put(node, "Visible", "Bool", on), layers=True)

    def _rect_section(self, node, it):
        g = self._group("Position and size", "In pixels on the screen size you picked above.")
        px, py, _pw, _ph = it.parent_box

        def setter(field):
            def fn(v):
                cur = self.selected_item()
                x, y, w, h = cur.x, cur.y, cur.w, cur.h
                if field == "x":
                    x = px + v
                elif field == "y":
                    y = py + v
                elif field == "w":
                    w = v
                else:
                    h = v
                design.set_rect(node, cur, x, y, w, h)
            return fn
        self._spin(g, "X", it.x - px, -10000, 10000, 1, "x", setter("x"))
        self._spin(g, "Y", it.y - py, -10000, 10000, 1, "y", setter("y"))
        self._spin(g, "Width", it.w, 1, 10000, 1, "w", setter("w"))
        self._spin(g, "Height", it.h, 1, 10000, 1, "h", setter("h"))
        self._switch(g, "Grow with the screen", design.is_scaled(node), "scaled",
                     lambda on: design.set_scaled(node, self.selected_item(), on),
                     "On: keeps the same share of the screen on phones and big monitors")
        ax, ay = it.anchor
        names = [a[0] for a in design.ANCHORS]
        current = next((i for i, a in enumerate(design.ANCHORS)
                        if (a[1], a[2]) == (ax, ay)), 0)
        self._combo(g, "Pinned to", names, current, "anchor",
                    lambda i: design.set_anchor(node, self.selected_item(),
                                                *design.ANCHORS[i][1:]))

    def _refresh_rect_fields(self):
        it = self.selected_item()
        if not it or "x" not in self._fields:
            return
        px, py, _pw, _ph = it.parent_box
        self._syncing = True
        try:
            for key, v in (("x", it.x - px), ("y", it.y - py), ("w", it.w), ("h", it.h)):
                self._fields[key].set_value(round(v))
        finally:
            self._syncing = False

    def _look_section(self, node, it):
        g = self._group("Fill and border")
        bg = design.get(node, "BackgroundColor3", list(preview.DEFAULT_BG))
        self._color(g, "Fill colour", bg, "bg",
                    lambda c: design.put(node, "BackgroundColor3", "Color3",
                                         [round(v, 4) for v in c]))
        opacity = round((1 - float(design.get(node, "BackgroundTransparency", 0) or 0)) * 100)
        self._spin(g, "Fill opacity", opacity, 0, 100, 5, "opacity",
                   lambda v: design.put(node, "BackgroundTransparency", "Float32",
                                        round(1 - v / 100, 3)), subtitle="0 is see-through")
        self._spin(g, "Corner radius", design.corner(node), 0, 500, 1, "corner",
                   lambda v: design.set_corner(node, v))
        thick, scol = design.stroke(node)
        self._spin(g, "Border thickness", thick, 0, 50, 1, "stroke",
                   lambda v: design.set_stroke(node, v, design.stroke(node)[1]))
        self._color(g, "Border colour", scol, "stroke_color",
                    lambda c: design.set_stroke(node, max(1, design.stroke(node)[0]), c))

    def _text_section(self, node, it):
        g = self._group("Text")
        if it.cls == "TextBox":
            self._entry(g, "Placeholder (shown when empty)",
                        design.get(node, "PlaceholderText", ""), "placeholder",
                        lambda t: design.put(node, "PlaceholderText", "String", t))
        self._entry(g, "Text", "" if it.placeholder else design.get(node, "Text", ""), "text",
                    lambda t: design.put(node, "Text", "String", t), layers=False)
        self._color(g, "Text colour", design.get(node, "TextColor3", list(preview.DEFAULT_TEXT_COLOR)),
                    "text_color", lambda c: design.put(node, "TextColor3", "Color3",
                                                       [round(v, 4) for v in c]))
        self._spin(g, "Text size", float(design.get(node, "TextSize", 14) or 14), 1, 100, 1,
                   "text_size", lambda v: design.put(node, "TextSize", "Float32", int(v)))
        align = int(design.get(node, "TextXAlignment", 2) or 0)
        current = next((i for i, a in enumerate(design.ALIGN_X) if a[1] == align), 1)
        self._combo(g, "Alignment", [a[0] for a in design.ALIGN_X], current, "align",
                    lambda i: design.put(node, "TextXAlignment", "Enum", design.ALIGN_X[i][1]))
        self._switch(g, "Shrink to fit", design.get(node, "TextScaled", False), "scaled_text",
                     lambda on: design.put(node, "TextScaled", "Bool", on),
                     "Text grows or shrinks to fill the box")
        self._switch(g, "Wrap long lines", design.get(node, "TextWrapped", False), "wrap",
                     lambda on: design.put(node, "TextWrapped", "Bool", on))

    def _image_section(self, node):
        g = self._group("Image", "Upload the image in Studio or on create.roblox.com, "
                                 "then paste its asset ID or link here.")

        def set_image(text):
            text = text.strip()
            if text.isdigit():
                text = f"rbxassetid://{text}"
            design.put(node, "Image", "Content", text)
        self._entry(g, "Asset ID", design.get(node, "Image", ""), "image", set_image)
