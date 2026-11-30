import json
import unittest

from baseplate import core, preview


class PreviewTests(unittest.TestCase):
    def test_template_gui_lays_out_centered(self):
        items, notes = preview.layout(core.gui_template("Shop"), 1920, 1080)
        main = items[0]
        self.assertEqual((main.w, main.h), (320, 180))
        top = preview.TOPBAR_INSET
        self.assertAlmostEqual(main.x, 1920 / 2 - 160)
        self.assertAlmostEqual(main.y, top + (1080 - top) / 2 - 90)
        self.assertEqual(main.radius, 8)  # UICorner default
        title = items[1]
        self.assertEqual(title.text, "Shop")
        self.assertIsNone(title.bg)  # BackgroundTransparency 1

    def test_scaled_gui_and_hidden_elements(self):
        model = {"ClassName": "ScreenGui", "Properties": {"IgnoreGuiInset": True},
                 "Children": [
                     {"Name": "Title", "ClassName": "TextLabel", "Properties": {
                         "Size": {"UDim2": [[0.5, 0], [0, 40]]}}},
                     {"Name": "Hidden", "ClassName": "Frame", "Properties": {
                         "Visible": {"Bool": False}},
                      "Children": [{"Name": "Inner", "ClassName": "Frame"}]},
                     {"Name": "CloseButton", "ClassName": "TextButton", "Children": [
                         {"ClassName": "UIStroke", "Properties": {"Thickness": 2}}]},
                     {"Name": "Search", "ClassName": "TextBox", "Properties": {
                         "PlaceholderText": "Find an item", "Position": [[0, 0], [0, 300]]}}]}
        big, _ = preview.layout(model, 1920, 1080)
        small, _ = preview.layout(model, 844, 390)
        self.assertAlmostEqual(next(i for i in big if i.name == "Title").w, 960)
        self.assertAlmostEqual(next(i for i in small if i.name == "Title").w, 422)
        self.assertNotIn("Hidden", [i.name for i in big])  # Visible = false is skipped
        btn = next(i for i in big if i.name == "CloseButton")
        self.assertTrue(btn.clickable)
        self.assertEqual(btn.stroke[4], 2)
        self.assertIs(preview.hit(big, btn.x + 1, btn.y + 1), btn)
        box = next(i for i in big if i.name == "Search")
        self.assertEqual((box.text, box.placeholder), ("Find an item", True))
        # the designer keeps hidden elements (and their children) so you can find them
        every, _ = preview.layout(model, 1920, 1080, include_hidden=True)
        hidden = {i.name: i.hidden for i in every}
        self.assertTrue(hidden["Hidden"] and hidden["Inner"])
        self.assertFalse(hidden["Title"])
        inner = next(i for i in every if i.name == "Inner")
        self.assertEqual(inner.ipath, (1, 0))
        self.assertIsNot(preview.hit(every, inner.x + 1, inner.y + 1), inner)  # can't click it

    def test_zindex_paint_order_and_clipping(self):
        model = {"ClassName": "ScreenGui", "Properties": {"IgnoreGuiInset": True},
                 "Children": [{"Name": "Box", "ClassName": "Frame", "Properties": {
                     "Size": [[0, 100], [0, 100]], "ClipsDescendants": True},
                     "Children": [
                         {"Name": "Top", "ClassName": "Frame", "Properties": {"ZIndex": 5}},
                         {"Name": "Bottom", "ClassName": "Frame", "Properties": {"ZIndex": 1}},
                         {"Name": "Pad", "ClassName": "UIPadding", "Properties": {
                             "PaddingLeft": {"UDim": [0, 10]}}},
                         {"Name": "List", "ClassName": "UIListLayout"}]}]}
        items, notes = preview.layout(model, 800, 600)
        self.assertEqual([i.name for i in items], ["Box", "Bottom", "Top"])
        self.assertEqual(items[1].x, 10)  # UIPadding
        self.assertEqual(items[2].clip, (0, 0, 100, 100))
        self.assertTrue(any("UIListLayout" in n for n in notes))

    def test_not_a_gui(self):
        items, notes = preview.layout({"ClassName": "Folder"}, 800, 600)
        self.assertEqual(items, [])
        self.assertTrue(notes)


if __name__ == "__main__":
    unittest.main()
