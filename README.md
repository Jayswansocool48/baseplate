# Baseplate

A dark studio for Linux where each of your Roblox systems (inventory, shop,
quests…) lives as its own project: scripts, GUIs and notes. Write Luau, draw
GUIs in the built-in designer, ask the AI assistant for help, and live-sync
everything into Roblox Studio with Rojo.

Runs on any distro with Flatpak: Bazzite, Fedora, Ubuntu, Pop!_OS, Arch and
others, on KDE Plasma, GNOME or COSMIC.

Baseplate was called Roblox Vault. Your systems are copied over on first start,
and the app offers to remove the old version.

![Baseplate icon](data/icons/hicolor/scalable/apps/io.github.jayswansocool48.Baseplate.svg)

## Install

```bash
flatpak install --user https://jayswansocool48.github.io/baseplate/baseplate.flatpakref
```

Then open **Baseplate** from the app launcher. The icon stays in your
Applications like any other app.

## Update

Updates show up in your software center (Discover, GNOME Software or the COSMIC
Store) next to your other apps. From a terminal: `flatpak update`.

## Uninstall

In the app: **Menu → Uninstall Baseplate…**. It removes the app, its icon
and all of its data, including Roblox Vault and the older zip version. You can also
uninstall it from your software center, or run:

```bash
flatpak uninstall --user --delete-data io.github.jayswansocool48.Baseplate
```

## Sync with Roblox Studio

Rojo is built into the app.

1. Install **Vinegar** (`org.vinegarhq.Vinegar` on Flathub) to run Roblox Studio on Linux.
2. In Studio, get the **Rojo** plugin from the Creator Store.
3. In Baseplate, pick a system and press **Sync** (Ctrl+R). In Studio:
   **Plugins → Rojo → Connect**. Every save now shows up in Studio.

Don't want live sync? **Build** (Ctrl+B) writes a `.rbxl` place file you can open in Studio.

## AI assistant

Press **Assistant** (Ctrl+J) to open the chat on the right. Pick who answers in
**Assistant settings** (the gear):

| Assistant | Cost | Your code goes to |
|---|---|---|
| **Ollama** | Free | Nowhere; it runs on your computer. Install from [ollama.com](https://ollama.com), then `ollama pull qwen2.5-coder` |
| **Claude** | Pay per use on your Anthropic API account | Anthropic |
| **ChatGPT** | Pay per use on your OpenAI API account | OpenAI |

A Claude.ai or ChatGPT Plus subscription doesn't include API use; get an API key
from the link in settings. Keys are stored only on your computer.

Under **Share** you choose what the assistant sees: the open file, and/or the
system's file names and notes. Code in replies has buttons to **Apply to file**
(Ctrl+Z undoes it), **Insert** at the cursor, save as a **New script…**, or
**Copy**. The assistant follows your naming rules: no `V2`, `_New` or `_Final`
names.

## Getting started

The start page walks you through it:

1. **Make a system** (Ctrl+Shift+N): one feature of your game, like `ShopSystem`.
2. **Add scripts and GUIs** (Ctrl+N): the dialog explains each kind (GUI,
   server script, client script, shared module) and checks the name as you type.
3. **Sync** (Ctrl+R) and connect the Rojo plugin in Studio.

Press **Ctrl+K** any time to find a command by name.

## The two tabs

- **Code**: edit scripts, notes and a GUI's raw JSON.
- **Design**: opens by itself when you pick a GUI. Draw and edit it on a
  pretend Roblox screen.

## Designing GUIs

Pick a tool, then drag on the screen. Click without dragging for a default size.

| Tool | Key | Makes |
|---|---|---|
| Select | V | Click to select, drag to move, drag a handle to resize |
| Frame | F | Frame: a box that holds other elements |
| Text | T | TextLabel |
| Button | B | TextButton |
| Text box | X | TextBox players can type into |
| Image | I | ImageLabel (paste the Roblox asset ID on the right) |

- Things you draw inside a frame become its children.
- Edges and centres **snap** to the parent and to siblings (pink guides). Hold
  Alt to drag freely.
- The panel on the right edits the selection: name, visibility, position and
  size, **Grow with the screen** (scale instead of pixels), what it's **pinned
  to** (anchor point), fill colour and opacity, corner radius, border, and text.
  With nothing selected it shows the screen's settings.
- **Layers** lists every element, hidden ones too. Arrange, duplicate and
  delete from its buttons.
- Arrow keys nudge (Shift: 10 px), Ctrl+D duplicates, Delete removes,
  Ctrl+Z / Ctrl+Shift+Z undo and redo, Ctrl+click selects the frame behind.
- Switch the screen size (desktop, laptop, tablet, phone) to check every device.
- **Try it** (P) lets you hover and click buttons like a player.

Every change also updates the GUI's JSON in the Code tab, so you can edit
either way. Save with Ctrl+S; with sync on, Studio updates.

**Limits.** The canvas is an approximation: Roblox fonts, images,
UIListLayout/UIGridLayout and scripts aren't simulated. Upload images to Roblox
yourself and paste the asset ID.

Baseplate 2.x had a Figma tab. 3.0 replaced it with the Design tab; GUIs you
imported from Figma open in the designer like any other, and the old Figma
token and cookies are deleted on first start.

## How projects are laid out

| Folder in the app | Lands in Roblox as |
|---|---|
| `server/` (Script) | ServerScriptService.Server |
| `client/` (LocalScript) | StarterPlayerScripts.Client |
| `shared/` (ModuleScript) | ReplicatedStorage.Shared |
| `gui/` (ScreenGui `.model.json`) | StarterGui |

Each project also has `notes.md` for writing down what the system does and how
it connects to your other systems. **Menu → Open project folder** shows the files.

**Names.** Names with version or status tags (`InventorySystemV3`,
`PlayerMovement_New`, `Weapon_Final`) are refused. Keep one clean name per
system and change it in place.

## Sound effects

Short sounds play for new files, sync, deletes and errors. Turn them off with
**Menu → Sound effects**. They're made from scratch by `tools/make_sounds.py`.

## Developing

```bash
python3 -m unittest discover -t . -s tests   # tests
python3 -m baseplate                      # run from source (needs the GTK packages)
./packaging/build.sh                         # build and install the Flatpak locally
```

### Publishing (one time)

```bash
./packaging/publish-setup.sh
```

This creates the GitHub repo with your `github-kit` (public, so GitHub Pages can
host the app), lists it in your apps catalog, makes the update-signing key, turns
on GitHub Pages, builds the app and installs it.

### Releasing an update

```bash
./packaging/release.sh 1.1.0 "What changed"
```

Every push to `main` is tested, built and published by
`.github/workflows/flatpak.yml`. Software centers then offer the update.

## Legal

Privacy policy, terms and the other policies are in `baseplate/legal/` and inside
the app (Menu → Legal & privacy). See [COMPLIANCE.md](COMPLIANCE.md) for the
20-item checklist. MIT License.

Not affiliated with or endorsed by Roblox Corporation.
