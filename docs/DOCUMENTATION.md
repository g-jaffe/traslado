# Traslado: documentation

The full notes on how Traslado works, how it is built and published, and what has and has not been tested.
For installing and using it, see the [README](../README.md).

- [The screens as they are now](#the-screens-as-they-are-now): each part of the app as it is in this version
- [How it works](#how-it-works): early modern Spanish, the index, sharing, the model's context and memory, speed
- [Building, publishing and running from source](#building-publishing-and-running-from-source)
- [What has been checked, and what has not](#what-has-been-checked-and-what-has-not), and the [layout of the code](#layout)
- [Version history](#version-history): the notes written with each version, newest first

Handwriting to text, with a model you run yourself, on a Mac or a Windows PC. Drop in scans, phone photos or
PDFs; the model reads each page and then checks its own draft against the image; you review the lines it doubts
with the original beside the text; export to Word, searchable PDF, Markdown or plain text.

The name: in Golden Age Spanish a *traslado* is a copy taken from an original, and *trasladar* is both to copy
out and to translate. The app is aimed at 17th and 18th century Spanish manuscripts, though it reads any hand.

## The screens as they are now

This part describes Traslado as it is in this version. The [version history](#version-history) further down keeps
the notes written as each change was made; where an older note disagrees with this part, this part is right.

### The library

Documents are upright cards with their cover (the first page, another page you pick, or a picture you upload),
their number of pages and sections, and their state ("Not transcribed yet", "2 lines to review"). Drop scans,
photos or PDFs anywhere on it, or press **Import**; each drop is one document. The toolbar has a search over the
documents' names, **Pause queue**, the model's state (a dot and a word; the gear opens Settings) and Import. When
there is no model, a notice offers to download one (see [First launch](#first-launch)).

### A document

One screen, in columns from the left: the **Index**, the **pages**, the **scan** of the open page, and the right
panel (the **transcription**, or one of the three panels below). The scan and the transcription each have a
handle to fold them away; the dividers between the columns can be dragged (the screen is drawn again when the
pointer rests, not at every move, so dragging stays smooth on a long document).

- **Toolbar.** Back to the library, the cover, the title (**Rename**, which also offers a title from the model) and
  the page shown. Then the control row: **Transcribe page** (in the colour of the work-in-progress animation; it
  reads "Transcribe N pages" when pages are chosen, and "Transcribe all N pages" on a document not started),
  joined by a short line to **Transcription controls**, of which it is a shortcut; **Keyword and entity
  extraction**; **Ask the model**. Then **Pause queue**, the model's state, and **Export**. A panel button opens
  its panel on the right; pressing it again, or **Close**, goes back to the transcription. On a narrow window the
  buttons keep their icons and lose their words.
- **The page list.** One row per page when narrow; wider, the pages are tiles, as many across as fit. Each tile
  shows its picture, its number and its state, divided by a bar ("5 | 2 to review"); where the words would be cut
  short, the state is a symbol (a flag and the count for lines to review). **Status colours** colours the tiles by
  state. Pages are grouped by the index: the top level is a heading panel whose title stays in view while its
  pages scroll by, the next level a box, and summaries a box within. **Search** opens the filters: a chip per
  page state, "Words in the text" (with `#` for keywords and bookmarks), and search by meaning. Drag over pages,
  or Ctrl/Cmd-click or Shift-click them, to choose several; the bar under the list then offers Transcribe again,
  Review again and Tag them. **Accept all suggestions** and **Reject all suggestions** act on the chosen pages, or
  all of them.
- **The scan.** Zoom (−, Fit, +, Ctrl+scroll), turn the page a quarter either way, **Overlay transcription** (the
  text drawn on the writing), the eye (hide everything drawn over the scan), **Focus area** and **Exclude area**.
  Dragging on the scan selects the lines under the box in the transcription, as a selection made there would be.
- **The transcription.** **Line by line** or **Page text** (headings, paragraphs and list entries, each written
  line still a piece of its own). **Review highlighting** (offered only on a page with something to mark) colours
  lines by their state; **Index titles** shows or hides the index's titles where each section and summary begins.
  Clicking one of those titles chooses that section and takes the page list to its pages (an index that is folded
  away stays folded). The page's keywords are listed above the text. Type straight into the text; a selected
  line to review shows what was transcribed and what is suggested, with **Accept suggestion**, **Type it myself**,
  **Keep original**, **Delete line** and **Make it a marginal note**.
- **Bottom bar.** The number of lines to review on the page, **Bookmark** (B), Undo and Redo, **Next flag** (N),
  **Review again**, **Accept all N suggestions**, **Reject all N** and **Mark page checked**.

### The index and its editor

The Index is the left column. Its head has **Pin** (pinned, it stays open; unpinned, it folds to the left edge and
opens while the pointer is over it), the title, **Depth** (how many levels are listed) and **Edit**. Each entry
shows its pages; a dot marks entries with lines to review. Clicking an entry goes to its first page.

**Edit** (or a double click on the list) shows the same column as text, laid out where the list was so little
moves: one entry a line, `#` for the top level, `##` and `###` below it, then the title and `@ page.line` where it
starts. Summaries are entries of the level under their section. What is typed is saved a moment after the typing
stops, once every line can be read; a line that cannot be read is red and nothing is saved until it is put right.
The padlock at the end of a line keeps that entry exactly as it is through a rewrite by the model. **Info** unfolds
the notes on how an entry is written. **Insert selected line's position at cursor** writes `@ page.line` for the line
selected in the transcription. Under the text: **Notes to AI** for the index, then **Sections** (**Add sections**,
which keeps what is there, and **Rewrite sections**) and **Summaries** (**Add summaries**, green until the document
has any). **Done** goes back to the list. How the model builds the index is under [Structure](#structure).

### Transcription controls

From the top:

- **Document Wide Note | Page Specific Note** chooses which notes are being written: those given to the model
  with every page of the document, or with the open page only (after the document's). The frame is blue for the
  document and dashed green for a page.
- **Note Library**: the notes kept for reuse, with a search box. Each has an abbreviation, a name and its text,
  and a tick to add it to the notes being written. Two are built in: **ESP** (the rules for early modern Spanish)
  and **ABBR** (abbreviations expanded, the added letters in brackets). **Edit** opens a note in the custom note
  box to change it (then **Save** writes it back, **Save as…** keeps it as another); a note already in the
  document's notes is greyed out among the page's.
- **Custom Note**: notes of your own, in words. **Save to library** asks for an abbreviation and a name; **Suggest**
  has the model propose both.
- **Notes sent to the transcription model**: the notes exactly as the model is given them with this page, set out
  as a page: the document's (the built-in rules, the lead-in sentence the model is given, the custom note, the
  library notes) and then the page's, each in its colour from the library. A coloured wire runs from the library
  to it for each library note that is on, and a thick one from the custom note.
- **Page N**: **Transcribe page**, **Focus on area** (drag a box on the scan; the model reads only that part,
  enlarged, and you choose where its lines go) and **Exclude area** (draw an area corner by corner; it is painted
  over before the model sees the page). Excluded areas are listed under it.
- **Domain specific masking**: **Books**, **Mask occluded pages** (the strip of the facing page beyond the fold of
  an open book is painted over). **Text layout extraction**: **Split columns into separate images**. **Review
  settings**: **Model auto review after transcription** (the check against the scan that marks lines to review).
  Each switch explains itself in its tooltip.

### Keyword and entity extraction

**Tag all pages** and **Tag selected pages** stand in a panel of their own at the top, with the progress of a
tagging under them. Then a bar per category (how many entities, how many pages), and a chart of the pages each
entity is on, its height fixed so it does not jump, the bars rising as high as the names above them allow. Then
**Categories** (**Edit**; **AI assisted** has the model propose them) and **Entities**: sorting (entry order, most
pages, A–Z), all or by category, and the list, one entity a row in columns: name, switch, definition (click to
read all of it), category, pages. Switch entities on (click, or drag down the switches): they are drawn and named
in the chart, their names highlighted in the text in their category's colour, and the page list shows only their
pages until they are switched off.

### Ask the model

A list of conversations; each opens in its own panel (back to the list, rename or forget in its menu). A question
is answered in steps: first the model decides from the question alone whether a short answer is wanted or
everything of a kind ("find every …", "list all …", "group them by …"); then it reads the transcription, in parts
that fit its context, and names the pages that match with the passages that do; then it writes the answer from
those. A full answer is a list in groups, written a part of the pages at a time when it is long (see
[the version history, 0.56.0](#full-answers-of-any-length-the-pages-an-answer-is-written-from-0560)). While it works, the references found so far are listed, and the pages being read, then those the
answer is written from, are ringed in the page list. Each point of the answer links to its page and passage.

### Export

A scrolling preview of the whole document as it will be written, with "Page N" where each page begins, and the
choices: **Word**, **Searchable PDF**, **Markdown**, **Plain text**, **Traslado file** (for another Traslado user)
and **Figures** (the pictures as files, with their captions). For Word, Markdown and text: clean paragraphs under
the index's titles or line for line; a table of contents from the index, with a switch per level; pictures in
place, in an appendix or left out; lines not reviewed marked; the page image above each page's text; an index of
the entities at the end.

### Settings

The model (where it runs, which file, a test, what it is used for, comparing models on your checked pages, the
context size), the temperature limit, **Work in progress animation** (the style of the ring drawn round what the
model is working on: beads, dashes, comet, glow or still; its colour, speed and weight, with a live preview),
your name for the history of changes, the update check, Advanced (transcribe on import, build the index when the
last page is done, confirm line positions, short field names) and Uninstall.

### While the model works

- **The queue.** Every request waits its turn and the newest goes first; a long piece of work (the index, a
  question) gives way between its steps to a newer request and then carries on. Click the progress bar in the
  toolbar to see the queue with progress and times, reorder or cancel. **Pause queue** holds it: nothing new is
  started, and long work stops at its next step, until **Resume queue**.
- **Follow.** While the model works, the progress bar carries a **Follow** switch. On, the screen keeps up with
  the model: the page being transcribed and its text as it is written, the index's entries or the entity list as
  they are written (their panel is opened), the pages read for an answer. Opening something else by hand stops
  following without changing the switch.
- **The ring.** What the model is working on wears a moving ring (Settings decides how it looks): a page, a whole
  section (its pages then are not ringed one by one), the scan. The buttons that set the model to work take the
  ring's colour.
- **Times.** Estimates come from how long this model took for the same kind of work on this computer, smoothed so
  they do not jump with every update.

### Keys

Left and right arrows (or Page Up and Page Down) for the previous and next page, Home and End for the first and
last; up and down between lines; A accepts, K keeps, E edits, N goes to the next flag; B bookmarks; F follows;
T switches the overlay; Ctrl+Z and Ctrl+Y (Cmd on a Mac) undo and redo; Ctrl+A chooses every page shown.

# How it works

## Early modern Spanish

Each document has a switch, "Early modern Spanish hand", in its reading settings. It is on for new documents. With it on, the model is told
to transcribe as a palaeographer would: period spelling kept exactly and never modernised (u/v, i/j/y, ç, x for
j, missing accents, run-together words), long s written as s, struck-through words left out, and the check
pass told that a period spelling is not an error. Abbreviations are either expanded with the supplied letters
in square brackets (`dho` becomes `d[ic]ho`, the default) or left as written. On export, the brackets can be
dropped (`d[ic]ho` becomes `dicho`). New documents start with the settings last chosen.

These rules are prompt instructions. How well a given model follows them on real manuscripts has not been
measured: compare a few pages with the switch on and off before relying on it.

The rules also say that the letter r is often written in a shape that looks like an x ("pox" for por,
"hechax" for hechar), and that a true x is expected only where the period spelling has one (dixo, baxo).

## Structure

The index is built by the model from the transcription (`app/outline.py`), when the last page of a document is
transcribed (Settings, Advanced) or when you ask, in three steps:

1. **The units**, a few pages a call, each call told what was found before it: chapters, letters, title pages, as
   they stand. An epigraph before a heading belongs to that heading's section. When a call has named a section, the
   model looks again at the scan of the page it begins on to confirm or correct its title (an epigraph or a running
   head is not a title).
2. **The top level**, one call over the list from step 1: the document's two to five largest divisions (front
   matter, the main text, back matter, or the document's own Parts). Skipped under six sections.
3. **Summaries** (**Add summaries**), one call for each section with none inside it: the situations it is made of,
   one entry or several, a level under it.

The document's first line always starts a section. The entries appear in the index as the model writes them, and
the work gives way between calls to newer requests in the queue. A locked entry (the padlock) is sent with every
call and kept in code whatever the model returns: its place, level and title do not change. **Add sections** keeps
what is there and adds what is missing; **Rewrite sections** replaces what the model made. The text form of the
index and its editor are described [above](#the-index-and-its-editor).

## Sharing and merging

Export with **Include the source data** ticked saves a `.traslado` file: the document as it stands, finished
or not, with its scans, structure, keyword list and full history, and the export in the chosen format in an
`export` folder inside it (the file is a zip). Another Traslado user drops it on their library to review and edit
it, and can let their own model transcribe the remaining pages.

Dropping a file for a document you already have merges the two copies (`app/package.py`): histories are joined
by change id, pages read on only one side come across, and every line takes the latest decision either person
made. The file can go back and forth indefinitely. If both people change the same line, the later change wins
and the earlier one stays in the history. If both let a model read the same page separately, only one reading
can be kept (the one with more review work on it). Set your name in Settings so changes are attributed.

## Bookmarks and "#" in the search

- **Bookmarks.** B, or the Bookmark button in the bar under the page, puts a bookmark on the open page and lets
  you name it (without a name it is "Page N"). Click the name to rename it, × or B again to take it off. A
  bookmarked page has a small ribbon on its tile. Bookmarks travel in Traslado files and merge like other changes.
- **"#" in "Words in the text".** Typing # opens a list of the document's keywords and bookmarks. Keep typing to
  narrow it, ↑ ↓ to choose, Tab or Enter to complete. `#name` then shows the pages that carry that keyword or
  bookmark, and `#bookmarked` every bookmarked page. It combines with ordinary words (`#twine frost`). Names are
  written without spaces or accents: "Frost warning" is `#frost-warning`.
- **Tag counts.** The number of keywords on a page's tile is shown only while the pages are being filtered by a
  keyword (from the keyword list or with `#`).

## The export preview

The preview on the Export screen is the whole document in one scrolling column, as it will be written, with a
dashed line and "Page N" where each page begins (for the searchable PDF: the scans, one under the other). The
page number at the top follows the scrolling; typing a number there, or Previous page / Next page, scrolls to
that page. Changing the format or layout keeps the page you were on. "Back to review" opens that page.

## Fitting the model's context

The structure pass, the keyword list, tagging, the title and the model's search send the transcription as text,
in parts of whole pages sized to the model's context. Until 0.26.0 the size assumed three characters per token.
Numbered lines of early modern Spanish come to about 2.4, so a part could be a little too long and the server
refused it ("request (16448 tokens) exceeds the available context size (16384 tokens)"). Now:

- before dividing the text, the app counts a sample of it with the server's own tokenizer (llama-server has
  one) and sizes the parts from that; without a tokenizer it assumes 2.4 characters per token;
- if a call is still refused as too long, the app counts fewer characters per token from then on, divides
  what is left again and repeats the call. A keyword or search step is taken in two halves;
- a single page longer than the context is shown to the structure pass with shortened lines. If even the
  instructions do not fit, the message says to raise the context size in Settings, under Advanced.

## Graphics cards and memory (0.35.0)

- **The card used is the one with its own memory.** llama.cpp lists every graphics device it can use. On a laptop
  that includes the graphics built into the processor, which through Vulkan reports a large share of ordinary
  memory as its own. Traslado took the device with the most free memory, so on a laptop with an RTX 4060 it
  chose the Intel graphics and showed its size. Built-in graphics (Intel UHD, Iris, Arc Graphics; AMD Radeon
  Graphics; software renderers) are now never chosen, and llama.cpp is told to use only the chosen card
  (`--device`), so it does not spread the model over both.
- **nvidia-smi** is asked when llama.cpp gives no card.
- **Memory is shown as the system shows it**: 8 GB, not 8.6 (1024 x 1024 x 1024 bytes to the GB), in every place.
- Settings names the card used, and any built-in graphics it is not using.

## Temperature limit, speed and time left

- **Temperature limit** (Settings): a GPU and a CPU limit in degrees C for this computer. Before each page the
  app waits until the machine is 5 degrees below a limit it has reached. A model the app runs itself is also
  paused in place mid-page (the process is stopped and continued), so one long page cannot overheat it.
  Temperatures come from `nvidia-smi` where there is an NVIDIA card, from the Mac's own sensors on Apple
  Silicon, and from the system's sensors on Linux (`app/thermal.py`). A model on another computer cannot be
  measured from here: use "rest after every page" for that.
- **Speed and time left.** After the first page with a model, the app knows its seconds per page (recent pages
  count more) and shows the time left for each document, including documents queued ahead of it.

## How it is made fast

All structured calls go through `app/llm.py`, which applies the measured recipe from the Squeezer handoff:

- **Squeezer compact grammar** (`app/vendor/squeezer.py`, unchanged): one Squeezer per schema, built once;
  the wire schema and the format note are shown in the prompt; every answer comes back through `parse()`.
- **Thinking off** (`chat_template_kwargs`) and temperature 0 on every call.
- **MTP drafts** for the server the app starts: tried first, with a fallback to starting without, remembered
  per model file (`app/llama_runtime.py`).
- **Hard limits**: 300 characters per line and a bounded fix list in the grammar; a stream guard cuts a model
  that starts repeating itself, and the one retry adds the DRY sampler. DRY is not used on first attempts,
  because a faithful transcription may legitimately repeat.
- **Prompt order for caching**: instruction, schema and document settings first, then the image, then the
  draft, so a server's prompt cache re-reads as little as possible.
- **The check pass writes only what it would change**, not the page again.
- **Short field names** are a switch under Advanced, off by default, as the handoff asks.

The processing screen shows tokens written and seconds for the last call, for before/after comparisons.

# Building, publishing and running from source

## First launch

The app opens on the library. There is no setup screen: unless you change it, Traslado runs the model itself with
the llama.cpp inside the app, and picks the largest vision model it finds on the computer (models pulled with Ollama
are found automatically). If it finds none, a banner says so and pages wait. Everything about the model is under
**Settings**, in the library's toolbar.

**The default model.** When the app runs the model itself and finds no vision model on the computer, the
library offers to download one: Qwen3.8 27B, 4-bit (`Qwen3.8-27B-Q4_K_M.gguf` and its image projector
`mmproj-Qwen3.8-27B-f16.gguf`, from `bartowski/Qwen3.8-27B-GGUF` on Hugging Face; 18.3 GB together, about 24 GB
of memory to run). Nothing is downloaded until the button is pressed. The files go to the `models` folder of
the app's data folder; a download that was stopped or cut off carries on from where it was; when both files
are there the app uses them. The model and its source are set in `app/download.py`.

| Where the model runs | What happens | Speed features |
|---|---|---|
| Run it for me on this Mac (default) | The app starts the llama-server inside it and stops it when you quit. | Compact grammar, thinking off, MTP drafts when the model has them |
| Ollama or LM Studio on this Mac | Uses the server you already run. | Their JSON mode (they take no grammar) |
| On another computer | Any OpenAI-compatible address: a llama-server, a relay. | Whatever the test finds: the grammar when the server honours one. For drafts, start that server with `--spec-type draft-mtp`. |

"Test and use this model" asks the server what it supports and has the model read a sample image.

## Run from source

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python traslado.py              # its own window
    python traslado.py --browser    # no window: prints a local address to open in a browser

To try the interface without a model, start the stand-in server and give its address under "On another
computer":

    python tests/mock_llm.py --port 8099        # then use http://127.0.0.1:8099/v1

## Build the installers and publish them

The short way, on a Mac, from this folder:

    ./packaging/build_mac.sh

The first time, it offers to put the project in a GitHub repository of yours (`packaging/setup_repo.sh`). It
asks for the owner, the repository's name and whether it is public, then makes this folder a git repository,
commits it, creates the repository on GitHub, pushes, and offers to publish the version. After that it builds
the Mac app on this Mac as before. Say no and it only builds; `./packaging/setup_repo.sh` does the setup later.

- Signing in is done by GitHub's own tool, `gh` (the script offers to install it with Homebrew): it opens your
  browser and keeps the login in the Keychain. The scripts never ask for, see or store a password or token.
  Without `gh`, the script asks you to create an empty repository on github.com and pushes to that.
- The repository's address ("owner/name") is written into `app/repo_address.py`, which is committed to your
  repository. That is where the app looks for newer versions. It is an address, not a secret.
- **Until 0.31.2 the address was kept in `app/repo.py`, a file that comes with every copy of the source.**
  Unpacking an update over the project folder replaced it with an empty address, so every installer built
  after the first update never looked for new versions. `app/repo_address.py` is not part of the source that
  is passed around, so nothing overwrites it, and `release.sh` puts it back from the git remote if it is
  missing. Copies installed from those earlier builds cannot find out about updates: install 0.31.3 or later
  over them once, by hand.
- The release job on GitHub says "Update check: owner/name" in its log, or warns when the address is not this
  repository's.
- A private repository works for building, but nobody else can download from it and the app's update check
  finds nothing there, so the script leaves the address empty for a private one.

**Publishing a version:**

    ./packaging/release.sh

It commits what has changed, pushes, and pushes the tag `v<version>`. The tag makes GitHub build three
installers (`.github/workflows/release.yml`) and attach them to a Release, about 20 minutes later:

    Traslado-<version>-arm64.dmg            Macs with Apple Silicon
    Traslado-<version>-x64.dmg              Intel Macs
    Traslado-<version>-win-x64-Setup.exe    Windows 10 and 11

For the next version, raise `__version__` in `app/__init__.py` and run it again. If one of the three builds
fails, the Release is still published with the others.

**What people do the first time:** open `https://github.com/<owner>/<name>/releases/latest`, download the file
for their computer, and install it (Mac: open the disk image and drag Traslado to Applications; Windows: run
the Setup.exe, which installs for that user without an administrator password). On first launch Traslado
offers to download the default model from Hugging Face (18 GB, and it carries on where it stopped).

The installers are not signed, so the first launch needs one extra step:

- Mac: right-click the app > Open (macOS 14 and earlier), or open it once, then System Settings > Privacy &
  Security > Open Anyway (macOS 15 and later).
- Windows: "Windows protected your PC" > More info > Run anyway.

An Apple Developer ID (and notarisation) and a Windows code-signing certificate remove those steps. Neither
is set up here.

**Updates:** when Traslado starts it asks GitHub once for the latest release of its repository. If that is
newer, the library shows "Traslado X is available" with Download (the installer for this computer, opened in
the browser), What's new, and Skip this version. Installing over the old copy keeps documents and settings:
they live outside the app. The request carries nothing about the user or their documents. Settings > "Look
for a newer version when Traslado starts" turns it off; a copy built without a repository never looks.
The app does not replace itself: the person downloads and installs, as the first time.

### Building by hand

**Mac:** `./packaging/build_mac.sh` gives `packaging/dist/Traslado-<version>-<arch>.dmg`. It needs Python 3.10
or newer and an internet connection (it downloads the Python packages and llama.cpp's official macOS build).

- It builds for the processor of the Mac it runs on. GitHub builds both kinds (above, or "Run workflow" on the
  Actions tab, which builds without publishing).
- `brew install create-dmg` first gives the arranged drag-to-Applications window. Without it the disk image
  is plain but works the same.
- `LLAMA_TAG=b1234 ./packaging/build_mac.sh` ships a specific llama.cpp release instead of the newest.
- `TRASLADO_SKIP_REPO=1` skips the repository question.

**Windows:** in PowerShell, `.\packaging\build_win.ps1` gives `packaging\dist\Traslado-<version>-win-x64-Setup.exe`.
It needs Python 3.10 or newer and, for the installer, Inno Setup 6 (`winget install JRSoftware.InnoSetup`);
without Inno Setup it makes a .zip of the program folder.

- `-Backend vulkan` (the default) ships llama.cpp's Vulkan build, which uses NVIDIA, AMD and Intel graphics.
  `-Backend cuda` ships the CUDA build: faster on NVIDIA cards, several hundred MB bigger, and no use on
  anything else. `-Backend cpu` uses no graphics card.
- On Windows, documents and settings are in `%LOCALAPPDATA%\Traslado`. A copy that already kept them in
  `%USERPROFILE%\.local\share\Traslado` (running from source before 0.26.0) goes on using that folder.
- The window needs Microsoft's WebView2, which Windows 11 and current Windows 10 already have.

## The checks see nothing of this computer

`tests/test_core.py` runs with an empty home folder and working folder, no model folders from the environment,
no llama-server from the PATH or from a build made here, and the key kept in memory, not the Keychain. Before
0.27.1 they looked where the app looks, so on a computer with a model and llama.cpp installed the "no model yet"
check started loading the real model and timed out, and the checks that set an access key wrote to the real
Keychain entry.

## What has been checked, and what has not

Checked here (Linux, no Mac, no real model), by `python tests/test_core.py` (34 checks in 0.56) and by driving the
interface in a headless browser (Chromium) against the stand-in model server:

- the Squeezer self-test and the app's schemas; what is sent on a grammar server and on a JSON-mode server;
- a document through import, both passes, review decisions and every export; the Word file and the searchable
  PDF were reopened, and the PDF's hidden text was confirmed to sit on the measured line box;
- line boxes on drawn test pages: a clean one, and one with a dark scanner bed, a gutter shadow, mirrored
  show-through, a facing page at the edge and a tilt of up to 4 degrees; stray boxes and unlocated lines;
  the numbered-box confirmation with a stand-in answer, including answers that must be refused;
- reading a marked area, replacing its lines, page notes reaching both passes, and both surviving a merge;
- screens redrawing in place: scroll position and elements unchanged through updates while pages are read
  with a rest between them;
- structure: one pass, a 40-page document sent in parts, locked sections sent with every part and kept;
- sharing: a document passed between two libraries twice with changes on both sides, ending identical, with
  one history; damaged and hostile files refused;
- the temperature limit with simulated readings, and pausing and continuing a real process;
- first launch without setup; the app-started server's logic with a stand-in binary;
- every screen at 1280x860; the PyInstaller recipe and the frozen app's `--selfcheck` (on Linux).

Not checked, because it needs a Mac, a real model or real manuscripts. Expect to find things here:

- `build_mac.sh`: the app bundle, ad-hoc signing, the disk image, the llama.cpp download;
- **giving up a call on Windows.** A call "given up" (transcribe again, a changed instruction, stop) is ended
  by cutting its connection. How fast a waiting read notices that differs between systems: on Windows, shutting
  the connection down does not wake it at all, and closing it woke it late enough for the Windows build's check
  to fail now and then. Since 0.31.1 the app no longer depends on it: a call that can be given up runs in a
  thread of its own, and the app has its answer within about a second of giving it up, whatever the connection
  does (`test_call_given_up` checks this with a connection that never lets go). A call that is given up before
  it has begun is not sent at all;
- **the managed llama-server on Windows.** The check for the server the app starts itself
  (`test_managed_server`) uses a stand-in program that Windows cannot run, so the Windows build prints
  "NOT RUN on Windows" for it and carries on. Starting, pausing and stopping the real llama-server on Windows
  is therefore unchecked by the build;
- **everything about Windows packaging.** `build_win.ps1`, the Inno Setup recipe and the Windows half of
  `fetch_llama.py` were written without a Windows machine or PowerShell to run them. The fetch was tried
  against a made-up release only. Expect to fix things on the first run;
- **the GitHub side.** `setup_repo.sh` and `release.sh` were run against a stand-in for `gh` and a local
  repository, not against GitHub: the real sign-in, the "workflow" permission, repository creation and the
  release workflow (`release.yml`) have never run. The update check was tried against a stand-in server, not
  api.github.com;
- the native window, the Save and Choose-file dialogs, the Keychain;
- **the temperature limit on Windows.** Until 0.8.0 the model could only be paused in the middle of a call on
  macOS and Linux, so on Windows the limit applied between calls only, and the structure pass (several long
  calls with no pause between them when a document finishes) could run well past it. Now the model process is
  suspended on Windows as well (the system call Task Manager's "Suspend" uses), and the structure pass and
  the keyword passes wait to cool, and rest, between their parts. The Windows suspend was written without a
  Windows machine to try it on. A model on a server the app did not start still cannot be paused mid-call;
- **Ctrl-C with the window open.** Fixed by a route that does not depend on the main thread (which is inside
  the window system while the window is open); tried here with a main thread held outside Python, not with a
  real window on Windows;
- **reading the Mac's temperature sensors.** The code uses the same system interface other monitoring tools
  use, but it has never run on a Mac. Settings shows what it can read; if it shows nothing, the limit has no
  effect and the rest-between-pages setting is the fallback;
- pausing a llama-server that is using the GPU through Metal (pausing a process is standard; its effect on a
  model mid-generation on Apple hardware is untested);
- **the detector inside the Mac build.** The frozen app was built and self-checked with the detector on
  Linux only. It adds `numpy` and `onnxruntime` (roughly 60 MB in the app). I could not confirm from here that
  current `onnxruntime` releases still ship wheels for Intel Macs; if `pip` cannot install it there, pin an
  older release in `requirements.txt`. Without it the app still runs and uses the ink measurement;
- **line boxes on real manuscripts.** The detector was trained on printed and handwritten text in general,
  not on early modern hands, and here it has only seen drawn pages in a modern font. Expect it to be much
  better than before on page edges and show-through, and expect misses on very cursive or faded lines,
  interlinear additions and marginalia; those are what the dashed edge and the drag box are for. On a tilted
  page a box covers the whole slope of its line, so it is taller than the line;
- **giving up a call on a real llama-server.** The app closes the connection at once; how quickly the server
  then frees itself for the next call while it is still reading an image was not measured;
- **fold finding on real photographs.** It is tested on drawn pages with a clean dark gap between the leaves.
  A real gutter is a soft shadow, sometimes with the page curving into it; expect misses, and sometimes a
  mask that starts a little early or late. A fold that leans is masked with an upright rectangle at its
  average position. Whether a real model sets the "book" flag reliably is also untested; "Always look for the
  fold" does not depend on it;
- **how well a real model builds a keyword list, tags pages several at a time, or searches by meaning.** The
  mechanics are tested with a stand-in; the quality is not. Several pages per call is faster but asks more of
  the model: compare it with one page per call on a few pages before trusting it on a book;
- whether a real model answers the numbered-box question well (it is used only when its answer is consistent);
- how well a real model structures a real book, and whether its titles are good;
- reading accuracy, the early modern Spanish rules, MTP drafts together with image input, and speed;
- **the interface outside Chromium.** Every screen was driven in headless Chromium only. The Mac app shows the
  same pages in the system's WebKit view, and Windows in Edge's: the animated rings (SVG pictures made in the
  page), the `:has()` rules and `color-mix()` colours are newer features there. Smoothness (dragging a divider,
  the page list on a long book) was timed in headless Chromium on Linux, not on Windows or a Mac;
- **Ask the model on a real model.** Deciding between a short and a full answer, the passages each page gives,
  and a full answer written in parts with groups kept across the parts are tested with a stand-in that answers
  as told. Whether a real model keeps to the group titles it is given, and how long a full answer over a long
  book takes, are not measured;
- **the index, entities and notes on a real model.** The three steps of the index, the title checked on the scan,
  the categories and entities, the names the model suggests for a library note: the mechanics are tested, the
  quality is not.

## Licences

- `THIRD_PARTY_NOTICES.md` lists the software Traslado is built on and the licence of each part. All of it may
  be redistributed; none of it stops the source being public.
- When an installer is built, `packaging/collect_licenses.py` copies the licence texts out of the installed
  packages into the app (with Python's; llama.cpp's is in its own folder). Settings > Open-source licences
  opens that folder.
- iPhone photos (HEIC) are read with **pi-heif**, the reading-only build of the HEIC library. Until 0.27.1 the
  app used pillow-heif, the same code whose ready-made packages also carry the x265 encoder (GPL). The app
  never wrote HEIC, so nothing is lost. Someone running from source with pillow-heif already installed can keep
  it: the app uses whichever is there. Reading a real HEIC photo with pi-heif has not been tried here.
- The models are not in the repository or the installers; each person downloads them, under the model's own
  licence.
- **There is no LICENSE file for Traslado's own code yet.** Without one, a public repository lets people read
  the code but grants them no right to use, change or pass it on.

## Layout

    traslado.py              entry point
    app/main.py              window, lifecycle, logging
    app/server.py            local API (127.0.0.1 only, per-session token)
    app/pipeline.py          the two passes, the queue and the worker thread, the connection test, the model's other work
    app/modeltest.py         what a model is used for: the test of each task
    app/hardware.py          the computer's memory and graphics cards, and what fits
    app/download.py          downloading the default model
    app/settings.py          settings.json
    app/paths.py             where data, logs and the app's own files are
    app/keychain.py          the access key of a remote server, in the system's keychain
    app/uninstall.py         uninstalling
    app/llm.py               the model client: probe, grammar / JSON / free paths
    app/llama_runtime.py     the llama-server the app starts and stops
    app/models.py            finding models and their image projectors
    app/schemas.py           the transcription's schemas and prompts, the early modern Spanish rules, notes to the model
    app/detect.py            the text detector: where the lines of writing are
    app/models/              the detector network (PP-OCRv4 det, Apache-2.0; see NOTICE.txt)
    app/layout.py            matching lines to boxes; the older ink measurement (fallback)
    app/outline.py           the index: units, top level, summaries, titles checked on the scan, locked sections
    app/tags.py              categories and entities, tagging pages, Ask the model (short and full answers)
    app/embed.py             search by meaning with a small embedding model
    app/figures.py           pictures on the pages and their captions
    app/figexport.py         pictures in the exports and as files
    app/regularise.py        regularised spelling for the exports
    app/package.py           .traslado files: writing, checking, merging by history
    app/thermal.py           temperature sensors
    app/store.py             documents on disk
    app/ingest.py            PDFs and images to pages
    app/export.py            Word, PDF, Markdown, text
    app/web/                 the interface (no build step, nothing loaded from the network)
    app/vendor/squeezer.py   the Squeezer 0.7.0, unchanged
    packaging/               build scripts (Mac, Windows), repository setup, release, PyInstaller and
                             Inno Setup recipes, llama.cpp fetch, icon
    README.md                for the people who use the app: installing and using it
    docs/DOCUMENTATION.md    this file
    docs/images/             the README's screenshots
    tools/screenshots.py     makes those screenshots again, on the stand-in model (see its first lines)
    THIRD_PARTY_NOTICES.md   the software the app is built on, and its licences
    app/repo.py              reads the address of the repository this copy is published in
    app/repo_address.py      that address, written by setup_repo.sh (in your repository, not in the shared source)
    app/update.py            the update check
    tests/                   checks and the stand-in model server

Data: `~/Library/Application Support/Traslado`. Logs: `~/Library/Logs/Traslado` (`traslado.log`,
`llama-server.log`). The access key for a remote server is kept in the macOS Keychain, never in a file or log.

## Version history

The notes written as each change was made, newest first. They describe the app as it was then: later notes, and
[The screens as they are now](#the-screens-as-they-are-now), take precedence.

### A Traslado file opened on another computer: "parts.map is not a function" (0.59.2)

Opening a Traslado file turned two of the document's options into text: the library notes added to its notes (a
list) and the abbreviations' switch (which may be unset). The notes panel then failed on the text where it expected
the list. `package.clean_document` now keeps each option in its own kind, and carries a page's library notes too,
which it used to leave out; `store.upgrade` reads the text back into the list in documents already opened this
way, so they need not be imported again; and the panel no longer fails on anything that is not a list.

### The index is not emptied by its own later steps; summaries say what happened; the Intel Mac build (0.59.1)

- **Rewrite sections lost most of what it had found**, and showed no top level for it. The step that makes the
  top level (`outline.group`) also let the model name entries to drop ("not sections") and to fold into the next
  ("lead-ins"), up to 300 of each, and a weaker model, above all in a document of plates and pictures, named
  most of the list. Now an entry is dropped only if its title says it carries on or repeats the one before it;
  it is folded only if at most a dozen written lines lie between it and the next and it is not on a page with a
  picture; and if the model wants more than a quarter of the list gone, nothing is taken away. The parts it
  names are still used. Likewise the look at the scans (`review_titles`): if the model calls more than half of
  what it was shown "no section", those entries stay.
- **Add summaries**: a section the model's answer cannot be used for no longer ends the whole run (it is counted);
  sections from 1000 characters get summaries (it was 2500, which left out short letters and chapters); when
  nothing new was made, the summaries there were are kept; and a line under the index editor says what happened
  ("No summaries were added: every section is too short…", "The model's answer could not be used for 2 of 9
  sections (…)"), kept as `outline.note`.
- **The Intel Mac build**: llama.cpp publishes no ready-made Intel Mac build any more (none in its last 120
  releases). `packaging/fetch_llama.py` now builds `llama-server` there from the source of the same release the
  Apple Silicon app carries (`build_from_source`: one self-contained program, without Metal, for macOS 12 and
  later; some minutes on GitHub's machine). The same options were built and run here on Linux; the Mac build
  itself has not been run.

### The top bar (0.59.0)

- **The model and its queue are one piece** at the left of the bar (`modelQueue` in `app.js`), in the library as
  well as in a document, and always there, with the model off and nothing in line too: the model's state (opens
  Settings), what is in line with its progress and time left (opens the queue), **Pause** / **Resume**, and
  **Follow** (greyed while the model is not at work on this document).
- **Then** Transcribe page, joined to **Controls** (Transcription controls), **Keywords** (Keyword and entity
  extraction), **Ask** (Ask the model) and **Export**: tiles with an icon over a short word; the full names are
  their tooltips and the titles of their panels.
- **Everything in the row is the row's full height** (48px). Under 1320px the words go and the icons stay, in the
  same order. "Pause document" (this document's pages only) is a tile shown on windows 1640px and wider; on
  narrower ones the queue's own list does the same by cancelling or reordering. The pills that said "Not
  transcribed yet" are gone (the Transcribe button says it).
- Pause and Resume, and the model's words, have fixed widths, so nothing moves when the queue is paused.

### Page images for the index, entities and questions; steadier buttons (0.58.0)

- **Model also looks at page images** (Transcription controls, "Index, entities and questions"; the document's
  option `images`, off by default). On, building the index's sections, choosing categories, finding entities,
  tagging pages and the reading step of Ask the model are each given the page's picture with its transcription
  (`PICTURE_NOTE` in `tags.py` and `outline.py`, `SEARCH_IMAGE` for a question). A call takes one picture, so the
  pages are then read one a call: far slower, and a picture takes a large share of the context. Summaries, the
  index's top level and the writing of an answer still work from text alone. Ask the model says under its box
  when the option is on. Tested with the stand-in model only (every call carried a picture).
- **Buttons that ask to be clicked again keep their width** (`swapLabel`: both wordings are laid in the same
  place): Rewrite sections, the entity panel's rewrite, Focus area. Nothing beside them moves.
- **A new document shows its starting categories** in Keyword and entity extraction, above the two buttons that
  start a list; they no longer appear only while editing by hand.
- **AI Animation** is the name of the animation's card in Settings; a new installation starts with Glow at half
  speed ("Back to the default" gives the same). A setting already saved is kept.

### The README without the early-version warning (0.57.1)

The warning at the top of the README is gone; a plain sentence under the first screenshot still says that
what the model appears to write in the screenshots was prepared by hand. Published without new installers
(nothing in the app changed).

### README and documentation; the Intel Mac build; rings on sections (0.57.0)

- **README and documentation rewritten** for the app as it is now. The README has new screenshots of the
  Transcription controls, Keyword and entity extraction and Ask the model, and all the old ones made again
  (`tools/screenshots.py`, on the Cartas de una Peruana pages; what the model appears to write in them is written
  by hand in that script). This file now opens with [The screens as they are now](#the-screens-as-they-are-now),
  then how things work, building, what has been checked and the layout of the code; the notes of each version
  are below, newest first.
- **The Intel Mac build.** The build stopped at "No macOS x64 build in release b13368": that llama.cpp release
  has no Intel Mac files. `packaging/fetch_llama.py` now takes, when no `--tag` is given and the newest release
  lacks the build it needs, the newest of the last 120 releases that has it, and says which (`look_back`). The two
  Mac builds can then carry different llama.cpp releases; each records its own in `VERSION`. Tested against a
  stand-in list of releases only: GitHub's API could not be reached from here. If an older release lacks the
  `draft-mtp` drafts, the fetch says so when it can run the binary (it cannot on an Apple Silicon Mac building for
  Intel), and the app falls back to starting without drafts as before.
- **The ring on a part, a chapter or a summary's box** is drawn on the box's own border, which is hidden while the
  ring is there, with the box's own corners. It used to stand a few pixels outside, where it ran along the border
  of the panel around it or into the box beside it.

### Dragging a divider does not redraw the screen at every move (0.56.3)

Resizing a panel (worst with the keyword and entity panel and a long list of entities) was slow because every move
of the pointer drew the whole review screen again: about 65 ms a move here with 320 entities, each a "long task".
Now the pane is given its new width straight on its element at each frame (`sizeShow`), and the screen is drawn
again only when the pointer rests for 90 ms and when it lets go. What depends on a drawing (how many pages go
across the page list, the scan's fit to its pane, which chart labels fit) therefore settles when the hand
pauses, not continuously. Timed in headless Chromium, 40 moves of the divider with 320 entities: 39 long tasks
(2.6 s blocked) before, none after.

### The Transcription controls button keeps its outline (0.56.2)

It is outlined like the other panel buttons again (blue when open); only the line that joins it to the Transcribe
button is in the animation's colour.

### A section's title in the text does not open the index (0.56.1)

Clicked, it chooses the section and takes the page list to its pages. An index that is open is scrolled to the
entry; one that is folded away stays folded (`toIndex`).

### Full answers of any length; the pages an answer is written from (0.56.0)

- **"The answer was longer than the limit"** on a request for everything (92 pages matched) was the model running
  out of the tokens the one closing call allowed: neither the grammar nor the browser. The full reply is now
  written a part of the pages at a time (`tags.summary_full`). `full_plan` sizes a part by how many instances one
  answer has room for (a page counts for as many as it has quotes; about 95 tokens an instance; an answer may
  take 35% of the context, 6000 tokens at most). Each part is told the titles of the groups made so far and files
  its instances under them; a last small call writes the opening sentences from the whole list. A part whose
  answer still does not fit is written in two halves. The status says "writing the answer (part k of n)".
- **More from each page when everything is asked for** (`full`, decided by the model from the request, as
  before): a page may give 24 passages (it was 8), each up to 900 characters (it was 420), and its note may be 360
  characters (it was 180). If a step's answer does not fit, its pages are read in two halves.
- **While an answer is written, every page it is written from is marked** in the page list (the job's `src`, sent
  as `reading`). Until now the marks stayed on the pages of the last step read, which is what looked stale.

### The ring meets itself; one colour for the model's work (0.56.0)

- **Beads and dashes no longer jump or run backwards at a corner.** The marks were 12px apart on an outline whose
  length is no multiple of 12, so they did not meet where the outline begins and ends. `fitRings` (after every
  drawing) gives each box a picture made for its own size and corner radius, whose outline is declared
  `n x 12` long (`pathLength`), n being its real length over 12: the marks divide it exactly.
- **Having the model transcribe or rewrite** is in the animation's colour everywhere: the button in the top bar,
  Transcribe page in Transcription controls, Rewrite sections. A short line in that colour joins the top bar's
  button to the Transcription controls button beside it (it is a shortcut for the one in that panel).
- **Icons**: lines are 1.5 wide (1.8 before); the three panel buttons are drawn on the pixel grid at 1.3. The
  Transcription controls button is a feather quill.

### Slow dragging and a highlight left behind (0.55.2)

- **Dragging the page list's width** was slow in a long document since 0.55.0: `fitCaps` measured each page's
  caption and changed its class in turn, so the browser laid the list out again for every page, every frame. It
  now reads everything first and writes after, and measures each wording once. (Timed here after the change, in
  headless Chromium with 150 pages: 60 moves of the divider in 3.4 s at about 63 frames a second. It was not
  timed before the change, nor on Windows.)
- **The index's mark for where the page list is scrolled** (`.here`) was a white box: beside the chosen entry and
  the row under the pointer it looked like highlights left behind, and it stays until the list scrolls. It is
  now a short grey mark at the row's left. `markRail` also finds the first page in view by where the rows are
  on the screen (it used `offsetTop`, which counts from the section's box since sections became boxes).

- **The animation is one clean ring.** The moving styles were four strips of dots or dashes along the sides of
  a box: they piled up at the corners and ignored rounded ones. Every style is now a picture made in `animImage`
  (`app.js`): a rounded rectangle whose stroke is dotted, dashed or a single streak and slides along its own
  length, in the chosen colour, weight and speed, one picture for each corner radius the app's boxes have
  (`--an-img-4` ... on the root; `--an-s-<style>` for the samples). Nothing else is drawn in its path: the faint
  line under the beads is gone, a page keeps its own border colour, the open page's violet highlight is not shown
  under the ring, and the ring stands a few pixels clear of the box it is round. Glow is the plain ring with a
  shadow breathed on it.
- **The marks of work on a group of pages** (the blinking dashed line of a page waiting, the line and glow of a
  page at work) take the animation's colour, as does the index entry being read.

### No Help button in Transcription controls (0.55.1)

The Help button is gone. What it showed under each switch is now that switch's tooltip (Mask occluded pages, Split
columns into separate images, Model auto review after transcription), and the note on excluded areas is the
tooltip of their list. The panel's button in the toolbar is a control knob, where it was three sliders.

### The animation is yours to set; quieter pages; symbols for states (0.55.0)

- **Work in progress animation** (Settings): the ring round a page, a section or the scan while the model works
  on it has a style (beads, dashes, comet, glow, still), a colour, a speed (a quarter to four times) and a
  weight, chosen on a card whose preview wears the app's own `.orbit` class. Kept as `anim` in the settings
  (`settings.clean_anim`); `applyAnim` in `app.js` puts it on the root element as `data-anim` and the variables
  `--an-c`, `--an-t`, `--an-k`, which the style sheet draws from. Each style is written out whole in `app.css`.
  The ring of the open page (violet) is a different thing and does not change.
- **A section at work is ringed alone**: its pages carry neither the ring nor the marks of a group of pages.
- **Add summaries** is green while the document has no summaries yet.
- **Page tiles**: a bar stands between the page's number and its state, and the state is centred in its part.
- **States as symbols**: where a state's words would be cut short under a page, its symbol is shown instead
  (`STATE_ICO`; lines to review keep their count, as a flag and the number). `fitCaps` measures after drawing and
  remembers by page.
- **Transcription**: "Review highlighting" is offered only on a page with something to mark; "Index titles"
  switches the index's titles in the text off and on (kept in the browser's storage, like the other).

- **A section's title in the transcription** (the chip over its first line), clicked, shows that entry in the
  index (`toIndex`: the entry is chosen and scrolled to, the folded index opens); it no longer opens the editor,
  which a double click on the index does.
- **The index editor** stands where the list stands, to lessen the jump in and out of it: the same two header
  rows (Done where Edit was), its first line at the list's first row, 25px from line to line, the list's type,
  its text beginning at the list's left edge. (It is still wider than the list.) Its notes are folded behind a
  line with "Info" in it and show the three levels as an indented example, the `@ page.line` part in the colour
  of the insert button, which is now solid. "Saved as you type" is gone (trouble and "Saving…" are still said).
  The text panel has a colour of its own.

### The group progress under a narrow page list (0.54.3)

The progress of work on a group of pages (tagging, locating lines) under the page list was laid out for a wide
list: narrowed, the bar shrank beside Stop and the line under it wrapped. In `.gbar` it is now a grid at any
width: the name on its own line, the bar across the whole box, and under it what is being done ("Page 3/12")
with Stop at the end of that line. When the work is finished the bar is full and says "Done" (`aiBar(..., fin)`),
where it used to say "almost done…" over a second "Done".

### No label on the column divider (0.54.2)

Where a picture was divided into columns, the scan shows the dashed divider only; its "columns" label is gone.

### The connectors, in whole pixels (0.54.1)

- One conduit (`.nblane`) runs from the library's panel through the custom note's panel to the box of the page of
  notes, covering the 2px borders where it meets them. Its width is worked out in `notesBox` in whole pixels: 1px
  walls, 8px of room, the wires (3px, 4px apart), then a place for the custom note's own wire (6px).
- The library wires (`.nbthru`) run from the outer edge of the library's list to the outer edge of the page.
- The custom note's own wire (`.nbownw`, inside `.nbta` with the input) leaves the middle of the input's left
  side, turns a corner in the conduit and goes down to the page.
- The toolbar and the lines of text in these panels have whole-pixel heights, so none of this is drawn half a
  pixel off (checked at 1400 by 900 with the app's own fonts; another zoom or font can still give fractions).
- The page of notes is headed "Notes sent to the transcription model" and nothing else. Its height is set by
  `fitSheet` so the page's row of actions ends 22px above the bottom of the panel (at least 120px tall, at most 900).
- The page's row of actions, the tree to it and the box of the page of notes take the colour of the notes (blue
  for the document, green for a page); the row is shaded darker than the panels above it.

### Library, custom note, and the notes as sent (0.54.0)

In Transcription controls the notes are now three things in a column, joined by wires (`notesBox` in `app.js`):

1. the **Note Library** (its list shows four whole rows before it scrolls);
2. the **Custom Note** panel (the "Notes to AI" title, the PROMPT panel and the cards of switched-on notes are
   gone; a note is taken out by unticking it in the library);
3. **Notes sent to the model**: the notes as they are given with this page, set like a printed page in a box that
   scrolls. It shows the document's notes and then the page's, with the lead-in sentences the model is given
   (`schemas.DOC_LEAD`, `schemas.PAGE_LEAD`, sent to the page in the settings as `leads`), each piece in the colour
   it has in the library.

One wire for each library note that is switched on runs from the library's list through the custom note's panel
(`.nbthru`; the panel's left padding grows with the number of wires so the input never lies over them) to the
page. The custom note sends a thick wire of its own (`.nbownw`, blue for the document, green for a page; faint
while the note is empty). The page is composed in the browser from the same pieces and order as
`schemas.doc_context` and `schemas.page_note`; it shows the notes only, not Traslado's fixed instructions, and
where the server joins one-line notes into a single paragraph the page still shows them piece by piece.

The page's row of actions has its three buttons as equal tiles across the full width, icon over name.

### The entity chart uses its height (0.53.3)

The chart kept its upper part empty for names, most of it unused. Its height is still fixed (so the panel does
not jump), but the bars now rise through whatever the names do not need: rows over the tallest bar are added one
at a time until every entity that is switched on has its name (`kwPlots`: a loop over the number of rows, the
placing done anew at each). With nothing switched on the bars fill nearly the whole drawing; as entities are
switched on, the bars are scaled down just enough to seat their names.

### The switch over the library (0.53.2)

The switch between **Document Wide Note** and **Page Specific Note** is a row of its own at the top of
Transcription controls, over the Note Library (it decides what the library and everything under it show). The
custom note's row has its title "Custom Note" again. In the library, "Load" is called **Edit**, and the words
"for the document" / "for page N" beside the library's name are gone.

### The prompt being built: a pipe and wires from the library (0.53.1)

- **"Notes to AI"** is a centred title in larger letters; the line "for the document: given to the model with every
  page" is gone (for a page, "page N only" stands under the title).
- **The prompt's panel.** What the model will be given (the notes in use and the custom note) stands in a sheet
  with a double rule, marked PROMPT.
- **From the library to the prompt:** a wide shaded pipe joins the library's panel to the outer frame of the notes,
  and is there even when nothing is switched on. Inside it runs one wire for each note that is on, in that note's
  colour, from the edge of the library's list down to the edge of the prompt's panel. The pipe widens with the
  number of wires. (The wires are laid out in CSS from three fixed sizes on `.tcbox`: the library's lower padding,
  the title's height, the frame's padding.)

### One notes box with a switch: document wide or page specific (0.53.0)

- The separate "Page specific notes" box (and its "+" button) is gone. The notes box has a switch on the custom
  note's row, **Document Wide Note | Page Specific Note**, that says which note is being written; a dot on either
  side shows that it holds something. The choice is remembered.
- **The box shows which it is:** a whole blue frame for the document, a broken green frame on a green ground for
  the page, with the caption saying "for page N only (the document wide notes are given too)".
- **The Note Library follows the switch:** its ticks are the notes switched on for the document, or for this
  page, and its head says which. For a page, notes already in the document's notes (the built-in ones included)
  are shown ticked and greyed out and cannot be added again: the model would be told them twice.

### Small things (0.52.3)

- **Categories, edited by hand:** the boxes that opened between two categories as the pointer passed are gone;
  a new category is typed in the one box at the end and dragged to its place.
- **Books:** "Books photographed open" with its three choices is now "Books" with one switch, **Mask occluded
  pages** (on = the facing page is masked when the model sees a book; off = never). "Always look for the fold"
  is no longer offered; a document set to it keeps it until the switch is moved.
- **The rows of what the model is asked to do** (Sections, Summaries, Page ...), at the end of the tree from the
  notes, have a darker frame and a shaded ground.
- **A page's note library is folded** to its name and a bookshelf until that head is clicked; then its search box
  and list open. Every library's head carries the bookshelf.
- In the index's head, the word "Depth" comes before its sign.
- **A page's note library lists the two built-in notes too** (ESP, ABBR). For the document they are its two
  switches; for a page they are added to that page's notes like any other note from the library.

### The index editor saves as it is typed in (0.52.1)

- **No Apply button.** What is typed in the index's editor is saved 0.7 s after the typing stops (`autoStruct`;
  Ctrl+Enter saves at once), and only when every line can be read: a line half typed is left alone, shown in red,
  and a line under the box says how many such lines keep the text from being saved. The text is not set out
  again while the box has the focus (the cursor stays where it is); that happens when the box is left. Discard is
  gone with Apply; the box's own undo takes typing back.
- **The explanation** under the box now says what the # signs are: the level of an entry in the hierarchy, # the
  top level, ## a subsection of the # above it, ### a subsection of that ##; then the title and "@ page.line".
- **"Insert selected line's position at cursor"** replaces "Add at the selected line": it puts the place of the
  line selected in the transcription ("@ 12.3") into the text where the cursor is. On an empty line it begins a
  whole entry ("# New section @ 12.3", or the line's own words when it is a heading).
- In conversations, the count under "Conversations" ("N about this document") is gone.

### A least size for lettering; the library over the notes; live selection from the scan; chart names (0.52.0)

- **Nothing is lettered smaller than 13 px.** 134 rules of the styles (and a few sizes set in the script and the
  drawings) asked for 9 to 12.5 px: page counts, hints, capitals over sections, chips, the chart's axis. All are
  13 px now (`--min-font`), and a check in the tests keeps it so. The one exception is transcription laid over
  the scan, which is fitted to the height of the written line.
- **`--white` was never defined.** Thirty-nine rules used it as a background and got none. It is defined (#FFFFFF),
  so cards, boxes and panels meant to be white are.
- **The Note Library has a panel of its own over the notes to the AI** (for the document), on a solid ground, joined
  to the notes' frame by a connector in four of the notes' colours; the notes' frame has a solid ground too.
- **Selecting from the scan.** While a box is dragged over the scan, the lines it has taken in are framed there
  and marked in the text as they come and go. On release, in the page text, the lines are selected as a selection
  made there by hand is (the browser's own selection over them, with the text focused), when they follow one
  another; otherwise they keep the marking.
- **Names in the entity chart.** Every entity switched on is named when there is room: a name stands just over
  its own bar (the bars to its right are no taller), and goes a row higher only where names or their lines would
  cross. Before, names stood in a staircase wholly above the tallest bar, and only six beyond the categories'
  tops were named. The drawing's height stays fixed; names that still cannot fit are left out, those of the
  categories' tops before those switched on.

### Entity switches filter the page list; tagging in a panel of its own (0.51.1)

- **One switch for the chart and the page list.** Switching an entity on (in the list, or by its bar) also adds it
  to the page list's tag filter, and switching it off takes it out (`kwSet`). Removing the filter's chip in the
  page list switches the entity off too. The tag filter now shows pages tagged with **any** of the entities that
  are on (it used to ask for all of them, which with several on showed almost nothing). An entity no page is
  tagged with is shown in the chart only: it would filter every page away. "Show their pages" and "Show every
  page" are gone; "Switch off" clears both.
- **Tagging** ("Tag all pages", "Tag selected pages", its progress) stands in a panel of its own at the top of the
  keyword panel, over the plots, its buttons centred.

### Transcription controls as an AI box; dragging on the scan selects lines (0.51.0)

- **The look of the other notes to the AI.** "Notes to AI" is the topmost label; the notes (library, notes in
  use, custom note, the page's notes) stand in a blue frame, and a tree runs from it down to a row for the page:
  **Transcribe page** first, orange like every action that writes over what is there (blue when the page has
  nothing yet), with the page sign of the top bar; **Focus on area** (a square with short strokes round it) and
  **Exclude area** (a square crossed out). The same two, with their signs, are in the scan's toolbar.
- **Dragging on the scan selects lines.** A box dragged over the scan now selects the lines of writing it runs
  over and shows them selected in the transcription (the counterpart of selecting text there, which frames its
  lines on the scan). A line counts when the box covers its middle or two fifths of its height. To transcribe a
  part of the page again, press **Focus on area** (in the controls or the scan's toolbar) and then drag: that
  one drag marks the area, as every drag did before.

### Notes keep their lines; saving comes alive while typing (0.50.1)

- **Line breaks in notes are kept.** Notes were stored with every run of white space, line breaks included, made
  one space. `schemas.note_text` now keeps the lines (spaces inside a line single, several empty lines one) for the
  document's notes, a page's notes, the notes in the library and the copies added to a document or page. The model
  is given them the same way: on the lead-in's line when every note is a single line, else under it, line by line.
- **Save and Save to library** are enabled as soon as there is something to save, while the box still has the
  focus (the panel is drawn again at each keystroke).
- **Switching a note on in the library while it is open in the Custom Note box** closes it there: the box is
  emptied, or, if it held changes not yet saved, keeps them as a custom note.

### Notes with an abbreviation and a name; editing a loaded note; panels; the index's head (0.50.0)

- **A library note has an abbreviation and a name** (`name` is the abbreviation, as before; `title` the name, up
  to 60 characters). Both are typed in the row that appears on "Save to library", and **Suggest** fills both
  (`/api/notes/name` now answers `{abbr, name}`). The library shows the name before the text and searches it;
  a note's card is headed "ABBR · Name".
- **Load** takes the note out of the notes in use (it is in the box to be changed, not also added as it was) and
  the Custom Note row says which note is being worked on ("editing LS · Long s"), with **Save** (written back to
  that note), **Save as…** (another note, with an abbreviation and name of its own) and **Close**.
- A note's card has its arrow, and opens on a click, only when its text does not fit on its one line.
- **Three panels** in Transcription controls: the Note Library on a solid blue-grey ground; the notes in use, the
  custom note and the page's own notes (with their smaller library) on white; the controls under them (this page,
  masking, columns, review) on grey with ruled rows.
- **The index's head** is two rows: Pin at the far left with "Index" as a centred title in the serif face; under
  it the depth of levels ("Depth") at the left and Edit at the right.
- **Unpinning** the index with the pointer still on it left it open until the pointer came back: the clicked
  button kept the keyboard focus, which held it open. It now folds as soon as the pointer passes its right edge.

### The index: Pin at the far left, held open by where the pointer is (0.49.1)

- **Pin** is the first thing in the index's head, at the far left, before the word "Index"; **Edit** stays at the
  right. Both are wider (72 px with their word, 44 px as an icon), and the index is never narrower than 320 px, so
  both words fit.
- **Unpinned, the index no longer folds when the pointer leaves it upwards or downwards.** It opens when the
  pointer comes onto it and stays open until the pointer goes past its right edge (`onRailMove`: the class `show`
  on the rail, in place of the `:hover` rule). Moving up into the top bar while reaching for Pin keeps it open.

### Transcription controls: one panel, the library first (0.49.0)

- The panel is called **Transcription controls**; its button says "Close". "Whole document" is gone as a card:
  its two settings are switches at the foot of the one card, **Split columns into separate images** (under "Text layout
  extraction"; off = the picture is transcribed in one go) and **Model auto review after transcription** (under
  "Review settings"; the checking pass). "The pictures" and "Figures" are no longer listed. The buttons for one
  page (Focus on area, Exclude an area, Transcribe whole page) stand under "This page".
- **The notes widget**, for the document ("Notes to LLM for Document") and for a page ("Page specific notes"),
  top to bottom: the **Note Library**, always shown, in a short list of its own that scrolls (about four rows; three
  for a page) with a box that searches names and texts; the cards of what is switched on; then **Custom Note**, with
  "Save to library" on the same row as that title. The name box and "Suggest" appear only once "Save to library"
  is pressed (Enter saves, Esc cancels).
- **Cards of notes that are on** show one line; a click anywhere on a card opens it in full and a second click
  folds it (an arrow at its left shows which). The cross that takes a note out is red, in a box of its own.
- **Borders**: the three light greys used for borders are a step darker (`--line` #D3D3DB, `--line2` #CBCBD4,
  `--line3` #B8B8C3).

### Notes with a library of prompts; settings regrouped; the entity list in columns (0.48.0)

**The notes widget** (`notesBox` in app.js) is one piece of interface used twice: for the whole document
("Notes to LLM") and for one page ("Page specific notes"). In each:
- what is typed is given to the model; under and over the box stand the prompts switched on from the library,
  each in full and in a colour of its own, so everything the model is told can be read;
- **Save to library** keeps what is typed under a short name. The name is typed (any length up to 24), or
  **Suggest** has the model give one of one to four capital letters (`POST /api/notes/name`, a 16-token call that
  waits up to 25 s for the model to be free). A name that is already there is replaced only after a second click;
- **Library** lists the prompts kept (`saved_notes` in the settings, now `[{name, text}]`; bare texts from before
  get a name from their first letters). A tick adds a prompt to these notes or takes it out (a copy is stored with
  the document or the page, `options.parts` / the page's `parts`, so a shared document carries it and a later
  change to the library does not alter it). **Load** puts a prompt in the box to change it, asking first when
  something else is typed. **Delete** removes it from the library.
- For the document, the library begins with two prompts that come with Traslado: **ESP** (early modern Spanish
  hand) and **ABBR** (abbreviations expanded, the added letters in brackets). They are the former checkbox and
  select; they are stored as before (`period`) and as `abbr`, which no longer depends on the Spanish hand
  (`schemas.abbr_on`; a document from before behaves as it did).

**Taken out of the settings:** the kind of document (the prompt now always says "a page of a document,
handwritten or printed"), the language and the names and words to expect (what a document had there is moved
into its notes when it is opened), "Have the model look over the document", "Find the figures / Find them again",
and "Look for the fold on every page now".

**Regrouped:** "Domain specific masking" (books photographed open) stands under the transcription controls and
the excluded areas; "Whole document" holds "Text layout extraction" (two pages or columns in one picture, with
what is known of the pictures and figures) and "Review settings" (the checking pass).

**The scan alone.** An eye button in the scan's toolbar hides everything drawn over the picture (lines, excluded
areas, figures, column divisions); it is remembered. While an area is being drawn or marked, they are shown.

**The entity list** is set in columns that line up down the list: name, a wide switch, definition, category,
pages. The switch turns the entity on in the chart (its bar marked and named, the others dimmed), in the solid
colour of its category, with the name in that colour too; pressing it and dragging over others switches them the
same way. A click on a definition opens it in full, and again closes it. "Switch off" and "Show their pages"
(the page list filtered to pages tagged with all that are on) stand over the list. The chart no longer changes
height: room is kept for the top entity of each category and six more names, and when more are on, the six
tallest are named.

### Transcription settings rearranged; notes for the whole document (0.47.0)

- **Notes to LLM** stands at the top of the settings panel and is now for the whole document (`options.notes`, up
  to 800 characters): it is given to the model with every page, in the part of the prompt that is the same for
  all pages ("Notes from the editor about this document ..."). "+ Page specific notes" opens a second box under
  it for the page that is open (the page's `note`, as before, given after the document's). The instruction
  library adds to the document's notes. Changing the notes does not transcribe finished pages again.
- **Transcription controls**: "Focus on area" (drag a box on the scan; that part alone is shown to the model,
  enlarged, and what it reads can replace lines, be added, or become a marginal note or a figure), "Exclude an
  area" (drawn corner by corner and painted over before the model sees the page) and "Transcribe whole page".
  Excluded areas are listed under the buttons when there are any.
- Taken out: the page's "Find the fold on this page" and "Locate the lines again" buttons; the dashed underline
  on the scan for lines whose position is only approximate (nothing could be done about it there); "Follow the
  model" among the whole-document settings (the Follow switch in the top bar does it).

### Full answers in groups; what a question finds, as it finds it (0.46.0)

- **A short reply or everything.** Before a question's pages are read, one small call (`tags.intent_step`, the
  request alone, 24 tokens) has the model set `full`: true when the request asks for everything of a kind (all
  instances, every mention, a complete list, or to have what is found organised into groups), false for a
  question. It is kept on the job (`full`) and decides the rest:
  - the reading of the pages (`search_step(full=True)`) asks for every page that matches and every passage in
    it, up to eight quotes a page (three otherwise);
  - the closing call (`summary_step(full=True)`) has its own schema and instruction: an opening sentence and
    `groups`, each with a title and one item for each instance with its references; up to 30 groups of 120
    items, and an answer of up to two fifths of the model's context (at most 8000 tokens). The short reply's
    limits (8 points, 700 characters) were what cut such lists down. The groups are stored as points with a
    `group`, and the conversation shows each group's title with its count over its points.
  A follow-up that asks for everything gets the same reply from the pages the conversation already holds, when
  those are enough. If the small call fails, the short reply is given.
- **While a question is answered**, the pages found so far are listed under its progress bar with the model's note
  and quotes for each (`live` on the search job), growing with every step.
- **What is being read is marked at the largest whole thing**: a part of the document when all of it is read, else
  a chapter, else a section's box, else single pages; this holds for every kind of work, a question included.
  The page list is brought to where the reading begins, at once (a smooth scroll was cut short by the next
  redraw, which is why pages being read were sometimes out of view), and again for the next two updates.
- **The index, scrolled.** The titles of the levels above stay at the top of the index list: the part, and under
  it the chapter when summaries are listed.
- Two classes named `live` clashed with an older rule of that name (a fixed height of 300 px): the running lists
  of entities and of a question's pages are now `sofar`.

### A table of contents in exports; the index editor follows summaries (0.45.0)

- **Table of contents.** Word, Markdown and plain-text exports can begin with a table of contents made from the
  document's index of sections, each with the page of the original it begins on (`export.contents(doc, levels)`;
  the export request's `toc`, a list of levels). It is on by default with every level; each level present has
  its own switch, and entries are set in by their place among the levels shown. In Word it is set like a printed
  book's (dots to a right-aligned page number) and the text begins on a new page. Changing any of the switches
  scrolls the preview to the contents. The searchable PDF and the Traslado file have none.
- **Following summaries in the index editor.** With Follow on and the editor open, the editor's text is kept on
  the line of the section being summarised, and so is the index list, at every update: each summary added above
  pushes the place further down, which is why following only when the model moved on fell behind.

### Pausing the whole queue; the settings line lets go of its button (0.44.0)

- **Pause queue / Resume queue** stands beside the model in the top bar of the library and of every document.
  Paused (`engine.held`, `POST /api/queue/hold {on}`), nothing new is started in any document: the call in hand
  is finished (a page, one part of an index, one step of other work), an index is put down as it stands (the same
  way it gives way to newer work) and goes on from there when the queue is let go. The model stays loaded and its
  widget says "Paused" ("Finishing" while the last call ends). The pause is not kept when Traslado is closed.
  The button that pauses one document's transcription is now called "Pause document".
- **The settings line.** The line that runs from a settings button to its panel ended in a piece from the panel's
  right edge to the "Close settings" button, which stayed. That piece is now drawn and then taken away again, from
  the edge towards the button, so the button stands free with its blue border.

### The Follow switch during any work of the model (0.43.1)

The Follow switch stood only in the transcription progress block, so it could not be seen or changed while the
model was at other work. It is now shown in the top bar, beside the queue, whenever the index, summaries,
entities, categories, tagging or a question are in line or running on the document (and F switches it, as during
transcription). Switched on in the middle of such work, it acts at once: the panel opens and the lists go to what
is being read (`followAi`, `followNow` in app.js).

### Following the model's other work; steadier times (0.43.0)

- **Lists follow new lines.** While the index is written, the index list and the editor's text follow the newest
  line if they stood at their end (within 30 px) before it came; scrolled up, they are left where they are.
- **Time left no longer jumps.** Every time shown (the progress bars, the queue, the document's time left, the
  library) goes through `steady(key, left, done)` in app.js. The raw figure, time gone / steps done x steps left,
  climbs while a step runs and drops when it ends. Now the *end time* is kept: between steps the clock only runs
  down; when a step ends the end time moves half way to the new figure; figures with no step count are followed
  slowly (about ten seconds to take one in). Work past its end time shows a second left until the next step.
- **Follow covers the other work.** With the document's Follow setting on: when the entities, categories or
  tagging start, the entity panel opens; when a question is asked, its conversation opens; when the index or the
  summaries start, the index opens (as if pinned, until the work ends or Pin is clicked). Each is opened once, at
  the start, so a panel closed by hand stays closed. The page list is scrolled to the pages being read, and while
  summaries are written the index is scrolled to the section they go under, which is marked.
- **The pages being read are marked** with the moving border of a page at work (`outline.reading`, and `reading`
  on a running job, in what the server sends): each page, or the section's box when all of its pages are read.
- **Entities and categories appear as the model writes them** (`on_part` in `tags.vocab_step` / `types_step`;
  the job's `stream`, joined to its `live` list). A question's answer is not streamed: its conversation shows the
  step it is on, then the whole answer.
- **Index head.** "Edit" (a pencil, opens the editor) and "Pin" are ordinary small buttons with icon and word;
  under 330 px of rail the word Pin goes, under 285 px the word Edit too. Only the buttons are clickable.

### Padlocks clear of the scrollbar (0.42.4)

In the index editor the padlocks were drawn at the right edge of the text box, under its scrollbar when the list
was long. They now stand left of it: the scrollbar's width is measured on the box (`syncStruct`), and where the
system draws scrollbars over the content only while scrolling (macOS), 12 px are left for one all the same.

### The index editor's two rows (0.42.3)

The model's work in the index editor is two rows, each always on one line: **Sections** with "Add sections" and
"Rewrite sections" (or "Create sections" when there are none), and under it **Summaries** with "Add summaries"
(off until there are sections). The editor is never narrower than 440 px, which is what the first row needs.

### Note boxes tall enough for their hint (0.42.2)

The "Notes to AI" box of the index editor showed two rows, and its hint text was cut off when the pane was narrow.
A text box marked `data-fit` (the notes boxes of the index, of the entities, of the page, and the hints in the
settings) is now given a least height that fits all of its hint text at the box's present width, and what is typed
in it up to 240 px (`fitAreas` in app.js: a hidden copy of the box lays the text out; it runs after every redraw,
on typing and when the window is resized).

### The index as it is written; a steady count of steps (0.42.1)

- **Rewriting the sections empties the list first** (but for locked sections: `outline.live` is set when the run is
  asked for) and the entries then appear one by one *while the model writes its answer*, not only after each call:
  `Client.structured(..., on_part=)` hands on the answer so far, as data, each time one more item of its list is
  complete (`llm._so_far` closes the unfinished JSON after the last complete item). The index calls and the
  summaries use it. What is shown is unchecked and may change when the call ends.
- **The count of steps no longer grows midway.** The check of titles on the scans was counted as one part per
  look, so "part 2 of 5" became "of 17" when it began. It is now one step, counted from the start, with its own
  text ("checking title 3 of 12 on its page") and the bar moving inside it (`outline.sub`, `subs`). The count
  can still grow in one case: a call that proves longer than the model's context, after which the rest of the
  text is divided again into smaller parts.
- **The index's progress is shown while its editor has the focus.** The document was not fetched again while a
  text box had the focus; the editor's text is held apart from the document, so the rail is now exempt.

### Work that gives way, titles checked on the scan, results as they come (0.42.0)

**Putting work down for newer work.** The queue does the newest request first. The index and its summaries used
to finish all their model calls before anything else could start. Now, between two calls, the index asks whether
anything newer is waiting (`store.newer_than`); if so it raises `outline.Paused` with what it has so far, the
engine stores that under `outline.resume`, marks the index "queued" and `paused`, and does the newer work. The
index then goes on from the call it had reached (stages: parts, review, group, summaries); nothing is asked twice.
Entities, categories, tagging, search and the other jobs were already done a step at a time and give way between
steps in the same way. What cannot be interrupted is a single model call: the newer work starts when the call in
hand ends. Starting the index anew clears a stored `resume`.

**Epigraphs and headings.** A quotation set before a chapter heading was being taken as the chapter's title.
Three things changed. (1) In the text given to the model, lines the transcription marked as headings carry
`[heading]`, and a row says where a picture or ornament stands; the instruction says that a title is the heading's
words joined, that an epigraph belongs to the heading after it (the section begins at the epigraph and is titled
by the heading), and gives a worked example. (2) In code: a title that is only a copied line of running text, with
no heading there, is dropped (`running_text`); a second entry repeating an open section's title where no such
heading stands is dropped; layout marks copied into a title are removed. (3) `review_titles`: an entry whose title
is in doubt (it does not match a heading line where it starts, or it starts on a non-heading line while a heading
follows close by) is looked at once on its page picture, with the lines around it, and the model answers: a
section (with its heading's line and title), a lead-in to the next section, or no section. At most 60 looks for
one index; a model that cannot be shown pictures leaves the titles as they are.

**Shown while the model works.** The index, the entity list ("Found so far") and the category names are shown as
they stand after each model call (`outline.live`, and `live` on the running job in what the server sends), and
may still be revised when the work ends. This costs no model time. It is per call, not per word: a short document
read in one call shows nothing until that call ends.

**Time for work other than pages.** Before its first step ends, an index, category or entity run gets a first
estimate from the model's measured reading speed and the amount of text. Page work has always used the measured
seconds per page for the model in use (kept in settings, across documents), so one page asked for alone shows a
time unless that model has never finished a page.

**Marginal notes.** A line was taken as a note when it was short and set apart; a paragraph's last word alone on
a line could qualify. Now a line the model calls a note is made text again when its left edge is that of at least
three full lines of the column and it ends inside the column, and a note at the left must begin clearly left of
the column (15 units or more). The transcription prompt says the same. The rule is about position relative to
the column, not about any one document's layout.

**The index.** The rail opens as wide as its longest line needs (up to the window less 420 px), and every entry is
one line. Two entries that share a page (summaries, most often) can each be chosen: a click selects the entry and
its line, and the current entry follows the selected line. Choosing an entry scrolls the page list so that the
entry begins under the titles that stay at the top; none is hidden under the filter row.

**The page list.** Each top-level section is a bordered panel. Its title stays at the top of the list while its
pages are scrolled, with the chapter's title under it where the chapter has a title line of its own, and each
box's title under those. (Markup: `.stop.part > .phd.l1`, then `.srun > .phd.l2` and `.sgrid` of boxes; a grid
item cannot be held past its own row, which is why titles are not in the grid.)

**Library.** The drop zone runs the full width of the window; the queue, the model and Import are at the right.

### Steady progress for the index; the queue shows progress and times (0.41.1)

- **The index's bar.** The part it is on was read from the engine's message, which changes with every pause to cool
  or rest, so "part N of M" only flashed. The part, the number of parts (the grouping step counted from the start)
  and the time it began are now kept with the document (`outline.part`, `parts`, `started`), and the bar shows them
  steadily with the time left worked out from the parts done.
- **The selected-pages bar** shows no progress of its own for *Transcribe again* and *Review again*: the queue shows
  those, and the bar is free for the next request. Tagging selected pages keeps its bar.
- **The queue.** `/api/queue` gives each request `frac` (how far it has come), `left_s` (what it still needs) and
  `eta_s` (when it is done, counting what stands before it): pages from the measured seconds per page, the model's
  other work from its steps done so far. Each row shows a bar with the count in it ("5 of 12 pages · 41%"), then
  "needs 6 min · done about 14:32", or "time not known yet" before a first step is done. The order buttons are ↑ and ↓.
- A click anywhere else closes the queue; moving the pointer off it does not.

### The index in three steps: units, top level, summaries (0.41.0)

The structure used to come from one pass that read the text a few pages at a time and gave every section a level.
No part of that pass saw the whole document, so a novel came out flat: title page, dedication and forty chapters all
at level 1. It is now three steps (`app/outline.py`), each doing what it can see:

1. **The units** (`build`, as before, a few pages a call): chapters, letters, title pages, as they stand, flat. The
   prompt now says not to gather them into larger parts, and that an epigraph or motto before a heading belongs to
   that heading's section (the section begins at the epigraph).
2. **The top level** (`group`, one call, no text: the numbered list of what step 1 found): the document's two to five
   largest divisions (what comes before the main text, the main text, what comes after; or the document's own Parts),
   each by the number of its first section and a name. The parts become level-1 sections and everything found moves
   one level down. The same answer may `fold` a lead-in (an epigraph listed on its own) into the section after it and
   `drop` entries that are no sections. Skipped under six main sections, and in *+ Add sections*; if the call fails
   the flat list stands. Locked sections are never moved, dropped or changed in level, and no part is put over a
   main section the editor locked at its start.
3. **Summaries** (`scenes`, the new *+ Add summaries* button; one call for each section that has none inside it and
   is at least `SCENE_MIN` characters long): the situations the section is made of, one entry or several, each a
   phrase of at most twelve words, a level under the section. They are marked `kind: "scene"`; running it again
   replaces the ones the model made and keeps locked ones.

Two sections may now begin at the same line when one stands inside the other (a part and its first chapter, a
chapter and its first summary): sections are told apart by place and level throughout (`tidy`,
`clean_user_sections`, the editor's text, the padlocks), are ordered outermost first, and the export writes each
one's heading.

Also: page cards are the same size in every section's box, however many pages a box holds (the gap between cards
inside a box now equals what parts cards of neighbouring boxes).

**0.40.2.** A section's title over its page cards is one line, cut with an ellipsis (it could take two, which made the
cards of neighbouring sections start at different heights); the whole title is in its tooltip.

### The index: no sections for continuations (0.40.1)

A long document's structure is worked out in parts. Every part was sent the same instruction, which ended "Every page
belongs to a section. The document's first line always starts one…": for a later part the model read "first line" as
the part's own and gave it a section, "Chapter One (continued)". Nothing said that an empty answer is a right one.

- That sentence now goes only with the part that holds the document's first page (`FIRST_PART`).
- A later part is told (`LATER_PART`) that it is cut at a page break, that its first lines carry on the section
  "<title>" begun at <page.line> (the last one found before it), that this section is not to be given again, and
  that `{"sections": []}` is a common and correct answer.
- The instruction says for every part that a section runs on over as many pages as it takes, and that "(continued)"
  and the like are never written unless the document's own heading says so.
- In code (`continuations_dropped`): a section titled as one already open, with or without a continuation mark, is
  dropped, as is one at the very place a later part starts that only repeats the open section. A new section wrongly
  marked "(continued)" keeps its place and loses the mark. A heading that says "continued" in the page's own text is kept.

### Ask the model: a list of conversations, each in its own panel (0.40.0)

Opening *Ask the model* shows the conversations there are as cards (name, the last answer, date, how many
questions), newest first; the chat bar under the list starts a new one. A card opens its conversation as a panel of
its own: a header with *‹ All* (Esc goes back too) and the conversation's name, the turns, and a chat bar that asks a
follow-up. The two buttons that used to stand over the chat (*+ New conversation*, *Conversations · n*) are gone.

- The header's *···* menu holds *Rename* (`PATCH …/searches/<id>` with `title`, kept on the conversation's first
  question), *Show its pages in the page list* (every page cited in the conversation; it replaces the per-answer
  *Filter pages*) and *Forget this conversation*, which is no longer beside the row that opens one.
- An answer that arrives while its conversation is not open puts a dot on its card until it is opened; a conversation
  being answered shows "Answering…" on its card, first in the list.
- State (`askView` list|chat, `askChat`, `askUnseen`) lives for the session: coming back to the panel returns to
  where it was left.

### One status bar for the model's work (0.39.7)

Every piece of work the model does for a document shows the same thing (`aiBar` in app.js): a bar that fills with
the time left counted down inside it, a line under it saying what is being done, and Stop where the work can be
stopped. It is used for categories, entities, tagging (all pages, and the run over selected pages in the page list),
the index's sections, figures, the look over the document, preparing a search by meaning, and an answer in *Ask the
model*. The time left comes from the steps done so far (`aiTrack`), else from what a step took the last time that kind
of work ran in the session; with neither the bar says "working…" and moves on its own. The buttons that start such
work share the `aibtn` styles (✦ create, + add, ↻ again).

Also: the top bar's status keeps its text ("Transcribing page N of M") through a pause to cool and the model starting
again, and only says "Waiting for the model" when there is none; *Several pages in one call* is always on and its
checkbox is gone; *Select these* reads *Select shown*; the model's entities never include one named as a category
is; the chart's y axis reads *Counts (pages)*; a name at the right end of the chart stands to the left of its bar's
line, which ends at the name.

**0.39.8.** The tagging buttons have their space under the line that parts them from the *Entities* title again (a rule
of 0.39.7 had taken it away), and the first reads *Tag all pages*.

**Entities panel, rearranged (0.39.7).** Under the charts: the *Categories* row (bold, with the category names and the
*Edit* and *✦ AI assisted* buttons), then *Entities* with its summary, the two tagging buttons, and only then the list
(which can be long). The entity chart is drawn at the pane's own width (one unit a pixel, redrawn when the width
changes), so its names, ticks and axis title stay at 12 px or more however narrow the pane is.

### A search's first answer (0.39.6)

The first search by meaning of a document answers "indexing" and prepares the document on a thread. The answer was
copied from the job after the thread had started, so on a busy computer a small document could be prepared before
the copy was made and the first answer already said "ready" with no hits (the Intel build's check caught it). The
answer is now copied before the thread starts. The check prints what it got when it fails.

**Guide lines over the scan (0.39.6).** A roughly placed line (`box_ok` false, drawn with a dashed underline) that
falls on a picture is no longer drawn there, unless it is the selected line: the lettering in a cover or a map gave a
clutter of lines across it. A line whose sides are not known is drawn as wide as the page's writing (from the lines
whose sides are known), not across the whole picture.

**Shift-click in the page list (0.39.6).** The run goes over the pages as they are listed: with a filter on, hidden
pages are not taken (the count matched no longer what was shown), and it works towards earlier pages too. With nothing
chosen yet the run starts at the page last clicked, else at the open page.

**Category bars (0.39.6).** A category's name stands inside its bar only where it fits; with a short bar it stands
beside the bar in dark text (it was white on white).

### Figures on dark pages; hover, search and toolbar fixes (0.39.5)

**Figures on a flat dark ground** (`app/figures.py`: `_dark_ground`, `_blocks`, `_on_dark`). E-book pages shown light
on black, and covers or plates set on a black screen, were either one whole-page "picture" or nothing: the finder
took the ground for a page that is all ink. Now, when the commonest colour of the picture is dark, without colour
and flat (30 % of the picture within a few levels of it), what stands on it as a solid block is taken by itself: a
block that is not paper-like (a cover, a coloured map) is a picture with exactly its own box; a light panel is looked
into as a page of its own, so a drawing in it is a picture and a panel that only holds lettering (a title set as an
image, a publisher's name) is not. A dark binding or a dark photograph is not flat and goes the old way.

**Review screen.**
- Hovering in the page text is worked out from the lines' boxes as the pointer moves (`flowHover`): a line stays lit
  while the pointer is anywhere in its rows, also in the space between them. Nothing is cached, so resizing or
  scrolling needs no recalculation.
- The reasons are no longer written over the page cards during a search by meaning (they are in the list).
- The status text in the top bar no longer says "Paused to cool" (the model widget does): it keeps showing the page
  being transcribed, or how many pages are done.
- The categories prompt (`tags.types_step`) treated the Notes to AI as background ("what the index is for"), after
  a stock list of examples and a "four to eight" rule. With notes it now opens with them as binding (categories they
  name are to be given exactly, in the editor's words and order), drops the examples and the count, and says the notes
  again after the text; without notes the general advice stands. (As for entities since 0.38.7.)
- A leftover style (`.mini`, 20 px wide) squeezed every small checkbox label: it made "Only these pages" sit on the
  "Top" selector and "Review highlighting" run into the page's tags. Removed; the tags have their own row.

### Editing the index: a pane as wide as its lines, the same buttons as elsewhere (0.39.4)

While the index (the structure) is edited, its pane is as wide as the longest line needs (`stWidth()`: at least 320 px,
and never more than the window can spare beside 560 px for the rest), so no line needs scrolling sideways; it follows
the typing. Its buttons match the entities panel: *+ Add at the selected line* for the manual addition, and under
*Notes to AI* one *Sections* row with *+ Add sections* (new: `keep` on `POST …/outline/build` — every section there is
stays, with its padlock as it was, and the model only adds what is missing) and *↻ Rewrite sections* (asks for a
second click; keeps only the locked ones), or *✦ Create sections* when there are none.

### Ask the model: progress bar, quieter answers (0.39.3)

- While an answer is made, its bubble shows a bar that fills, with the time left counted down inside it (it ticks
  between redraws). The estimate comes from the steps done so far once one is done; before that from this computer's
  measured reading speed (`summary.ask.seconds`), else from what a call took for the last answer of the session; with
  none of these the bar says "working…".
- Fixed: the progress of an answer was not shown while the chat bar kept the focus (the screen's refresh pauses while
  a text box is in use; the chat bar is now excepted).
- References are folded when an answer arrives. The line under the chat bar is gone. How an answer was made ("<model>
  answer with existing reference only on <date>", or after searching / reading) is behind an (i) button.
- The status line no longer says "Nothing to review on this page · none in the document".

### Selected-pages menu, Ctrl+scroll zoom (0.39.2)

The menu for selected pages (under the page list) no longer clips its buttons: in a narrow list the expected times
leave the buttons and are given in their tooltips. *Accept suggestions* (there is one at the top of the list) and
*Locate lines again* are gone from it. *Find fold* is gone from the bar over the scan; it remains in the transcription
settings. Ctrl (or Cmd) with the scroll wheel, or a trackpad pinch, zooms the scan in steps of 10%, keeping the place
under the pointer where it is; the wheel alone scrolls as before.

### Bookmarks on several pages, with suggested names (0.39.1)

When more than one page is selected in the page list, the bookmark control (and the B key) acts on all of them: the
button reads *Bookmark N pages*, the name typed goes on every selected page, × takes the bookmark off them all, and
*→ N pages* copies the shown bookmark to the selection. The route `POST …/pages/<n>/bookmark` takes `pages: [...]` for
this; with no name each page gets its own "Page N". While a name is typed, the bookmarks the document already has are
suggested (all of them when the box opens on a new bookmark): Tab completes the highlighted one, ↑ ↓ choose, a click
picks. Names that are still the automatic "Page N" are not suggested.

### Ask the model as a conversation; the entity editors (0.39.0)

**Ask the model** is a conversation: a chat bar at the bottom (Ctrl+Enter or the *Ask* button sends), the question
and the answer as chat bubbles, and follow-up questions. The old header and the label over the box are gone.

- A turn is one entry of `doc["searches"]`; turns of one conversation share `chat` (the id of its first turn).
  `direct` marks a follow-up answered without reading the text again, `asked` holds the question the model wrote for
  a new search. Forgetting a conversation (`DELETE …/searches/<id>`) removes all its turns.
- A follow-up (`chat` in the job) first gives the model the conversation so far with every page cited in it
  (`tags.follow_step`): it either answers from those (references are checked as for any answer, with one correction)
  or writes one self-contained question. That question is then searched for page by page as usual, and the answer is
  forced from the new pages, the earlier ones and the conversation (`summary_step(..., turns=…)`).
- A conversation ends where the model's context does (`tags.chat_fits`): the follow-up is refused with a message to
  start a new conversation.
- A `p. N` chip shows the page's summary when the page is cited (also when one of its quotes is cited with it), or the
  quote alone when only quotes are cited. Clicking a summary opens the page's quotes, the cited ones accented. Opening a
  quote no longer moves the conversation's scroll position.
- The page list of an answer is titled **References · n**, centred, in its own tinted border, and folds away.
  An answer has a collapse button that shows when the pointer is over it.

**Entities panel.** The chart has a y axis (*Pages tagged*, or *Pages found on* before tagging) and no header line.
An entity's card shows its definition with *Show tagged pages* on the same row; categories are named in their colour,
not with dots. In *Edit list*, rows are dragged by the tab on their left (arrow keys on the tab move a row too), the
category drop-down is in the category's colour, removal is a red *Delete*, and focus outlines stay inside their box.
Categories are a vertical list; typing in the slot between two rows (it opens when pointed at) or in the last row adds
a category at that place.

Not tested with a real model: whether it chooses well between answering and searching, and the questions it writes.

### Notes to AI that were not followed (0.38.7)

In the prompt that finds the entities, the notes stood as one short paragraph ("What the editor wants on the
list") above the categories, the instructions and then several pages of text, and a model had let go of them by
the time it answered. They are now introduced as binding ("they decide what goes on the list and what stays off
it"), and said once more after the text, just before the answer. The list of categories still follows the notes
in the prompt: notes that rule a category out are best paired with removing that category.

The hint under the question box of *Ask the model* is gone.

### The categories' bars and their counts (0.38.6)

The counts stood on a white patch laid over the right end of the bars, which cut into the longest bar. They now
have a column of their own beside the bars, so the longest bar ends cleanly before them.

### The page list's controls, and a slow library (0.38.5)

- **Above the page list.** Two rows that wrap whole: "Pages" with the status-colours toggle and Search, then the two
  suggestion buttons. Nothing in them shrinks, so nothing is cut off. Status colours is a small toggle button
  (three coloured squares) in place of a checkbox, whose label was cut off or hidden at most widths. In a list
  under 250 pixels wide the toggle and Search are icons only; under 330 the buttons read "Accept all" and
  "Reject all" ("Accept on selected", "Reject on selected").
- **Entities, with nothing made yet.** Two buttons, *Manually create list* and *AI assisted create*, in place of
  the Entities bar and its hint. In the AI routines, where nothing has been made (no entities, the categories
  still the ones every document starts with) each row has one blue *Create* button; *Add* and the rust-coloured
  *Rewrite* appear once there is something to add to or replace. "Tag the pages" shows once there are entities.
- **Words inside a figure.** The names on a map or the labels of a diagram are not lines of writing, and the
  boxes found for them were a clutter of dashed bands across the picture. Lines are now placed with the figures
  hidden from the line finder, and a line that then has no box of its own at the height of a page-wide figure, or
  whose box lies inside a figure, is marked as the figure's text: it keeps its words (tinted in the page text) and
  nothing is drawn for it on the scan. On a page that is one whole picture no line is placed at all.
- **The library took seconds to open now and then.** Its request also worked out whether the model in use fits
  this computer, which asks llama.cpp for the graphics cards and looks through the model folders, and did so
  again whenever the answer was a minute old. That is now done in the background (every ten minutes, or when the
  model changes) and the library is given the last answer at once.

### A console window flashing up on Windows (0.38.4)

Each time the app started its model, one call to `llama-server --help` (to see whether it has MTP drafts) was made
without Windows' "no window" flag, so a black console window opened and closed. It now goes through the same
hidden, once-only call the other checks use. A check in the suite reads every place the app starts a program and
fails if one could open a console window.

### Export preview that would not open (0.38.3)

A page with a picture standing above its first line, where that line continues a paragraph from the page before,
stopped the export and its preview ("a missing 'parts' while answering preview"): the line was joined to the
block before it, which was the picture. A line that continues a paragraph now joins one only when a paragraph is
what stands before it; after a picture it begins a new one.

**Where the log is.** `traslado.log`: on a Mac in `~/Library/Logs/Traslado/`; on Windows in
`%LOCALAPPDATA%\Traslado\logs\` (or `%USERPROFILE%\.local\share\Traslado\logs\` where an earlier version made
that folder); on Linux in `~/.local/share/Traslado/logs/`. The model's own log, `llama-server.log`, is beside it.

### Small changes (0.38.2)

- In the bars of the categories, the number of pages is the bold figure; the number of entities stands before it,
  small ("8 entities **38**").
- The line to a panel's Close button no longer drops from the top of the panel. The piece that runs down the
  panel's right side carries on to the height of the button, turns in to it from its right, and runs round it.

### Entities panel: wording and the chart (0.38.1)

- "Types of entry" are called **Categories** everywhere in the app, and the entries **Entities** (the stored
  names, `types` and `items`, are unchanged, so documents and shared files are as they were).
- The chart of all entities is on the app's light ground. Its labels stand above the bars as a staircase, the
  tallest bar's label at the top left and each next one a row lower and further right, each joined to its bar by
  a thin line that goes straight up and turns to the label; they cannot cover a bar or each other.
- The two AI routines have no text under their names. The blue line from *Notes to AI* ends where it bends into
  the second routine.

### Ask the model: quotes, an answer, one widget (0.38.0)

**What the model does.** For each part of the text it gives the pages that match, and for each page a note on what
it says (up to 180 characters, twice what it was) and one to three **quotes**. A quote is not copied out: the
model gives its first few words and its last few words ("start", "end") and the passage between is taken from the
page, which costs few tokens and cannot be misquoted. Every quote is looked up in the page (`tags.find_quote`:
letters must agree; spaces, line breaks, punctuation, capitals and accents need not; a word split over two lines
is one word). A page none of whose quotes is there is asked about again on its own, with the quotes that failed,
up to twice; if the model still gives none, the page is kept and marked as having no quote.

When every page has been read, **one more call** gets the request, each matching page's note and its numbered
quotes (as many pages as fit the context), and writes what the person sees first: `kind` ("answer" for a
question; "find" for a request to find or list pages, where no summary is wanted), a direct `answer`, and up to
eight `points`, each with references `{page, quote}` (quote 0: the page's note as a whole). References to a page
or quote that does not exist are sent back to be corrected, once; what is still wrong after that is left out.
For a "find" request the answer is a short sentence or empty and points lift out only what matters, often nothing.

**The panel.** One answer is shown at a time: the request, the answer, its points with small reference chips
("p. 12 “2"); a chip opens the quote or the page's note under the point, and a quote opens its page with the line
it begins on selected. Under it, *Pages · n*: one row a page (its note, how many quotes), each opening its quotes.
The heading of that list stays at the top of the panel while it is scrolled, and collapses the list from
anywhere in it. *Earlier questions* is a short list; choosing one shows its answer.

### Keywords and entities, reorganised (0.38.0)

From top to bottom, by what the person is doing:

1. **See.** (Only when there are entries.) A bar for each type of entry with its name inside it (entries · pages);
   clicking one filters the chart below. Then every entry as a bar, tallest first, in the colour of its type, on a
   dark ground; the top entry of each type, and the chosen entry, are labelled by a white line from the bar's top
   to a label placed where it covers no bar and no other label.
2. **Browse.** The entities: sorted by entry order, most pages or A–Z; all together or grouped by type. A row shows
   the entry, its definition, its type and its pages; clicking it marks and labels its bar, and opens its
   definition and "Show only its pages".
3. **Change, by hand** (*Edit list*). The types of entry stand above the entities, since the entities fall under
   them: rename, reorder, remove, add. Each entity: move up or down, name, type, definition, remove; add at the end.
4. **Change, with the model** (*AI assisted*). *Notes to AI* is joined by a blue line to the two routines it
   steers: **1 · Types of entry** (the model reads the beginning, middle and end of the text and proposes the
   categories) and **2 · Entities** (it reads everything and lists the entries, each under a type and with a
   one-sentence definition). Each has a quiet blue-outlined **Add** (keeps what there is) and a solid
   rust-coloured **Rewrite** (replaces it), which must be clicked twice. Entries of a type a rewrite drops wait
   under "other".
5. **Tag** the pages, as before.

**Definitions and the index.** Every entry the model finds has a definition (`about`, 160 characters); it can be
written or changed by hand. Word, Markdown and text exports end with an **Index** when the document has entries
(a checkbox, on): under each type, the entries in alphabetical order with their pages (the pages tagged with the
entry; for one tagged nowhere, the pages where it stands in the text) and their definitions. In Word the pages
stand at the right margin after a row of dots, the definition beneath in small italics.

**The line from a settings button to its panel.** It now runs along the middle of the button's own border, with the
button's own corner radius and thickness (it sat a pixel outside, with a fixed radius, so the corners did not
match). It is thin round the button, becomes the thick line where it leaves it, runs across the top of the panel,
then comes down to the panel's Close button and runs round that, thin again, where it stays.

**A page that failed with "Something went wrong here (TypeError)".** Joining page numbers to their entries (0.37.2)
compared the places of lines that had none, on pages read as two columns when the model gave a number as a line
of its own. Whether it happened depended on what the model wrote, which is why a note to the model got round it.
Fixed; lines without a place are left as they are.

**Smaller changes.** "Delete this document" is gone from the document's settings (a document is deleted from
the library). The "Never guess" choice is gone: an unreadable word is always marked [unclear].

### Figures in the export, captions on the scan (0.37.3)

- The export screen has one **Figures** format in place of two: *One file each* (the usual) or *On one sheet* is
  chosen under it.
- On the scan, a figure's caption (on hover) is anchored inside the figure at its bottom left. It was drawn above
  or below it, and for a figure at the top of the page it fell outside the page and could not be read. The
  caption's editor (on click) hangs under the figure, stands over a figure low on the page, and sits inside one
  that fills the page.

### Contents pages, lists, folds and faults (0.37.2)

- **A table of contents or index.** The model is told to give each entry with its page number as one line. Where it
  still gives the numbers as lines of their own, or calls them notes in the margin, they are joined to the entry
  they are level with (`table_rows`); a page's own number, standing alone, stays a line. A number alone is never
  made a marginal note from its place on the page, and when more than a third of a page's lines (and more than
  three) would be marginal notes, none are: that is a table or a list in columns.
- **Lists in the page text.** Enter inside a list entry breaks it into a new entry (a new bullet), at the end of an
  entry it makes a new, empty one to type in ("…", selected, so typing replaces it), and at the start of a
  continuing line it makes that line a new entry. Outside a list the same gives paragraphs. A cursor standing
  just before a line's first letter (between two lines) now counts as the start of that line: Enter did nothing
  there before.
- **No "facing page" on a spread or over a picture.** When the picture is two pages photographed together (it
  divides into columns) no fold mask is made: both pages are wanted. A mask that would lie over a picture is not
  made either (a title spread had its illustration masked). "Find fold" for the whole document uses the same
  look, and leaves pages that have not been turned upright yet for when they are transcribed.
- **Masks from before a turn.** Every automatic mask now notes which picture of the page it was found on. One
  found on another picture is taken off before the page is transcribed, and the fold looked for again. Documents
  from earlier versions: automatic masks on pages that were turned are taken off when the document is loaded
  (they were the bands lying across turned pages).
- **"That document no longer exists."** Any missing value inside the program was reported with this message,
  whatever had gone wrong. It is now only said when the document is really gone; another fault says what was
  missing and where, and is written to the log with its trace.

### Screenshots (0.37.1)

`python tools/screenshots.py F11909.pdf Comedia.pdf` makes the four pictures in `docs/images` again from the
running app, for when a screen has changed. The two documents are not in the repository (`*.pdf` is ignored) and
are given as paths. No model runs: the stand-in server of the checks answers with transcriptions written out in
the script, prepared by hand for the pictures, with one wrong first reading on page 5 so the review screen has a
suggestion to show. Blank pages are added to the second document so the library shows a long one not yet started.

### Figures (0.37.0)

**Finding them.** After a page is transcribed, the pictures on it (engravings, woodcuts, maps, drawings,
photographs) are found on its picture without a model (`app/figures.py`), so it is the same every time and free:
the paper is found, and around it what is not the page (the table, a dark gutter); what is not paper is ink; the
lines of writing the text detector finds are taken out (a detector box that is mostly ink, laid over hatching, is
kept); the ink left is gathered on a coarse grid and closed up so the strokes of an engraving join; an area is a
picture when it is big enough, filled, and not a thin rule or a frame round a title. An area that is mostly the
colour of skin (a finger holding the book) is not a picture. On two pages photographed together the search never
crosses the gap between the columns, so a picture on one page is not joined to the other across the dark fold.
A page that is mostly not paper (a cover, a coloured plate) is one picture.

Tried on photographs of a printed paperback (24 pictures): its cover, a fold-out map, and on one spread a map on
the left page and a chapter-head drawing on the right, as two figures. No fingers, and nothing on the pages of
plain text. Not found: a framed title (a thin frame round lettering, taken as a frame). On a manuscript
photographed on a black backdrop, the backdrop showing at the corners was first taken for pictures: a nearly
black area at the picture's edge is now left out.

**Captions.** A caption printed with the picture is used as it is: the lines just under it when they are a short
block (at most three lines, then a gap or the end of the page), or a line just under or over it that begins
with a word such as Fig., Figura, Lám., Lámina, Estampa, Grabado, Mapa, Plate, Retrato. Those lines are marked as
the caption (in italics in the page text). Otherwise the model writes a caption from the picture, cut out, and
the text of its page and the pages before it, as much as fits in the context (newest first). Captions the person
writes stand; the model's are kept when the page is transcribed again.

**On the scan** each figure has a light blue frame, with its caption on hover. Click it to edit the caption, ask
the model for another, or say it is not a picture (then it is not found again on that page). A box dragged on the
scan can be marked as a figure ("It is a figure"). **In the page text** a figure is a small "Figure n" reference
where it stands (after the last line above it); click it to go to the frame.

**Pages transcribed before 0.37** have no figures yet: Whole document › Figures › "Find the figures" looks for
them on every transcribed page and writes the missing captions (a job in the queue).

**Export.** Word, Markdown and plain text have a *Pictures* choice: *In place* (Word: the picture with
"Figure n." and its caption; Markdown and text, which cannot hold pictures: a reference with the caption),
*In an appendix* (a reference where each stood, the pictures with their captions at the end), or *Leave out*
(the printed captions then stay in the text). Two more formats export the pictures themselves:

- *Pictures, one file each*: a zip of JPEGs, `figure-003-p12-caption.jpg`, with `figures.json` and
  `figures.csv` listing them all.
- *Pictures on one sheet*: one JPEG with every picture, its number, page and caption.

Each file carries its caption and source in its metadata: XMP (dc:title "Figure n", dc:description the
caption, dc:source "document, page n", xmp:CreatorTool, and in Traslado's namespace the page, the area on the
page in per mille, where the caption came from and who found the picture) and EXIF (ImageDescription and
DocumentName in UTF-8, Software, a UserComment with the same provenance, and the Windows title and comment
fields). The sheet's metadata lists every picture on it.

### Transcribing all text (0.37.0)

The instructions no longer say the page is handwriting. They ask for all the text on the page, handwritten or
printed: title pages, headings, printed text, indexes and tables of contents, page numbers and running heads,
captions, stamps and notes ("a printed page is transcribed just like a handwritten one"). Before, the model was
told to leave out printed matter and to give nothing when there was no handwriting, so it refused title pages
and indexes. The check, the structure pass and the period rules say "document, manuscript or printed" too.

### A turned page and its masks (0.37.0)

Turning a page (by hand, before it is first transcribed, or after the model's look over the document) now drops
the masks found automatically, such as a book's fold: they were found on the picture the wrong way round, and
turned with it they cover the wrong part (a fold mask turned a quarter becomes a band across the page). The fold
is looked for again before the page is next transcribed. Masks the person drew are turned with the page.
A page already transcribed is transcribed again after a turn, since its text came from the picture the wrong
way up, unless the person has already accepted, kept or edited lines on it (then the text stays, and the toast
offers to transcribe again).

### Marginal notes (0.37.0)

- **Their numbers can be moved.** In the page text, drag a note's number to where the note belongs, anywhere in
  a line. Exports put the number there. Undo puts it back.
- **Part of a line can be a note.** Select words inside one line and choose "Make the selected words a note":
  they become a note of their own, its number standing where they were; the words before and after stay in the
  line (one line, or two). Punctuation left over stays with its line.
- **Several notes back into the text at once.** Select across note lines (in the notes under the text): the
  button is "Move these n lines into the text".

### Asking for a page again on a slow computer (0.36.1)

A page's fold and columns are found once for each picture of it and kept (until the page is turned or its masks
change), so a page asked for again, or whose note changed, goes back to the model at once instead of being looked
over again. Its columns are now found before it is marked as being read, and asking for it (or another page)
during that step stops it before the model is called. On GitHub's Intel Mac the column split took long enough that
a restart took 3.7 s and failed its check; with the split slowed to 2.5 s on purpose the check now passes.

### The model test, and what a model is used for (0.36.0)

**Test** in the model card gives the model in use a few small tasks and shows each one: what was sent (the
sample picture, the draft or the text) beside what came back, what was expected, the time and tokens, and the
model's JSON. Transcribe and Revise always run; tick *Also test asking and keywords* for Ask and Keywords, which
are text-only.

| Task | Sent | Good | Fair | Poor |
|---|---|---|---|---|
| Transcribe | a printed sample line | reads it (≥ 90% the same) | ≥ 60% | less: the model cannot be used |
| Revise | the sample and a draft with one word wrong | gives the line right | sees it is wrong, gives it otherwise | misses it |
| Ask | two short pages and a question only page 2 answers | page 2 only | page 2 first, and another | not page 2 first |
| Keywords | a sentence with two people and two places | all four | at least two | fewer |

*What this model is used for* lists the tasks with a tick, an orange ! or a red ✗. A task graded poor is
turned **off for that model**: no automatic check after transcribing, and Ask or Keywords are refused with a
message saying where to turn them on. Each has a switch; a choice made there is kept for that model (a file, or a
server address and model name) and a later test does not undo it. The choices are in settings.json under
`model_tasks`.

Only the model card changes when a test ends: the rest of the Settings page stays as it was.

#### A server that checks the JSON itself

Some OpenAI-compatible proxies (LiteLLM, some hosted servers) check the model's answer against the schema and,
when it does not follow it, answer with an error (HTTP 400 "Model did not output valid JSON") instead of the
text. Traslado then asks once more without the server's response format, and checks the answer itself with the
same repairs as for a server with no structured output. Another error is still reported at once.

#### Which way up: more of each line (0.36.0)

The vote now uses up to three pieces of each of 40 lines, and is taken when it is strong (0.25) **or** when the
pieces agree well (a t value of 2.5 over at least 12 pieces). Handwriting gives weak votes that still point the
right way: on photographed handwritten pages the vote was 0.07 but the pieces agreed with t 2.6 to 7.8. Only a
page whose pieces barely agree (t under 1.5) is settled by the pages around it, or by the model's look over the
document. Before, a weak vote was always settled by the pages around, so one page upside down among upright ones
was turned back the wrong way. Tested: every page of a photographed paperback and two handwritten photographs, in all four turns (104
cases): all right but a cover photograph turned a quarter, which has no writing to go by.

A turned page's picture is fetched again on every screen (a counter on the page goes up with every turn, and
page pictures are always revalidated), so the scan shows the page as it now is.

#### Smaller changes

- The library has no Settings button: the model's button in the toolbar opens Settings.
- Settings has one way back (the toolbar's back link), no second "Close settings".
- The embedding server setting is gone; search by meaning uses the model server or Traslado's own small model.
- The *Model servers* tab is now *Remote hosts*.
- The drop area has no subtitle.

### Before a page is transcribed: the right way up, and pictures (0.35.0)

Just before a page is first transcribed, Traslado looks at it on this computer, without the language model
(`app/regularise.py`):

- **Which way the writing runs.** The text detector already used for line positions finds text whichever way it
  lies; its boxes are wide for writing across the picture and tall for writing turned a quarter. That is reliable.
- **Which way up.** PaddleOCR's text direction classifier (`app/models/text_cls.onnx`, 0.6 MB, Apache-2.0, from
  the same project as the detector) says whether a line is upright or upside down. Up to 24 lines are cut out
  (boxes holding two or three lines of small print are split at the light rows between them), the middle of each
  is classified as it is and turned round, and the difference is averaged. A weak vote is settled by the pages
  around it (pages photographed one after another are nearly always the same way round), or by the model's
  look over the document when it has seen that page.
- **Pictures.** When less than a third of the picture is paper (light, of little colour), the page is taken as a
  picture: a cover, a photograph, a coloured map. It is still transcribed, but no fold is looked for and it is not
  divided into columns.
- The page's picture is turned in place, its masks with it. The scan says so ("Turned upright before
  transcribing…"), and two buttons beside "Find fold" turn a page by hand.

Tried on a photographed paperback (24 pictures: the cover, pages 9 to 24 turned a quarter, 13 to 24 two pages a
picture, at about 1,350 pixels): every page comes out the right way up, and the cover is no longer masked.

#### Folds and two pages in one picture

- A **fold** is now refused when lines of writing cross it: on a book photographed open at both pages, the left
  edge of a block of text had been taken for a fold, and a mask there would have cut off the starts of real lines.
- **Two pages in one picture** are found more often: a gap at the middle of the picture may be narrower (the
  gutter of a book photographed open is often about 1% of the picture), one of the two pages may hold only a few
  lines, and with no gap at all the picture is still divided where no line of writing crosses its middle and
  there is writing on both sides. On the paperback, all 12 pictures with writing on both pages are divided.

#### The model's look over the document

Transcription settings > Whole document > The pictures > "Have the model look over the document". The model is
shown up to six pages spread over the document, one small picture (1,024 pixels) per call, so that it works with
any vision model and any context size, and answers in fixed fields: handwritten or printed, which way up, how many
pages in the picture, a strip of a facing page, columns, notes in the margins, footnotes, a picture rather than
text. What it says is used where Traslado's own check was unsure of the way up (a page already turned is turned
round), and summed up for you. It does not override what the detector was sure of: on small models the answers
are less dependable than the measurements.

#### How layout is found, and the layout models

Traslado finds where the lines are with a text detector (PP-OCRv4's DBNet) and matches the model's lines to its
boxes; columns, the fold and marginal notes are worked out from those boxes. The libraries from the first weeks
(Docling, Marker/Surya, MinerU, dots.ocr) include layout models that label regions of a page (text, title,
picture, table, footnote, page header). They are trained mostly on modern printed documents, need PyTorch or
large ONNX files (hundreds of MB), and do not detect a book's fold, a turned page or the gutter of a spread. The
measured approach here is cheaper and does what Traslado needs; a layout model would help most with footnotes and
running headers in printed books, which the vision model is already asked to mark. Worth revisiting if printed
books become the main use.

### Settings: the model (0.35.0)

One card at the top: the model in use, where it runs, how it fits this computer, the context size and the
graphics card. "Change model" opens the list under it, in four tabs: models on this computer (with "Use", and
"Delete" for models Traslado downloaded), models to download (marked when one is already on the computer from LM
Studio, say), model servers (Ollama or LM Studio here, or another computer) and the comparison on your checked
pages. "Use" sends one sample image and switches only if the model reads it: there is no separate test step.
The context slider's ticks no longer overlap: a general style for boxed notes was being applied to its
"suggested" mark.

### Uninstalling (0.35.0)

Settings > Uninstall Traslado deletes what you choose of what Traslado keeps outside its program: the models it
downloaded (ticked), settings, logs and working files with the saved access key (ticked), and your documents (not
ticked; deleted for good when ticked). Models from LM Studio, Ollama or a file you chose are never touched. Then
Traslado quits; on a Mac the app goes to the Trash, on Windows its uninstaller runs. Uninstalling from Windows'
own list asks the same three questions (models: yes, settings and logs: yes, documents: no).
Not tried on a real Mac or Windows machine; the Windows uninstaller's questions are written for Inno Setup and
have not been run.

### Toolbar and export (0.35.0)

- The model's button in the toolbar reads "Model" with its state (Off, Ready, Starting, Working, Cooling, or in
  amber "No model yet" or "Not reachable"), an animated mark for it, and a gear that turns on hover: it opens the
  model settings.
- The progress block carries a "Queue" label: a click opens the queue. While it shows, the three settings buttons
  show only their icons, so everything fits.
- How many lines are left to review is in the bottom bar, for the page and the document, not the top bar.
- The searchable PDF's preview has "Show the text layer": the hidden text drawn where the PDF puts it (the same
  placement code as the export), over a tint of each line's box, to check that it sits on the written lines.

### A model left running after a crash (0.34.2)

The app writes the process number of the llama-server it starts to `llama-server.pid` in its data folder. If the
app crashes, that server can keep running and hold the graphics card's memory; the next start is meant to read
the record and stop it. Until 0.34.2 the record was deleted just before it was read, so the leftover server was
never stopped. Now the record is deleted only when it names a server the app has just stopped itself, and on
Windows the check that the process really is a llama-server uses `tasklist` (it used `ps`, which Windows lacks).
`test_managed_server` starts a pretend leftover server and checks it is stopped. The Windows path is checked
only by the Windows build skipping that test, so it has not run.

### The colour of a line to review (0.34.0)

Orange means "to review" everywhere: the buttons, the suggested text, and the line itself.

- In Page text: a line to review that is not selected has an orange underline and no shading. The selected line
  is blue (underline and shading) when there is nothing to review on it, and orange (underline and shading) when
  there is. So a selected line that still needs a decision looks like nothing else.
- On the scan: the selected line's box is orange when the line is one to review, and blue otherwise.
- "To review" covers every flagged line: one with a suggestion, and one flagged with nothing suggested (a word
  that could not be made out).
- The Line by line list follows the same rule: its selected row is orange when the line is one to review (0.34.1).
- With the status colours switched off, a selected line is blue whatever it is.

### When the checking pass goes wrong (0.33.0)

After a page is transcribed, the model reads it again against the scan and suggests corrections. A small model
can do this badly: the Qwen3.5 4B has been seen to suggest deleting most of the words on most lines. Two things
for that:

- **Reject all suggestions.** Beside "Accept all suggestions" above the page list: on the selected pages, or with
  none selected on the whole document (it asks first). Under a page, in Page text: "Reject all N". Rejecting keeps
  what was first transcribed. Both are one step for Ctrl+Z.
- **The checking pass can be turned off** for a document: Transcription settings > Whole document > Checking pass
  > "Transcribe only: no automatic check". Pages are then done as transcribed, in about half the time. Turning it
  off also drops the checks still waiting, without transcribing anything again. The choice is the starting point
  for the next document, like the other document settings. A page can still be checked on request (Check again).

Nothing yet stops a bad check by itself: a check that disagrees with most of a page is shown like any other.

### Fitting a model to the computer (0.32.0)

Until 0.32.0 the app always told llama.cpp to put the whole model on the graphics card, and it used the largest
vision model it found on the disk. On a computer with an 8 GB card that meant a model that failed to start.

**How a model is started now** (`app/hardware.py`, `ManagedServer._placement`):

- *All on the graphics card* when the weights, the image projector and the context memory fit in the card's free
  memory with a margin. Fastest.
- *Shared*: as many layers as fit go on the card and the rest stays in ordinary memory. Slower, but it runs.
- *Processor only* when there is no card llama.cpp can use, or Settings says not to use it. Slow.
- On a Mac the graphics memory is the ordinary memory, so there is only "fits" or "does not".
- The split itself is left to llama.cpp where it can do it (`--fit`, 2026 builds): it measures the real free
  memory as it starts. The app no longer passes a layer count; it passes a margin to leave free on the card
  (1 GB, plus room for the image projector). With an older llama-server the app works the share out itself.
- Starting is refused only when the model's files alone are more than all the memory the computer has. Anything
  short of that is the app's estimate, so it is said as a warning ("probably too big") and the model is tried.
- The app reads the card's memory from `llama-server --list-devices`, and ordinary memory from the system.

**The numbers are estimates.** The memory a context takes is worked out from the model file's header for a plain
model and capped in proportion to the file's size, because the Qwen3.5 family (and Qwen3.8, built on it) keeps
less than the header suggests and the header does not say how much less. Nothing here has run on a real graphics
card: the device list's format, the margins and the estimates are all untested outside the checks.

**Context size.** One page call holds the page image (about 2,300 tokens at 1600 pixels, up to about 3,300),
the instructions (about 1,500; up to 2,800 on the checking pass, which carries the first transcription), and the
answer (about 2,000; capped at 4,096). That is about 5,800 tokens for an ordinary page and about 10,200 for the
worst case. So the least the app allows is 8,192, and 16,384 is the default. The image figures assume Qwen's
way of counting image tokens and have not been measured. The text passes (structure, keywords, search) divide
their text to fit any context. Settings shows the context as a slider: its left end is the minimum, the
suggested size is marked, and it stops at the most this computer has room for with the model in use.

**The models on offer** (`app/download.py`, `CATALOG`): Qwen3.8 27B, Qwen3.5 9B and Qwen3.5 4B, all 4-bit, all
Apache 2.0. The one offered on first run, and marked "Suits this computer" in Settings, is the largest that
runs entirely on the card (or within a Mac's memory); failing that the largest that runs mostly on the card;
on a computer without a card, the smallest. Settings lists all three with how each would run here, and
downloads any of them. The projector's file name differs between uploaders, so if a file is not under the name
in the list the app looks it up in the repository's own listing. **None of the three downloads has been run
against Hugging Face, and the 9B and 4B have never been run with Traslado: their transcription quality, and
whether they keep to the structured output, is unknown.**

When the model in use probably does not fit (one found on the disk and taken because it was the largest, say),
the library says so and names the model that would.

### Starting by hand, and the queue (0.32.0)

- **An imported document is not transcribed until it is asked for.** Its pages show as "Not started". The
  Transcribe button offers all of them ("Transcribe all 60 pages"), with "Only page N" beside it for a trial.
  Settings > Advanced > "Start transcribing a document as soon as it is imported" brings the old behaviour back.
- **The queue.** Every request (transcribe these pages, check them again, a keyword list, tagging, a search, the
  structure, a comparison) is one entry, however many pages it covers. The progress bar of a document opens
  the queue; when the work is in other documents, a "Queue" button does. Each entry can be done first, done last,
  or cancelled. Cancelling a transcription leaves its untouched pages as "Not started"; a page that was only
  waiting for its check keeps its transcription.
- **The newest request is worked on first.** Asking for something puts it ahead of what was asked before. The
  page the model is on is finished first, except when a page is asked for again, which gives up the call in
  progress as before.

### Comparing models on your checked pages (0.32.0)

Settings > "Compare models on your checked pages". Choose a document with checked pages, the models on this
computer to compare, and how many pages (1 to 10, spread over the document). Each model is loaded in turn and
transcribes those pages from the scan alone (the first pass only; nothing is saved to the pages). The result is
a table: characters right (100 minus the character error rate against your checked text), seconds a page, and
how the model ran (on the card, shared, processor only).

- It needs Traslado to run the model itself, and models that are on this computer.
- The checked text came from correcting one model's transcription, so that model has an advantage: its mistakes
  that nobody noticed count as right. A few pages are a rough measure.
- When the comparison ends (or is cancelled from the queue), the chosen model is loaded again before any other
  work.
- Checked with a stand-in for llama-server only: loading real models in turn has not been tried.

### Small things (0.30.0)

- The box dragged on the scan has a small × and goes away with Esc. A chosen mask is removed with Delete (its ×
  was already there).
- On the Export screen the Traslado file is a format of its own, beside Word, PDF, Markdown and plain text. The
  "Include the source data" tick is gone: a Traslado file no longer carries a second export inside it.
- Settings opened from inside a document (the model's dot in the toolbar) has "Back to the document" and
  "Close settings", which return to the page you were on.

### Following the model (as it was up to 0.42)

While pages are being transcribed, the progress bar in the toolbar carries a small **Following** control. It is
only there during a run, so it takes no room otherwise.

- Following: each page opens as the model starts on it, and its text is shown as it is written.
- Opening another page by hand stops the following without changing the setting, the way a chat stops scrolling
  along when you scroll up. The control then reads **Follow**; clicking it (or F) goes to the page the model is
  on and keeps up from there.
- Clicking the control or pressing F is remembered for the document, like the "Follow the model" tick under
  Transcription settings > Whole document (they are the same setting). A pause caused by opening a page is not
  remembered: the next run follows again if the setting is on.

### Reviewing, as it was up to 0.35

- **Finding your place.** The left edge has two columns. The narrow one divides the document into parts: its
  main sections once the structure is known, fifths of the page count before that. Clicking a part scrolls the
  page list to it. The page list has one row per page (52 px tall), grouped under section titles. Resting the
  pointer on a row shows a preview of the page with the first words of its first lines beside it.
- **Line boxes come from a text detector, not from the model.** A small network (the PP-OCRv4 detector, 4.7 MB,
  run on the CPU with onnxruntime, about half a second a page; `app/detect.py`) finds where writing is, with
  real left and right edges. It finds positions only; it reads nothing. What it finds is then cleaned up:
  writing showing through from the other side is dropped by its ink strength, pieces of the facing page at the
  edge of the picture are dropped, and fragments are chained into lines along their slope.
- **Boxes are matched to the text and verified.** The model's lines are aligned to the boxes in reading order,
  and each pairing is checked by length: a forty-character line cannot be a three-word box. That is how a stray
  box (a page edge, a folio number the model skipped) is left out instead of shifting everything below it.
  When the match is still in doubt, the model is shown the page with the boxes numbered and asked which box
  holds each line (one short extra call; Settings, Advanced). A line whose position is still not confirmed is
  drawn with a dashed edge. Pages read by an earlier version are located again at the next start. If the
  detector cannot load, the older ink measurement (`app/layout.py`) is used.
- **Transcribe a part again.** Drag on the scan to draw a box. "Transcribe this area" sends the model only that part,
  enlarged, and shows what it wrote next to the lines it would replace; you choose to replace them, add the
  new lines, or discard. The change is in the history and travels in shared files.
- **Notes for the model.** The "Transcribe again" options have a note for the page, added to the instructions
  whenever the page or a part of it is transcribed again. Notes can be saved to a list and added to other pages with a click.
- **Which page is being read.** A short arc travels round the border of the page the model is working on: on
  its card in the progress screen, on its row in the review page list, and round the whole scan when it is the
  page you are looking at.
- **Transcribe page** (the large button in the control row under the title) starts at once: the page goes
  ahead of the ones waiting, and the call in progress is given up (if it was for another page, that page goes
  back in line). The small button beside it opens the "Transcribe again" options without starting anything.
  Changing the page's note, or the document's transcription settings, while a page is being transcribed
  starts it over. A paused document stays paused.
- **Watching a page being read.** While a document is in progress, the top of its progress screen shows the
  page the model is on and, beside it, the transcription appearing as the model writes it (taken from the
  answer while it streams; the finished answer replaces it). During the check pass the lines pulse, and
  flagged lines are underlined when it ends.
- **Timed progress bars.** The page's bar and the document's bar move continuously, by how long pages have
  taken on this machine with this model (the running average kept in the settings file). Before the first
  page has finished there is nothing to go by, so the page's bar shows a moving band instead.
- **Cover.** Each document has a cover picture, shown in the library and on its progress screen: the first
  page unless you pick another page or upload a picture. A chosen page travels in shared files; an uploaded
  picture stays on this computer.
- **Document analysis configuration** (kind of document, early modern Spanish rules, abbreviations, language,
  names to expect, never guess) is a folded row in the progress screen's main column; its closed line
  summarises the current settings.
- **Reading several pages again.** On the progress screen, drag across the page cards to select a run of
  pages (Ctrl/Cmd-click adds or removes one, Shift-click extends), then "Read these pages again". They go
  ahead of the pages still waiting. A plain click on a card still opens that page in the review.
- **Page text.** The Transcription tab can show the page as running text (headings, paragraphs, list entries)
  instead of one row per line. Each written line is still its own piece: click it to see it on the scan and
  decide, edit or look at its history in the tray underneath. The same keys work in both views.
- **Keys in the review.** Left and right arrows (or Page Up and Page Down) go to the previous and next page,
  Home and End to the first and last; up and down move between lines; A accepts, K keeps, E edits, N goes
  to the next flag.
- **Showing some of the pages.** Above the page cards on the progress screen: a chip per page state (click to
  show only those), a box for words in the text (accents and case ignored; every word must be on the page),
  the entries of the keyword list, and a search by meaning. "Select these" turns what is shown into a
  selection, to read again or tag.
- **Search by meaning** has no index behind it: the model reads the transcription for each search, in parts
  when it does not fit in its context, and names the pages that match with a few words on why. It takes as
  long as reading the text takes the model; on a long book that is minutes, not seconds.
- **Keywords and entities** (`app/tags.py`). Say what should be on the list and which types of entry there
  are; the model reads the whole transcription, in parts, and proposes entries (each part is told what is
  already listed). Edit, retype, remove and add entries by hand. Then tag the pages: one structured call per
  page, or several pages per call. How many fit is worked out from the model's context size, the length of
  the list, the length of the pages and the room the answer needs, and is shown before you start. A page the
  model leaves out of a several-page answer is asked for again on its own. Tagging can be limited to the
  selected pages. Tags show on the cards and in the review, and the list and tags travel in shared files.
- **The library** shows documents as compact upright cards with their cover.
- **One screen per document.** A document opens on one screen with three parts: its sections on the left, its
  pages in the middle, and the open page (scan and text) on the right.
  - *Toolbar*: cover, title (Rename, Suggest a title), what the model is doing with a timed progress bar,
    Pause, Export.
  - *Controls* (in the title row, between the title and Export): the Transcribe page button with its options
    (it reads "Transcribe N pages" when pages are selected),
    Transcription settings, and Keyword and entity extraction. The last three open in the right panel and
    close again with a second press or "Close settings".
  - *Pages*: drag the right edge of the page list to make it wider or narrower. Narrow, it is one page per
    row; wider, the pages are cards, as many across as fit, growing with the list. Handles on the borders
    of the scan and of the transcription (seen while the pointer moves) fold either away. With the scan folded
    the pages take its room and the transcription keeps its width; drag the transcription's left edge to make
    it wider or narrower.
    A section's pages run across, and sections share a row when they fit; a section that does not fit the rest
    of a row starts the next one. Only the lowest sections are boxed; the ones above are headings. With no
    sections the pages simply fill the width.
  - *Choosing pages*: drag over the pages to draw a box; every page it touches is chosen (blue). Ctrl or Cmd
    with a click adds or removes single pages, also ones that are not next to each other; Shift-click takes a
    run; Ctrl/Cmd/Shift with a drag adds to what is chosen. The bar under the list then offers Transcribe again, Tag
    them, Locate lines again. While such a group runs, a progress bar takes the place of those buttons and
    each page of the group is marked: dashed and pulsing while it waits, glowing while the model has it, a
    green tick when done.
    Ctrl+A (Cmd+A) chooses every page the list shows, and lets them go when pressed again. Shift- or Ctrl-click
    on a section's box (not on a page) chooses all its pages, or lets them go if all were chosen. The box drawn
    by dragging is anchored to the page it began on: the list can be scrolled during the drag, and scrolls by
    itself near its top and bottom. The open page has a violet ring with a glow.
  - *Filters* (three or more pages across): a chip per page state, words in the text, search by meaning.
  - *Right panel*: the transcription of the open page, or whichever panel the control row has opened.
  - *Bottom bar*: Undo and Redo (Ctrl+Z, Ctrl+Y or Ctrl+Shift+Z; Cmd on a Mac) for decisions on lines, typed
    changes, "accept all" and "checked", going back to the page concerned; Next flag (N), which also brings
    that page into view in the page list and the Index; Accept all suggestions, for the open page (lines
    flagged without a suggestion are left); Mark page checked. Undo is kept for the time the document is open,
    and a step on a page that has since been transcribed again is refused.
  - *Landing*: a document still being read opens about three pages across, following the model, with the page
    being read shown as running text while it is written. A finished document opens where it was left, or on
    its first page with text.
- **Books photographed open: the facing page is masked.** When a picture shows part of the facing page beyond
  the fold, its words used to be picked up too. The read pass now also says whether the picture is an open
  book; if it is, the app looks for the fold (`layout.find_fold`: a narrow dark band running down the picture
  with paper on both sides, found strip by strip so a crooked book works too), paints the smaller side over
  in the colour of the paper, and reads the page once more without it. A true double page (fold near the
  middle) is not masked. Masks are drawn hatched on the scan, each with a × to remove it; a page that has any
  is marked on its card. To add your own, drag a box on the scan and choose "Mask this area" (Transcribe again options,
  which also lists the page's masks). For a whole document, Transcription settings has "Books photographed open":
  when the model sees a book (default), always look for the fold (before the first reading, so nothing is
  read twice), or never; and buttons to look for the fold on every page now, or to take the automatic masks
  off again. Masks travel in shared files.
- **Typing straight into the text.** Page text is the usual view of the transcription; line by line is one
  box with numbered rows. In both, clicking a line selects it (and shows it on the scan) and puts the cursor
  in it: type, and the change is saved when you leave the line or press Enter (which goes to the next line).
  Esc puts the text back. Flagged lines keep their Accept / Keep choices in the tray underneath.
- **Index.** The left column, the Index, lists the sections; double-clicking one, or its Edit button, switches the
  same column to the structure as text (see Structure), with Apply, an optional note for the model and
  "Rewrite with the model"; Done goes back to the list. Pages before the first section belong to it, and the
  model's structure must start at the document's first line, so no pages are left under a placeholder.
- **Suggest a title** (beside Rename) has the model read the transcription, in parts when it is long, each
  part given the title and summary so far, and names the document; Undo is offered.
- **Leaving a screen.** An answer that arrives after a screen was left (the search for model servers in
  Settings could take ten seconds on Windows) no longer draws the old screen over the new one.
- **Nothing jumps.** Screens update in place: only what changed is touched, so scroll positions, focus and
  loaded images stay. The model's state (working, cooling, starting, not reachable) is a small icon in the
  toolbar with the details in its tooltip, instead of a banner that pushes the page down.
- **Overlay transcription** (formerly "Text over scan"; the overlaid lines can be clicked and typed in; the switch beside the zoom buttons, or the T key) draws the transcription on the written lines with no background, only a thin light edge
  around the letters, sized to span each line.
- **Changes are still recorded** (who, what, when), because that is how two people's copies of a document
  are merged, but the review no longer shows a history.

#### Review again, accepting on many pages, one settings panel (0.16)

- **Review again** runs only the check of the text against the scan, not the transcription: for the open
  page (bottom bar) or the selected pages (the bar under the page list). Lines you decided or typed keep
  their text and are shown to the model as they stand; open flags and suggestions are dropped and made again.
- **Accept suggestions on many pages.** "Accept selected" / "Accept all" in the Pages header and "Accept
  suggestions (N)" in the selection bar. With nothing selected it covers the whole document and asks first.
  It is one step for Undo.
- **Expected time** is shown on the Transcribe and Review again buttons before they are pressed, and as time
  left while a group runs. It comes from this computer's own measurements: the average check time of this
  document's pages for a review, the measured time per page for a transcription, times the number of pages.
- **Transcription settings** is one panel: "This page" (note for the model, excluded areas, a part of the
  page, line positions) and "The whole document". The options button beside Transcribe is gone.

#### Columns and two-page pictures (0.25)

- **Detection** (`detect.columns`): from the text detector's pieces, an upright band with no writing in it, at
  least 1.8 % of the picture wide, with a real share of the writing on each side, divides the picture into
  columns. A thin column (speakers' names beside a play's text, notes in a margin) is joined to its nearer
  neighbour and does not split the page.
- **Transcription**: each column is cut out and transcribed on its own, left to right, and its lines are
  placed, indented and checked for marginal notes within that column. The page's lines are the columns one
  after the other. The divisions are drawn on the scan. It can be switched off for a document
  ("Two pages or columns in one picture" in Transcription settings).
- **Folds**: a fold is no longer masked when nothing is written beyond it (a ruled frame or the edge of the
  leaves can look like one).

#### Patterns in "Words in the text" (0.24.1)

Plain words are looked for anywhere, as before, and all of them must be on the page. A word with `*` (any
letters) or `?` (one letter) is matched as a whole word: `trad*`, `h?zer`, `*mente`. Text written between
slashes is a regular expression: `/a[ñn]o de 17\d\d/`. Accents and capitals are ignored in every case, and what
matched is marked in the transcription.

#### Search results (0.24)

- **Search by meaning returns the top pages by similarity** (5, 10, 20 or 50; 10 unless changed), not every
  page above a cut-off. They are listed under the search box, ranked, each with its similarity score and the
  passage; clicking one opens the page at the passage. With "Only these pages" on, the page list shows just
  those pages, in order of similarity, with rank and score on each card.
- **Ask the model** shows the expected time before a search (from this computer's measured reading speed),
  and each past search folds and unfolds on its own; a new one unfolds and the others fold away.

#### Marked areas and marginal notes (0.23)

- **A marked area's text** is offered with three plain choices: *Add as a marginal note*, *Replace the N
  lines in the box* (the lines that would go are listed), *Add to the text as new lines*.
- **A note is one note, however many lines.** Lines made a note together (select them in the page text, then
  "Make these N lines a marginal note"), or transcribed from one marked area, are one footnote.
- **Cleaning the text of a note.** When a marked area is added as a marginal note and lines of the
  transcription lie partly in that area, the area is masked and the page is transcribed again without it, so
  the note's words leave the running text. The note itself is kept through that and any later transcription
  of the page. Decisions already made on that page's lines are made again.
- **Line by line** lists marginal notes in a part of their own after the text.
- **The page card of Transcription settings** runs: masks, a part of the page, line positions, instructions
  for the model, then the button to transcribe the page again.

#### Marginal notes, search by meaning with embeddings, asking the model (0.22)

- **Marginal notes are footnotes.** A line can have the role "margin". The model is asked to give notes
  written in the margin that way; a short line whose box lies wholly outside the text column is also taken as
  one (`pipeline.margin_from_boxes`); and any line can be made one, or moved back, from the bar under the
  text. A marginal note is left out of the running text: a small number stands at the line it is level with,
  and the notes are listed under the page's text. Exports number them through the document and write them as
  footnotes: `[^n]` definitions in Markdown, `[n]` in plain text and Word, after each page's text.
- **Search by meaning** (the search box above the pages) uses an embedding model (`app/embed.py`). Every few
  lines of the transcription become a vector, kept in the document's folder (`search.npz`) and redone only for
  pages whose text changed; a question becomes a vector and the nearest passages are the answer, best first.
  Opening a found page puts the selection on the passage. The model is multilingual (Qwen3-Embedding 0.6B,
  `Qwen/Qwen3-Embedding-0.6B-GGUF`, Q8, 0.64 GB). It comes from, in order: the model server, if it answers `/v1/embeddings`; the app's own llama.cpp started a second time,
  with the model offered for download on the first search.
- **Ask the model** (title row) is the slow search: the language model reads the transcription in parts and
  answers a description or a question. It has its own panel, and every search is kept with the document
  ("Past searches") so it can be shown again without asking again.

#### Paragraphs, indentation, search marks (0.20)

- **Enter** in the page text is a line break where the cursor is: at the start of a line that line begins a
  new paragraph; at its end the next line does; inside a line the line is broken in two and the second part
  begins a new paragraph (it shares the first part's place on the scan). **Backspace** at the start of a line
  takes off its indentation, then its paragraph break. **Tab** and **Shift+Tab** set a line in and back, up
  to four steps. All of it can be undone, travels in shared files, and is written in the plain text and Word
  exports (Markdown and PDF do not show indentation).
- **Indentation from the scan.** When a page is transcribed, a line whose box starts clearly right of the
  left margin but runs to the right margin is taken as the start of a paragraph and shown set in
  (`pipeline.indent_from_boxes`). Short lines set in from both sides are left alone. Pages transcribed before
  this keep their layout until transcribed again.
- **Words searched for** in "Words in the text" are marked in the transcription and in the overlaid text. It
  uses the browser's highlight feature, which leaves the text itself untouched; a WebKit older than Safari
  17.2 simply shows no marks.
- **The open page** in the page list has the violet as its own border, in place of the state-coloured one.

#### The page text as one text, one highlight style (0.19)

- **Page text is edited as text.** The whole page is one editable text: click and drag across lines, Ctrl+A,
  Shift with the arrow keys, type over a selection, delete across lines. What changed is worked out line by
  line afterwards: a line whose words differ is an edit, a line that is gone or empty is removed (words left
  from the end of a selection stay with their own line). It is saved when the cursor moves to another line,
  on Enter (which goes on to the next line) and on leaving the text; Esc puts unsaved typing back. Ctrl+Z
  inside the text is the text's own undo; outside it, the app's. Line by line view keeps a box per line.
- **A selection over several lines** is shown as one area on the scan.
- **One highlight.** The open page has a thin violet ring. The page being transcribed has the same violet
  line with small white-rimmed beads travelling along it; the old pink and amber arcs are gone.
- **Pages header.** "Accept all suggestions" is in the review colour. "Status colours" switches the pages'
  state colours off and on; the open page's ring and the beads stay.
- **Page list width** stops at 168 px, where a row still holds its number and longest label, and turns into
  cards only once two full-width cards fit. While its edge is dragged, one page is held at its height.
- **Review card.** No explanatory sentence above a suggestion; "Transcribed" and "Suggested"; "Keep
  original". "Accept suggestion" and "Mark page checked" are green.

#### Deleting lines, leaving all as they are (0.18)

- **Delete lines.** Emptying a line while typing in it removes the line. Ctrl- or Cmd-click lines in the
  transcription to select several (Shift-click takes the run from the line the cursor is on), then "Delete N
  lines" or the Delete key. "Delete line" is also in the bar under the text. All of it can be undone, and a
  removal travels in shared files.
- **Leave all as they are** sits next to "Leave as it is" on a line flagged with nothing suggested, and
  settles every such line on the page at once.
- **A page of nothing but [unclear]** is taken as a page with no writing (a blank leaf, a cover).
- **A suggested title** is announced once, when it is made, not each time the document is opened.

#### Settings panel, highlighting, follow (0.17.1)

- **Transcription settings** has two cards: the open page (instructions for the transcription model, the
  instruction library, excluded areas, a part of the page) and "Whole document", folded until opened.
  Explanations under the settings are hidden until "ⓘ Help" in the panel's header is switched on.
- **The guide** from a settings button runs down both sides of the button from the middle of its top edge,
  meets where the line leaves at the bottom, and the line ends a short way down each side of the panel.
- **Review highlighting** (a tick box above the transcription) switches the marks of each line's state off
  and on, in the text and on the scan. The choice is remembered.
- **Follow the model** is on for every document unless it was switched off for that document.

#### Masks, folds and the page in progress (0.14)

- **Find fold** (above the scan, and in the Transcribe again options) looks for a book's fold on the open page
  at once. What it found stays in a strip under the scan until dismissed: where the fold is and how much is
  masked, or that none was found. The whole-document button in Transcription settings leaves its result
  under the button: pages looked at, pages with a fold, pages newly masked, pages left alone because their
  masks were drawn by hand.
- **The fold finder** (`layout.find_fold`) looks for a faint darker line in the outer two fifths of the
  picture, in ten horizontal strips, and accepts it when at least six strips agree on one straight line. The
  mask is a four-cornered shape that follows the line, so a leaning fold gets a leaning mask.
- **When the fold is looked for.** Every transcription of a page that has no mask looks again, before the
  page is sent: with "Always look for the fold", any fold found is masked; with the default setting, a fold
  seen in at least eight of the ten strips is masked straight away, and a fainter one only if the model then
  says the picture is an open book. A page whose mask you removed by hand is left alone until you press Find
  fold or "Look for the fold on every page now".
- **A page asked for animates at once** on its card ("Starting"), before the model has taken it up.
- **Masks are shapes.** *Exclude area* places corners with clicks; the first corner again, a double-click or
  Enter closes the shape, Backspace takes a corner back, Esc cancels. Corners snap to the picture's edges and
  into line with other corners (Alt places one freely). A mask clicked on the scan shows its corners: drag
  them, drag a small mark between two corners to make a new one, double-click a corner to remove it. A mask
  that is edited becomes yours and is no longer replaced automatically.
- **The page in progress** is marked by two arcs travelling round it, each a pink-to-amber core in a
  near-black casing, so it shows on white panels and on the dark surround of a photograph.
