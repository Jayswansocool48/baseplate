"""Editing operations for the Design tab, on a Rojo .model.json ScreenGui.

Plain Python (no GTK) so it can be tested headless. Elements are addressed by
their ipath: child indices from the ScreenGui down, as preview.layout() gives
them. Every change edits the model dict in place and keeps properties the
designer doesn't know about.
"""
from __future__ import annotations

import copy
import json

from .preview import GUI_OBJECTS, prop

CONTAINERS = {"Frame", "ScrollingFrame", "CanvasGroup"}

# What each tool draws. Sizes are the default when you click without dragging.
KINDS = {
    "Frame": {"label": "Frame", "size": (240, 160), "props": {
        "BackgroundColor3": {"Color3": [0.15, 0.17, 0.2]},
        "BorderSizePixel": {"Int32": 0},
    }, "corner": 8},
    "TextLabel": {"label": "Text", "size": (200, 40), "props": {
        "BackgroundTransparency": {"Float32": 1},
        "Text": {"String": "Text"},
        "TextColor3": {"Color3": [1, 1, 1]},
        "TextSize": {"Float32": 22},
    }},
    "TextButton": {"label": "Button", "size": (160, 48), "props": {
        "BackgroundColor3": {"Color3": [0.24, 0.86, 0.59]},
        "BorderSizePixel": {"Int32": 0},
        "Text": {"String": "Button"},
        "TextColor3": {"Color3": [0.02, 0.13, 0.06]},
        "TextSize": {"Float32": 20},
    }, "corner": 8},
    "TextBox": {"label": "Text box", "size": (220, 44), "props": {
        "BackgroundColor3": {"Color3": [0.94, 0.95, 0.96]},
        "BorderSizePixel": {"Int32": 0},
        "Text": {"String": ""},
        "PlaceholderText": {"String": "Type here"},
        "TextColor3": {"Color3": [0.1, 0.1, 0.12]},
        "TextSize": {"Float32": 18},
    }, "corner": 6},
    "ImageLabel": {"label": "Image", "size": (128, 128), "props": {
        "BackgroundTransparency": {"Float32": 1},
        "Image": {"Content": ""},
    }},
}

ANCHORS = [("Top left", 0, 0), ("Top", 0.5, 0), ("Top right", 1, 0),
           ("Left", 0, 0.5), ("Center", 0.5, 0.5), ("Right", 1, 0.5),
           ("Bottom left", 0, 1), ("Bottom", 0.5, 1), ("Bottom right", 1, 1)]
ALIGN_X = [("Left", 0), ("Center", 2), ("Right", 1)]  # Enum.TextXAlignment


# ---------------------------------------------------------------- lookup

def node_at(model: dict, ipath) -> dict:
    n = model
    for i in ipath:
        n = n["Children"][i]
    return n


def exists(model: dict, ipath) -> bool:
    try:
        return node_at(model, ipath).get("ClassName") in GUI_OBJECTS
    except (KeyError, IndexError, TypeError):
        return False


def get(node: dict, key: str, default=None):
    return prop(node.get("Properties") or {}, key, default)


def put(node: dict, key: str, typ: str, value):
    node.setdefault("Properties", {})[key] = {typ: value}


def drop(node: dict, key: str):
    (node.get("Properties") or {}).pop(key, None)


def udim2(node, key, default):
    v = get(node, key)
    try:
        (xs, xo), (ys, yo) = v
        return [float(xs), float(xo), float(ys), float(yo)]
    except (TypeError, ValueError):
        return list(default)


def _num(v):
    """Whole numbers stay ints in the file, so diffs stay readable."""
    v = round(v, 4)
    return int(v) if v == int(v) else v


def put_udim2(node, key, xs, xo, ys, yo):
    put(node, key, "UDim2", [[_num(xs), _num(xo)], [_num(ys), _num(yo)]])


# ---------------------------------------------------------------- geometry

