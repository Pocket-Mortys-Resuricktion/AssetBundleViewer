# v1.3 — Cut content, and a bundle maker that tells you what else to change

**DRAFT.** Nothing here has been through a real test pass yet, and the bundle
maker's internal route has never been tried on a device. Edit freely.

Look inside every asset bundle in *Pocket Mortys*, export anything you find,
put your own version back in — and now build bundles of your own.

---

## Cut content

A new **Cut** tab holds **1,907 assets that were in an older build and are not
in 2.41.0 any more**, pulled from a scrape of 102 APKs going back to 1.0.5.
Sprites, textures, app icons, sounds, and 844 removed MonoScripts — each with
the versions it appeared in, where it lived in the build, and why it counts as
cut.

Advertising-SDK files and Unity's own built-ins are indexed but hidden behind
a checkbox. They shipped inside the APK, but they are not Pocket Mortys.

The desktop version has the same tab, from a plain clone: the index ships in
`cutcontent/` and the local server serves it.

## Build your own bundle

**✚ New bundle** in the toolbar, when the local server is running. Give it a
name, drop in your PNGs, say what you are adding, and it builds the bundle and
every edit the game needs to notice it.

The point is the part people miss. Adding a new avatar means changing four
other things, and every one of them fails *silently* — the game logs nothing
of its own, so a mistake just means nothing appears. So the panel lists them
before it builds anything:

| | |
|---|---|
| `BundleAssetAssignment` in `appdata` | which bundle an asset id lives in |
| `PlayerAvatarInfo` in `spdata` | the avatar the shop offers |
| `MortyInfo` in `spdata` | stats, division, attacks, dex number |
| the `PlayerAvatar` / `Morty` sections in `text` | the name, in 11 languages |
| `manifest.json` | so the bundle is asked for at all |

All of it done for you, with the files laid out where the game actually reads
them.

**Avatars and Mortys.** A Morty needs stats, an element, a division and an
attack list, so the row grows those fields when you pick one.

**External or internal.** External joins the downloaded bundles in Unity's
cache: copy the files across and play. Internal packs into the APK, which also
needs the APK rebuilt, all 155 bundles present, and the loader patched —
the panel says so, and says which parts it cannot do for you. **The internal
route is not verified.**

## Smaller things

- **Back and forward**, with Alt+← / Alt+→ and the side buttons on a mouse.
  Following a dependency and coming back no longer loses your search, your
  page or the asset you had open.
- **The website is 156 MB smaller.** Its audio is published as Ogg Vorbis
  rather than WAV: 312 clips, 173 MB down to 17 MB, which browsers play just
  the same. The desktop version still hands you the untouched WAV.
- **Exports land where the game reads them.** A rebuilt bundle used to be
  written under its own name, which the game never opens: a downloaded bundle
  is only ever read out of Unity's cache, and only uncompressed. Builds now
  produce that layout, with the right version folder when you point the server
  at a cache pulled off your device.

---

# v1.2 — Works on a phone, real categories, and a real zip online

Look inside every asset bundle in *Pocket Mortys*, export anything you find,
and put your own version back in.

**Browse all 4,024 bundles and 130,958 assets in your browser, nothing to
install:** https://pocket-mortys-resuricktion.github.io/AssetBundleViewer/

That page shows every sprite, texture, sound and data file, and lets you
download any of them. It cannot change anything — that is what the downloads
below are for.

---

## What's new since v1.1

All of it applies to **both** versions unless it says otherwise.

### It fits on the screen now

The page had no mobile viewport tag and not one media query, so a phone laid
it out at 980px and scaled the result down: the edges were cut off and the
pager sat below the bottom of a page that could not scroll. On a narrow
window the desktop did a smaller version of the same thing.

- The layout is **responsive**. Below 900px the filter sidebar becomes a
  drawer behind a **Filters** button and the preview opens as a full panel,
  so the list always gets the whole width.
- The toolbar, the top bar and the pager **wrap** instead of clipping
  whatever did not fit.
- Page height uses the part of the screen you can actually see, so the pager
  is always reachable.
- On phones the table keeps the two columns that identify a row and drops the
  rest, rather than squeezing four into 360px.

### Buttons look like buttons

The two tabs were borderless text, which is why people could not find **All
Assets**. They are proper buttons now, and the one you are on is filled in.
Every other flat outline — the toolbar, the pager, the asset actions, the
sidebar — is filled and shifts when pressed.

### A real zip online

Exporting a selection online used to save files one at a time, which browsers
throttle and warn about, and it refused outright above 300 of them. The page
now **writes a proper zip itself** — no library, nothing to install:

- **No file limit.** The ceiling is memory, and you get a warning before a
  very large selection rather than a refusal.
- Picking a **whole bundle** online now exports every published asset in it,
  instead of telling you it cannot.
- Progress is shown while it fetches, and anything that fails is reported
  rather than silently missing.

### Notes on assets, not just bundles

A note used to belong to a whole bundle, which is the wrong size when the
thing worth remembering is one sprite out of two hundred.

- **Every asset can be bookmarked and noted on its own**, alongside the
  bundle's own bookmark and note. Both are in the preview, clearly separated.
- **The two filters follow the tab.** On **Bundles** they narrow to bundles
  you marked; on **All Assets** to assets you marked; inside a bundle, to
  marked assets in that bundle. The sidebar says which it is counting.
- A starred row shows ★ and a noted row shows 📝, in both views.
- **★ Bundle notes** in the breadcrumb opens a bundle's own note without
  having to pick an asset first.
