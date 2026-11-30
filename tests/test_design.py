import json
import unittest

from baseplate import core, design, preview


def gui():
    return json.loads(json.dumps(core.gui_template("Shop")))


def item(model, ipath, size=(1920, 1080)):
    items, _ = preview.layout(model, *size, include_hidden=True)
    return next(i for i in items if i.ipath == tuple(ipath))


class DesignTests(unittest.TestCase):
    def test_move_keeps_anchor_and_scale(self):
        m = gui()  # Main: centred with AnchorPoint 0.5 and scale position 0.5
        main = item(m, (0,))
        design.set_rect(design.node_at(m, (0,)), main, main.x + 30, main.y - 20, 400, 200)
        moved = item(m, (0,))
        self.assertAlmostEqual(moved.x, main.x + 30)
        self.assertAlmostEqual(moved.y, main.y - 20)
        self.assertEqual((moved.w, moved.h), (400, 200))
        pos = design.udim2(design.node_at(m, (0,)), "Position", (0, 0, 0, 0))
        self.assertEqual((pos[0], pos[2]), (0.5, 0.5))  # still centred on other screens

    def test_scale_toggle_keeps_place(self):
        m = gui()
        node = design.node_at(m, (0,))
        before = item(m, (0,))
        design.set_scaled(node, before, True)
        after = item(m, (0,))
        self.assertAlmostEqual(after.x, before.x, delta=0.5)
        self.assertAlmostEqual(after.w, before.w, delta=0.5)
        self.assertTrue(design.is_scaled(node))
        phone = item(m, (0,), (844, 390))
        self.assertLess(phone.w, before.w)  # grows and shrinks with the screen
        design.set_scaled(node, after, False)
        self.assertFalse(design.is_scaled(node))
        self.assertAlmostEqual(item(m, (0,)).x, before.x, delta=1)

    def test_anchor_change_does_not_move(self):
        m = gui()
        node = design.node_at(m, (0,))
        before = item(m, (0,))
        design.set_anchor(node, before, 0, 0)
        after = item(m, (0,))
        self.assertEqual((after.anchor, round(after.x), round(after.y)),
                         ((0, 0), round(before.x), round(before.y)))

    def test_insert_inside_frame_duplicate_reorder_remove(self):
        m = gui()
        items, _ = preview.layout(m, 1920, 1080)
        main = item(m, (0,))
        parent = design.container_at(items, main.x + 5, main.y + 5)
        self.assertEqual(parent, (0,))
        node = design.make("TextButton", main.x + 10, main.y + 60, 120, 40,
                           (main.x, main.y, main.w, main.h))
        ip = design.insert(m, parent, node)
        btn = item(m, ip)
        self.assertEqual((round(btn.x), round(btn.y)), (round(main.x + 10), round(main.y + 60)))
        self.assertEqual(design.corner(node), 8)
        dup = design.duplicate(m, ip)
        self.assertEqual(round(item(m, dup).x), round(btn.x + 16))
        back = design.reorder(m, dup, -1)
        self.assertEqual(back, ip)
        # UICorner is skipped when reordering among GUI elements
        self.assertEqual(design.reorder(m, (0, 1), -1), (0, 1))
        design.remove(m, back)
        self.assertEqual(len([c for c in m["Children"][0]["Children"]
                              if c["ClassName"] in preview.GUI_OBJECTS]), 2)

    def test_corner_and_stroke(self):
        node = {"ClassName": "Frame"}
        design.set_corner(node, 12)
        design.set_stroke(node, 3, (1, 0, 0))
        self.assertEqual(design.corner(node), 12)
        self.assertEqual(design.stroke(node), (3, (1, 0, 0)))
        design.set_corner(node, 0)
        design.set_stroke(node, 0)
        self.assertEqual(node["Children"], [])

    def test_snap(self):
        rect, gx, gy = design.snap((97, 10, 100, 50), [100, 300], [500], 6)
        self.assertEqual((rect[0], gx, gy), (100, 100, None))
        rect, gx, _ = design.snap((140, 0, 100, 50), [192], [], 6)  # centre snaps
        self.assertEqual((rect[0], gx), (142, 192))

    def test_history(self):
        h = design.History()
        m = {"ClassName": "ScreenGui"}
        h.push(m)
        m2 = {"ClassName": "ScreenGui", "Children": []}
        back = h.undo(m2)
        self.assertEqual(back, m)
        self.assertEqual(h.redo(back), m2)

    def test_restore_file(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.environ["XDG_DATA_HOME"] = d
            core.create_project("ShopSystem")
            rel = core.create_gui("ShopSystem", "ShopMenu")
            text = core.read_file("ShopSystem", rel)
            core.delete_file("ShopSystem", rel)
            core.restore_file("ShopSystem", rel, text)
            self.assertIn("ShopMenu", core.read_file("ShopSystem", "default.project.json"))
            with self.assertRaises(core.BaseplateError):
                core.restore_file("ShopSystem", rel, text)
            (core.config_dir()).mkdir(parents=True, exist_ok=True)
            (core.project_path("ShopSystem") / "figma-links.json").write_text("{}")
            core.remove_figma_leftovers()
            self.assertFalse((core.project_path("ShopSystem") / "figma-links.json").exists())


if __name__ == "__main__":
    unittest.main()