def set_rect(node: dict, item, x: float, y: float, w: float, h: float):
    """Place an element at an absolute screen rect, keeping its scale parts
    (so a layout that grows with the screen keeps doing that)."""
    px, py, pw, ph = item.parent_box
    ax, ay = item.anchor
    w, h = max(1.0, w), max(1.0, h)
    sxs, _sxo, sys_, _syo = udim2(node, "Size", (0, 100, 0, 100))
    pxs, _pxo, pys, _pyo = udim2(node, "Position", (0, 0, 0, 0))
    put_udim2(node, "Size", sxs, round(w - sxs * pw), sys_, round(h - sys_ * ph))
    put_udim2(node, "Position", pxs, round(x + ax * w - px - pxs * pw),
              pys, round(y + ay * h - py - pys * ph))


def is_scaled(node: dict) -> bool:
    s = udim2(node, "Size", (0, 100, 0, 100))
    p = udim2(node, "Position", (0, 0, 0, 0))
    return any((s[0], s[2], p[0], p[2]))


def set_scaled(node: dict, item, on: bool):
    """Switch between fixed pixels and a share of the parent (resizes with the
    screen). The element stays where it is on the current screen."""
    px, py, pw, ph = item.parent_box
    ax, ay = item.anchor
    left, top = item.x + ax * item.w - px, item.y + ay * item.h - py
    if on and pw > 0 and ph > 0:
        put_udim2(node, "Size", item.w / pw, 0, item.h / ph, 0)
        put_udim2(node, "Position", left / pw, 0, top / ph, 0)
    else:
        put_udim2(node, "Size", 0, round(item.w), 0, round(item.h))
        put_udim2(node, "Position", 0, round(left), 0, round(top))


def set_anchor(node: dict, item, ax: float, ay: float):
    """Change the anchor point without moving the element on screen."""
    put(node, "AnchorPoint", "Vector2", [_num(ax), _num(ay)])
    moved = copy.copy(item)
    moved.anchor = (ax, ay)
    set_rect(node, moved, item.x, item.y, item.w, item.h)


def snap(rect, xs, ys, tol):
    """Pull a rect's edges/centre onto nearby candidate lines.
    Returns the moved rect and the guide lines it snapped to."""
    x, y, w, h = rect
    gx = gy = None
    best = tol
    for edge in (x, x + w / 2, x + w):
        for c in xs:
            if abs(c - edge) < best:
                best, dx, gx = abs(c - edge), c - edge, c
    if gx is not None:
        x += dx
    best = tol
    for edge in (y, y + h / 2, y + h):
        for c in ys:
            if abs(c - edge) < best:
                best, dy, gy = abs(c - edge), c - edge, c
    if gy is not None:
        y += dy
    return (x, y, w, h), gx, gy


def snap_lines(items, moving_ipath, parent_box):
    """Candidate x and y lines: the parent's edges and centre, and every sibling's."""
    px, py, pw, ph = parent_box
    xs, ys = [px, px + pw / 2, px + pw], [py, py + ph / 2, py + ph]
    parent = tuple(moving_ipath[:-1])
    for it in items:
        if it.ipath[:-1] == parent and it.ipath != tuple(moving_ipath):
            xs += [it.x, it.x + it.w / 2, it.x + it.w]
            ys += [it.y, it.y + it.h / 2, it.y + it.h]
    return xs, ys


# ---------------------------------------------------------------- structure

def make(cls: str, x: float, y: float, w: float, h: float, parent_box) -> dict:
    kind = KINDS[cls]
    px, py, _pw, _ph = parent_box
    node = {"Name": kind["label"].title().replace(" ", ""), "ClassName": cls,
            "Properties": copy.deepcopy(kind["props"])}
    put_udim2(node, "Size", 0, round(w), 0, round(h))
    put_udim2(node, "Position", 0, round(x - px), 0, round(y - py))
    if kind.get("corner"):
        set_corner(node, kind["corner"])
    return node


def insert(model: dict, parent_ipath, node: dict) -> tuple:
    kids = node_at(model, parent_ipath).setdefault("Children", [])
    kids.append(node)
    return tuple(parent_ipath) + (len(kids) - 1,)