- Anything you saved before still loads, and Save/Restore carries both kinds.

### The preview scrolls properly on a phone

The picture was pinned while only the details beneath it scrolled, so on a
phone — where the preview fills the screen — the notes and dependencies were
left moving in a sliver. The panel is now one scroller on narrow screens,
with only the asset's name staying put. On a desktop the picture still stays
in view beside the details, which is the useful behaviour there.

### Bundles are filed by what they are, not what is in them

A bundle's category used to be the commonest asset type inside it, which put
**45% of the game in one pile called "Texture"** — a fact about Pocket Mortys
being a 2D game, not a way to find anything. It also duplicated the Asset
Type checkboxes, which answer that question exactly rather than by guess.

Bundles are now filed by subject, read from the name and, for the downloaded
ones, their path in the game's own asset tree: **Characters**, **World &
buildings**, **UI**, **Battle & attacks**, **Multiplayer**, **Shop &
crafting**, **Effects**, **Localisation**, **Sprite atlas** and more — 19
groups, the largest holding 20%. Every asset's exact type is still recorded
and still filterable, so nothing is lost.

Scenery named after a character stays scenery: the Morty Lab's walls and
signs are World & buildings, while Snowball, who is a Morty, is not filed
under snow.

### Marks you can see and reach

- **A star on the left of every row**, bundle or asset, marks it where it
  sits — no need to open it first.
- **Asset marks are amber, bundle marks are violet**, the same two colours on
  the stars, the note dots, the buttons and the panel headings, so you can
  tell at a glance which kind you are looking at.
- **The select checkbox has a column of its own**, between the name and
  whatever follows. It used to float over the size column and appear only on
  hover, which on a touch screen meant it could not be reached at all. Star
  and checkbox are now in the same place on every kind of row.
- **Grid thumbnails say where the bundle lives** — *in the APK*, *downloaded*
  or *yours* — across the top, so you can tell before opening it.
- **An ✕ in the search box** clears it in one tap.
- **"Identified only" is hidden** when every bundle already has a name, which
  is the case for the shipped collection, where it filtered nothing.

### Fixes

- The page **opened in grid while the List button was highlighted**, because
  the saved view was read without telling the toolbar. Both come from one
  place now.
- Online now **starts on All Assets in grid**, which is what the published
  copy is for.
- Online no longer says **"Server offline"**. It checked for a server before
  working out that it was the online copy, then kept asking every eight
  seconds for one that was never coming.
- **All Assets in list mode** opened on a few hundred GameObjects called "1"
  to "6" and three called "?", because only the grid put assets with a
  picture first. Both views use the same order now.
- **Deselecting the last item leaves select mode**, and so does **Clear**.

---

---

## Which download do I want?

**`PocketMortysBundleCatalog-v1.2-complete.zip`** — everything, bundles
included. Unzip it and double-click `run.bat` (Windows) or run `./run.sh`
(macOS, Linux). Nothing else to find or set up.

**`PocketMortysBundleCatalog-v1.2-tools.zip`** — the programs only, for
anyone who already has their own bundles or who cloned the repository.
Point it at your folder:

```
python catalog_server.py "C:/path/to/your/bundles"
```

Both need **Python 3.9 or newer**. The launcher installs the rest.

---

## What the desktop version does

- Preview anything in the bundle, read straight from the file
- **Export** an asset as PNG, WAV, TXT, OBJ or JSON — or a whole bundle as a zip
- **Replace** a `Texture2D`, `Sprite`, `TextAsset` or `MonoBehaviour` with a
  file of your own, then build a bundle you can put back on your device
- See the asset as it will actually look once rebuilt, re-encoded into the
  game's own texture format
- Drop your own bundles in beside the stock ones; they are marked **yours**

## Reading the game's data

Most of what a modder wants — stats, spawn points, shop contents, tuning
values — lives in `MonoBehaviour` assets. Pocket Mortys is an IL2CPP build,
so Unity stripped the information that says what fields those have, and every
other asset viewer shows them as an unreadable blob.

This one ships that information for 2,791 classes, so a spawn point reads as:

```json
{
  "m_Name": "Dimension6SpawnPoints",
  "PortalSpawn": { "x": 49, "y": 13 },
  "ArenaSpawnPoint": { "x": 36, "y": 20 },
  "RevivePoints": [ { "x": 89, "y": 49 }, { "x": 91, "y": 49 } ]
}
```

Export that JSON, change it, import it back, build the bundle.

## Where a modified bundle goes

The tool renames bundles so you can find things; the game does not know those
names, so anything written out is given its original name back. It also tells
you which file it wrote and where that file belongs.

| | what it is | where it goes |
|---|---|---|
| **in the APK** | 3,867 bundles | `assets/bin/Data/` |
| **downloaded** | 157 bundles | `Android/data/com.turner.pocketmorties/files/UnityCache/Shared/<name>/<version>/__data` |

Replacing a sprite usually rewrites the **atlas** it is packed into, which is
often a different bundle. The app names the file it actually wrote — that is
the one to replace.

## Known limits

- Audio cannot be replaced (FMOD sample banks). Exporting works.
- Meshes and animations export but cannot be imported.
- Textures must keep their original size.
- Compressed textures (ASTC, ETC2) are re-encoded on import, which is lossy.
- 11 of 130,958 assets cannot be decoded at all; they are listed when it happens.

---

*Unofficial, non-commercial fan project. Not affiliated with or endorsed by
the rights holders of Pocket Mortys or Rick and Morty. GPL-3.0; the licence
covers the tools, not any game content.*
