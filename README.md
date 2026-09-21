# MyDict

A self-hosted web dictionary for MDict (`.mdx` / `.mdd`) files. The backend is Python + FastAPI and the frontend is plain JavaScript modules with no build step, so it runs locally or in Docker on a NAS.

![Looking up a word in several dictionaries at once](Image/Screenshot1.png)

*Lookup: every dictionary is searched at once, with UK / US pronunciation and a jump list of the dictionaries that have the word.*

![Sentence mode: words become buttons, selected words are looked up below](Image/Screenshot2.png)

*Sentence mode: each word is a button. Selected words are looked up below and can be added to the word book together.*

## Features

- **Search every dictionary at once**: all enabled dictionaries are searched together. Each one renders in its own Shadow DOM, so dictionary styles never clash.
- **Dictionary groups**: switch groups under the search box to search only some dictionaries.
- **Base forms**: `went → go`, `knives → knife`, `came on → come on`, `gave him up → give sb up`.
  Candidates are checked against the dictionaries first, so only entries that actually exist are suggested.
- **Sentence mode**: enter a whole sentence and every word becomes a button.
  - Phrases are selected together: clicking `came` also selects `on`, and `gave` and `up` are linked in `gave it up`.
  - Likely-unknown words are pre-selected. The selected word's entry is shown below, and the selection can be added to the word book in one click.
  - Chinese and Japanese sentences are split too.
- **AI analysis (optional)**: connect Claude or any OpenAI-compatible API (DeepSeek, Qwen, Kimi, Ollama, …).
  It finds harder phrases and gives in-context meanings and a translation of the sentence, in the interface language. The API key is stored on the server only.
- **Word book and Anki**: looked-up words and lookup counts are recorded automatically. Preview cards, then send them to Anki through AnkiConnect, optionally with pronunciation. You can also export a text file that Anki can import.
- **Interface**:
  - Chinese / English / Japanese
  - Light and dark themes
  - Web fonts served from the `Front` folder, so every device looks the same
  - Adjustable entry text size
  - Optional "Look up" button when you select text in an entry
  - Mobile layout

## Running locally (Windows)

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Or double-click `run.bat`, then open http://127.0.0.1:8000 .

On first start an index is built for each dictionary and stored in `data/index/`. This usually takes a few seconds.

> **Pronunciation**: most MDict sounds are Speex (`.spx`), which browsers cannot play, so the server converts them with **ffmpeg**.
> The Docker image includes ffmpeg. On Windows, install it with `winget install Gyan.FFmpeg`. Without ffmpeg, the browser's speech synthesis is used instead.

## Deploying to a NAS (Docker)

### Folder layout

Create a folder on the NAS (for example `/volume1/docker/mydict`) and put the project, dictionaries and fonts in it:

```
mydict/
├── app/                 application code
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── Dict/                dictionaries (.mdx / .mdd / .css / images)
├── Front/               fonts (.ttf / .otf / .woff2)
└── data/                created automatically: word book, settings, indexes, audio cache (back this up)
```

### Synology (Container Manager)

1. Upload the folder above to `/volume1/docker/mydict` with File Station.
2. Open **Container Manager → Project → Create**.
3. Name the project `mydict`, choose `/volume1/docker/mydict` as the path, and select "Use existing docker-compose.yml" as the source.
4. Click through to finish. Container Manager builds the image and starts it (the first build takes a few minutes).
5. Open `http://<NAS-IP>:8000` in a browser.

### Other NAS / command line (SSH)

```bash
cd /volume1/docker/mydict
docker compose up -d --build
```

Use `docker compose logs -f` to view logs and `docker compose down` to stop.

### Updating

Replace the application files such as `app/`, then rebuild. The word book and settings in `data/` are kept:

```bash
docker compose up -d --build
```

On Synology: Container Manager → Project → mydict → Action → Build.

### Building the image on a PC (optional)

If the NAS is slow or you don't want to build on it, build the image on a computer with Docker and export it. On Synology, import it under Container Manager → Image → Import.