def remove(model: dict, ipath) -> dict:
    return node_at(model, ipath[:-1])["Children"].pop(ipath[-1])


def duplicate(model: dict, ipath) -> tuple:
    node = copy.deepcopy(node_at(model, ipath))
    xs, xo, ys, yo = udim2(node, "Position", (0, 0, 0, 0))
    put_udim2(node, "Position", xs, xo + 16, ys, yo + 16)
    kids = node_at(model, ipath[:-1])["Children"]
    kids.insert(ipath[-1] + 1, node)
    return tuple(ipath[:-1]) + (ipath[-1] + 1,)


def reorder(model: dict, ipath, delta: int) -> tuple:
    """Move one step forward (+1, drawn later) or back (-1) among GUI siblings."""
    kids = node_at(model, ipath[:-1])["Children"]
    i = ipath[-1]
    j = i + delta
    while 0 <= j < len(kids) and kids[j].get("ClassName") not in GUI_OBJECTS:
        j += delta
    if not 0 <= j < len(kids):
        return tuple(ipath)
    kids[i], kids[j] = kids[j], kids[i]
    return tuple(ipath[:-1]) + (j,)


def container_at(items, x, y):
    """ipath of the topmost container under a point, () for the screen."""
    for it in reversed(items):
        if it.cls in CONTAINERS and it.contains(x, y):
            return it.ipath
    return ()


# ---------------------------------------------------------------- modifiers

def _modifier(node, cls):
    for c in node.get("Children") or []:
        if c.get("ClassName") == cls:
            return c
    return None


def corner(node: dict) -> float:
    c = _modifier(node, "UICorner")
    if c is None:
        return 0
    v = get(c, "CornerRadius", [0, 8]) or [0, 8]
    try:
        return float(v[1])
    except (TypeError, ValueError, IndexError):
        return 0


def set_corner(node: dict, radius: float):
    c = _modifier(node, "UICorner")
    if radius <= 0:
        if c is not None:
            node["Children"].remove(c)
        return
    if c is None:
        c = {"Name": "Corner", "ClassName": "UICorner"}
        node.setdefault("Children", []).append(c)
    put(c, "CornerRadius", "UDim", [0, _num(radius)])


def stroke(node: dict):
    """(thickness, (r, g, b)) of the border, or (0, black) without one."""
    s = _modifier(node, "UIStroke")
    if s is None:
        return 0, (0.0, 0.0, 0.0)
    color = get(s, "Color", [0, 0, 0]) or [0, 0, 0]
    return float(get(s, "Thickness", 1) or 1), tuple(float(c) for c in color)


def set_stroke(node: dict, thickness: float, color=None):
    s = _modifier(node, "UIStroke")
    if thickness <= 0:
        if s is not None:
            node["Children"].remove(s)
        return
    if s is None:
        s = {"Name": "Border", "ClassName": "UIStroke"}
        node.setdefault("Children", []).append(s)
    put(s, "Thickness", "Float32", _num(thickness))
    if color is not None:
        put(s, "Color", "Color3", [_num(c) for c in color])


# ---------------------------------------------------------------- undo

class History:
    """Snapshots of the model as JSON text, for undo and redo."""

    def __init__(self, limit: int = 200):
        self.limit = limit
        self.undo_stack: list[str] = []
        self.redo_stack: list[str] = []

    def clear(self):
        self.undo_stack.clear()
        self.redo_stack.clear()

    def push(self, model: dict):
        self.undo_stack.append(json.dumps(model))
        del self.undo_stack[:-self.limit]
        self.redo_stack.clear()

    def undo(self, current: dict):
        if not self.undo_stack:
            return None
        self.redo_stack.append(json.dumps(current))
        return json.loads(self.undo_stack.pop())

    def redo(self, current: dict):
        if not self.redo_stack:
            return None
        self.undo_stack.append(json.dumps(current))
        return json.loads(self.redo_stack.pop())


def dumps(model: dict) -> str:
    return json.dumps(model, indent=2) + "\n"
