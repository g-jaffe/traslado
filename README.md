# Traslado

Traslado turns handwritten and printed pages into text you can edit, search and export. It runs on your own computer, on a
Mac or a Windows PC, with a language model that also runs on your computer: your documents are not sent anywhere.

Drop in scans, phone photos or PDFs. The model transcribes each page, then checks its own transcription against
the image and marks the lines it is unsure of. You review those lines with the original beside the text. The model
can also build an index of the document, list the people, places and works it names, and answer questions about it.
Export to Word, searchable PDF, Markdown or plain text.

It was made for 17th and 18th century Spanish manuscripts, and comes with notes for that hand (period spelling
kept, abbreviations expanded in brackets). It reads other handwriting and printed books too, and finds the pictures
on the pages with their captions. The name: in Golden Age Spanish a *traslado* is a copy taken from an original.

![Reviewing a page: the index on the left, the pages grouped by section, the scan, and the transcription with the model's suggestion for one line](docs/images/review.png)

> **Early version.** Traslado is new and has had little use on real manuscripts. Expect rough edges, and check
> its transcriptions against the page. The screenshots show a real manuscript, the translator's prologue to a 1792
> Spanish translation of Graffigny's *Cartas de una Peruana*. Everything the model appears to have written in
> them (the transcription, the index, the entities, the answer to a question) was prepared by hand from those pages
> for the pictures: it is not a model's output.

## What you need

A Mac (macOS 12 or later; Apple Silicon recommended) or a PC with Windows 10 or 11, 64-bit.

Traslado offers three models and suggests the one that suits your computer's memory:

| Model | Download | Runs well on |
|---|---|---|
| Qwen3.8 27B | 18 GB | A graphics card with 24 GB, or a Mac with 32 GB. The most accurate |
| Qwen3.5 9B | 7 GB | A graphics card with 10 to 12 GB, or a Mac with 16 GB |
| Qwen3.5 4B | 4 GB | A graphics card with 6 to 8 GB, or no graphics card at all |

A model that is bigger than the graphics card still runs, shared between the card and ordinary memory, more
slowly. Without a powerful computer, Traslado can also use a model running on another computer on your network.
See [Choosing a model](#choosing-a-model).

## Install

1. Open the [latest release](../../releases/latest) and download the file for your computer:

   | Your computer | File |
   |---|---|
   | Mac with Apple Silicon (M1 and later) | `Traslado-<version>-arm64.dmg` |
   | Mac with an Intel processor | `Traslado-<version>-x64.dmg` |
   | Windows | `Traslado-<version>-win-x64-Setup.exe` |

2. Install it.
   - **Mac:** open the `.dmg` and drag Traslado to Applications.
   - **Windows:** run the `Setup.exe`. It installs for your user only and needs no administrator password.

3. Open it. The app is not signed with a paid developer certificate, so the system asks you to confirm the
   first time:
   - **Mac:** open Traslado once, then go to System Settings > Privacy & Security and press **Open Anyway**.
     On macOS 14 and earlier, right-click the app and choose Open.
   - **Windows:** on "Windows protected your PC", press **More info**, then **Run anyway**.

## First run

Traslado opens on your library. If it finds no model on the computer, it offers to download the one that suits
this computer's memory:

![The library on first launch, offering to download a model](docs/images/first-launch.png)

Press **Download**. The download can be interrupted and carries on where it stopped. Nothing is downloaded until
you press the button. Settings lists all three models, with how each would run on your computer.

If you already have vision models on the computer (for example from Ollama or LM Studio), Traslado finds them
and uses the largest. If that one is too big for the computer, the library says so and suggests another.

## Using it

### 1. Add a document

Drop scans, photos or a PDF on the library, or press **Import**. Each drop becomes one document. Nothing is sent
to the model yet: open the document and press **Transcribe all pages**, or **Only page 1** to try one page first.

![The library with two documents](docs/images/library.png)

### 2. Review

A document opens on one screen: the **Index** on the left, the **pages**, the **scan** of the open page, and on
the right its **transcription** (or one of the panels below).

- **Lines to review.** Pages with lines the model doubts are marked in orange. Press **Next flag** to go to the
  next one: you see what the model transcribed and what it suggests, and choose **Accept suggestion**,
  **Keep original** or **Type it myself**. You can also type straight into the text, like in a text editor.
  When a page is right, press **Mark page checked**.
- **The scan and the text are linked.** Click a line in the text to see it on the scan; drag over the scan to
  select the lines under it in the text. **Overlay transcription** draws the text over the writing; the eye
  button hides everything drawn over the scan.
- **The page list** groups the pages by section. Drag its edge to make it wider: the pages become cards, as many
  across as fit. Drag over pages, or Ctrl/Cmd-click them, to choose several and transcribe, review or tag them
  together.
- **The index** lists the document's sections and, under each, short summaries of what happens in it. Click an
  entry to go there; **Pin** keeps the index open, otherwise it folds away to the left edge. **Edit** (or a
  double click) shows the whole index as text you can change, one entry a line (`#` for the top level, `##`
  below it, then the title and `@ page.line` where it starts), and lets the model add or rewrite sections and
  add summaries. A padlock keeps an entry as it is when the model rewrites the rest.
- **Bookmarks** (press B) mark pages to come back to. Type `#` in the search to find them, and keywords, by name.

### 3. Guide the model

**Transcription controls** (the quill button, next to **Transcribe page**) is where you tell the model about the
document, and where a page, or a part of it, is transcribed again.

![Transcription controls: the note library, a custom note, and the notes as the model will be given them](docs/images/controls.png)

- **Notes to the model**, for the whole document or for one page only (the switch at the top). Write a
  **custom note**, or tick notes from the **Note Library**. The library comes with two notes for early modern
  Spanish (period spelling kept; abbreviations expanded in brackets) and keeps your own: **Save to library**
  asks for a short abbreviation and a name, or has the model suggest them.
- **Notes sent to the transcription model** shows, as a page, exactly what the model will be told with this
  page, each note in its colour from the library.
- **Transcribe page** reads the page again from the start with these notes. **Focus on area**: drag a box on
  the scan, and the model reads only that part, enlarged; you then choose whether its lines replace the old
  ones, are added, or are a marginal note. **Exclude area** paints part of the page over before the model sees
  it (a facing page, a stamp).
- Below these: **Mask occluded pages** for books photographed open (the strip of the facing page beyond the
  fold is painted over), **Split columns into separate images**, and **Model auto review after transcription**
  (the check against the scan that marks lines to review; it doubles the time a page takes).

### 4. Keywords and entities

**Keyword and entity extraction** builds a list of the people, places, works or anything else you ask for, in
categories you choose (or the model suggests), each entity with a short definition. **Tag all pages** has the
model mark the pages each entity appears on.

![Keyword and entity extraction: categories, a chart of the pages each entity is on, and the list with its switches](docs/images/entities.png)

Switch entities on in the list (click the switches, or drag down them): their pages are picked out in the page list,
their names are highlighted in the text, and the chart labels them. An index of the entities with their
definitions can be added to the end of an export.

### 5. Ask the model

**Ask the model** answers questions about the document from its transcription, with references to the pages and
the passages it used. Each conversation is kept, and you can ask follow-ups. Ask for *everything* of a kind
("find every ... and group them by ...") and the model reads every page for it and answers with a complete
list, in the groups you asked for.

![Ask the model: a request for every reason the translator gives, answered in groups with page references](docs/images/ask.png)

The model reads the whole transcription for each question, so a question about a long book takes minutes, not
seconds. While it works, the pages it is reading are ringed in the page list.

### 6. Export

Press **Export**, choose a format, and check the preview. Word, Markdown and plain text can begin with a table of
contents from the index (choose which levels); lines you have not reviewed can be highlighted so a reader knows
which they are; pictures can stay in place, go to an appendix, or be saved as image files.

![The export screen: a scrolling preview with the index's titles, and the format choices](docs/images/export.png)

To work on a document with someone else, choose the **Traslado file** format. That saves the scans, the text
and the history of changes in one file. They drop it on their library, review, and send theirs back; the
two copies merge.

### While the model works

- **The queue.** Everything you ask of the model waits its turn; the newest request goes first. Click the
  progress bar to see the queue, change its order or cancel. **Pause queue** holds it: nothing new is started
  (a long piece of work, such as the index, stops at its next step) until you press **Resume queue**.
- **Follow.** While the model works, **Follow** keeps in view what it is working on: the page being
  transcribed, the index or the entity list as it is written, or the pages read for an answer.
- **The ring** round a page or section shows what the model is working on. Its style, colour and speed are in
  Settings, under **Work in progress animation**, and the buttons that start the model's work take its colour.

## Choosing a model

Settings (in the library's toolbar) has three ways to run the model:

- **Run it for me on this computer** (the default). Traslado starts and stops the model itself. You can pick
  any vision model in GGUF format that you have on disk.
- **Ollama or LM Studio on this computer**, if you already use one of them.
- **On another computer.** Give the address of a server that speaks the OpenAI API, such as llama.cpp's
  `llama-server` on a more powerful machine. The page images are sent to that server and nowhere else.

A larger model reads difficult hands better and is slower. Transcription quality depends heavily on the model.
Settings can **compare models on your checked pages**: each model transcribes a few pages you have already
corrected and is scored against your text, so you can see which reads your documents best on your computer.

The context size (how much the model can hold at once) has a slider in Settings. Its left end is the least a
page needs, the suggested size is marked, and it stops where your computer's memory does. Settings also has a
temperature limit, for a computer that runs hot.

## Privacy

- Documents, scans and text stay on your computer.
- The model runs on your computer, unless you point Traslado at a server yourself.
- Traslado uses the internet for two things only: downloading a model when you ask, and one request to GitHub
  at start to see whether a newer version exists. That request carries nothing about you or your documents,
  and Settings has a switch to turn it off.

## Updating

When a newer version is published, the library shows a notice with a Download button. Install it over the old
copy the same way as the first time. Your documents and settings are kept.

## Where your data is

| | Folder |
|---|---|
| Mac | `~/Library/Application Support/Traslado` |
| Windows | `%LOCALAPPDATA%\Traslado` |

Removing the app by hand (dragging it to the Trash) leaves this folder alone. Uninstall from Settings to choose
what to delete of it (below).

## Uninstalling

Settings > Uninstall Traslado. Choose what to delete: the models Traslado downloaded and its settings are
ticked; your documents are kept unless you tick them. On Windows, uninstalling from the system's list of programs
asks the same questions.

## Run from source

For developers, or to try it without an installer. You need Python 3.10 or newer.

    python -m venv .venv
    . .venv/bin/activate            # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python traslado.py

Run this way, Traslado needs a model server: install [llama.cpp](https://github.com/ggml-org/llama.cpp) so that
`llama-server` is on your PATH, or use the "On another computer" setting.

## More

- [Documentation](docs/DOCUMENTATION.md): how each feature works, how the installers are built and published,
  what has and has not been tested, and the changes in each version.
- [Third-party notices](THIRD_PARTY_NOTICES.md): the open-source software Traslado is built on.
- Traslado's own code has no licence yet: you are welcome to read it and to use the published installers, but
  no right to modify or redistribute the code is granted for now.