```bash
docker build -t mydict:latest .
docker save mydict:latest -o mydict.tar
```

For an ARM NAS, specify the platform:

```bash
docker buildx build --platform linux/arm64 -t mydict:latest --load .
```

### Environment variables

| Variable | Default (Docker) | Description |
|---|---|---|
| `DICT_DIR` | `/dict` | Dictionary folder |
| `FONT_DIR` | `/fonts` | Font folder |
| `DATA_DIR` | `/data` | Data folder (word book, settings, indexes, audio cache) |
| `AUTH_USER` / `AUTH_PASSWORD` | empty | Setting both enables a login (the browser asks for a user name and password). **Always set these** if the service is reachable from the internet |
| `CACHE_MB` | `96` | Memory limit for decompressed dictionary data |
| `TZ` | `Asia/Shanghai` | Time zone |
| `LOG_LEVEL` | `INFO` | Log level |

The health check endpoint is `/healthz`. When login is enabled, `/healthz` and `/api/audio/*` stay public, because Anki cannot log in when it downloads pronunciation files.

## Adding dictionaries

1. Put each dictionary in its own subfolder of `Dict/`. A folder can contain:
   - the `.mdx`
   - `.mdd` files, including split volumes such as `.1.mdd` and `.2.mdd`
   - the dictionary's own CSS and images
2. Go to **Settings → Dictionaries → Rescan**. No restart is needed.

When a folder contains a single dictionary, the folder name is used as its display name.

> Many dictionaries rely on `.css` files in the same folder for their layout (for example Oxford's `o8c.css`). Without them, entries lose their formatting.

## Fonts

1. Put `.ttf` / `.otf` / `.woff` / `.woff2` files in `Front/`.
2. In **Settings → Interface → Font**, click "Reload" and choose the font.

Font names are read from the font files. Because the server delivers the font to the browser, phones, tablets and computers all look the same.

## Anki

1. Install the Anki add-on **AnkiConnect** (code `2055492159`) and keep Anki running.
2. In **Settings → Anki**, click "Connect to Anki" and allow access when Anki asks. Then choose the deck, the note type, and the front and back fields.
3. In the **Word book**, select words → **Preview & send to Anki** → **Send to Anki**.

Cards that already exist are not added again. If you can't use AnkiConnect, use "Export text file" and import it in Anki with File → Import.

## Code structure

```
app/
  main.py        entry point (uvicorn app.main:app)
  web.py         FastAPI app factory: middleware, error handling, static files
  config.py      configuration from environment variables
  services.py    wires the services together (one instance per process)
  i18n.py        server messages (Chinese / English / Japanese)
  api/           HTTP endpoints, one router per file; they only validate input and call the services
  mdict.py       MDX/MDD parser + SQLite index + shared block cache (zlib / LZO)
  dicts.py       dictionary discovery, entry reading, resource resolution
  catalog.py     dictionary order, enabled state, group filtering
  lookup.py      lookup logic: exact / loose match, base forms, suggestions, pronunciation
  lemma.py       base-form detection (rules + irregular word list, no dependencies)
  bigbang.py     sentence splitting, phrase detection, word suggestions
  llm.py         optional AI analysis (Claude SDK / OpenAI-compatible API)
  anki.py        Anki card generation
  audio.py       audio conversion (ffmpeg)
  fonts.py       font folder scanning and font-name reading
  sounds.py      sound:// link handling
  store.py       word book / groups / settings (SQLite, transaction-safe, validated settings)
  static/
    index.html   page structure (all text comes from the translation table)
    style.css    styles; entry.css holds base styles inside entries
    js/          frontend modules:
      main.js          entry point and router
      bus.js           event bus (modules never call each other directly)
      state.js         state
      nav.js           navigation
      i18n.js          translations; messages.js is the translation table
      prefs.js         interface preferences
      util.js          helpers
      entry.js         entry rendering
      lookup.js / bang.js / words.js / anki.js / settings.js / groups.js   pages
```

## License

GPL-3.0 — see [LICENSE](LICENSE).
