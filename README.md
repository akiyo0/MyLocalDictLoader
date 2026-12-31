# MyDict

A self-hosted web dictionary for MDict (`.mdx` / `.mdd`) files. The backend is Python + FastAPI and the frontend is plain JavaScript modules with no build step, so it runs locally or in Docker on a NAS.

[中文使用与维护指南](docs/GUIDE.zh-CN.md) · [发音撕裂排查](docs/AUDIO.zh-CN.md) · [接口速查](docs/API.zh-CN.md) · [代码与前端评审](docs/REVIEW.zh-CN.md) · [架构与改造方案](docs/ARCHITECTURE.zh-CN.md)

Bring your own trusted dictionaries. This is a shared instance. Everyone with access uses the same word book, dictionary groups, AI configuration and Anki settings. Language, appearance and the active group are stored in each browser.

![Looking up a word in several dictionaries at once](Image/Screenshot1.png)

*Lookup: every dictionary is searched at once, with UK / US pronunciation and a jump list of the dictionaries that have the word.*

![Sentence mode: words become buttons, selected words are looked up below](Image/Screenshot2.png)

*Sentence mode: each word is a button. Selected words are looked up below and can be added to the word book together.*

## Features

- **Search every dictionary at once**: all enabled dictionaries are searched together. Each one renders in its own Shadow DOM for style isolation. Treat dictionary HTML as trusted content.
- **Dictionary groups**: switch groups under the search box to search only some dictionaries.
- **Base forms**: `went → go`, `knives → knife`, `came on → come on`, `gave him up → give sb up`.
  Candidates are checked against the dictionaries first, so only entries that actually exist are suggested.
- **Sentence mode**: enter a whole sentence and every word becomes a button.
  - Phrases are selected together: clicking `came` also selects `on`, and `gave` and `up` are linked in `gave it up`.
  - Likely-unknown words are pre-selected. The selected word's entry is shown below, and the selection can be added to the word book in one click.
  - Chinese and Japanese sentences are split too.
- **AI analysis (optional)**: connect Claude or any OpenAI-compatible API (DeepSeek, Qwen, Kimi, Ollama, …).
  It finds harder phrases and gives in-context meanings and a translation in the interface language. AI analysis sends the sentence and tokens to the configured service. The server stores the key in `data/app.db` and returns a mask. Changing provider or endpoint clears the old key and disables automatic analysis.
- **Word book and Anki**: looked-up words and lookup counts are recorded automatically. Preview cards, then send them to Anki through AnkiConnect, optionally with pronunciation. You can also export a text file that Anki can import.
- **Interface**:
  - Chinese / English / Japanese
  - Neutral gray by default, with system, light, dark, parchment, forest, deep sea and lavender themes
  - Web fonts served from the `Front` folder, so every device looks the same
  - Adjustable entry text size
  - Optional "Look up" button when you select text in an entry
  - Mobile layout

## Running locally (Windows)

Use Python 3.12 for the tested setup. Run from the project root with your Python environment active. **Existing installations should reinstall requirements** to add the HTML sanitizer (nh3). Docker users should rebuild the image. The new index filenames trigger a one-time rebuild. Old indexes and audio caches remain on disk.

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Once the dependencies are installed, you can also use `run.bat` if the default `python` has those packages. Open [MyDict](http://127.0.0.1:8000/).

On first start an index is built for each dictionary in `data/index/`. Check **Settings → Dictionaries** for progress and errors. The app can serve requests while indexing.

> **Pronunciation**: most MDict sounds are Speex (`.spx`), which browsers cannot play, so the server uses **ffmpeg** to decode them to PCM WAV for browser playback and MP3 for Anki. The browser buffers short clips before playback and fades their edges.
> The Docker image includes ffmpeg. On Windows, install it with `winget install Gyan.FFmpeg` and restart the server. Supported MP3 and WAV files play directly. Failed playback can fall back to browser speech synthesis. For distorted sound, see [Audio diagnostics](#audio-diagnostics).

## Deploying to a NAS (Docker)

Compose publishes port 8000 on the host by default. Restrict access to trusted users. For a same-host reverse proxy, bind the port to `127.0.0.1:8000:8000`. Use HTTPS for remote access with [HTTP Basic authentication](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Authentication#security_of_basic_authentication).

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
| `AUTH_USER` / `AUTH_PASSWORD` | empty | Both must be nonempty to enable the browser login prompt. UTF-8 credentials are supported |
| `CACHE_MB` | `96` | Shared decompressed-block cache budget in MiB. Total process memory also includes indexes and active requests |
| `TZ` | `Asia/Shanghai` | Time zone |
| `LOG_LEVEL` | `INFO` | Log level |

The health check endpoint is `/healthz`. When login is enabled, `/healthz` and `/api/audio/*` stay public, because Anki cannot log in when it downloads pronunciation files.

### Backup and restore

Stop the service before copying the entire `data/` directory. Keep separate copies of `Dict/`, `Front/` and your deployment configuration. Protect backups as secrets. The SQLite database uses WAL and contains the word book, groups, settings and any saved AI key.

To restore, stop the service, retain a copy of the current data, restore the backup and verify write permissions. Preserve the folder layout under `Dict/` so dictionary IDs still match. Restart and check the word count, groups and dictionary status. The `index/` and `audio/` subdirectories can be regenerated.

## Adding dictionaries

1. Put each dictionary in its own subfolder of `Dict/`. A folder can contain:
   - the `.mdx`
   - `.mdd` files, including split volumes such as `.1.mdd` and `.2.mdd`
   - the dictionary's own CSS and images
2. Go to **Settings → Dictionaries → Rescan** after adding or replacing files. Rescan refreshes resources and reuses unchanged indexes. Avoid overwriting a live file in place. Stop the service first if your system cannot replace open files.

The reader targets MDict engine 1.x and 2.x. Engine 3 and record-encrypted dictionaries requiring registration are unsupported. A subfolder with one dictionary supplies its display name. Files directly under `Dict/` use the file stem.

> Many dictionaries rely on `.css` files in the same folder for their layout (for example Oxford's `o8c.css`). Without them, entries lose their formatting.

## Fonts

1. Put `.ttf` / `.otf` / `.woff` / `.woff2` files in `Front/`.
2. In **Settings → Interface → Font**, click "Reload" and choose the font.

Font names are read from the font files. Because the server delivers the font to the browser, phones, tablets and computers all look the same.

## Anki

The browser contacts AnkiConnect directly. Its default address, `http://127.0.0.1:8765`, refers to the device running the browser. When using a NAS, open MyDict in a browser on the Anki computer. Anki must also be able to reach MyDict to download pronunciation files.

1. Install the Anki add-on **AnkiConnect** (code `2055492159`) and keep Anki running.
2. In **Settings → Anki**, click "Connect to Anki" and allow access when Anki asks. Then choose the deck, the note type, and the front and back fields.
3. In the **Word book**, select words → **Preview & send to Anki** → **Send to Anki**.

Sending checks for duplicates within the deck. If you can't use AnkiConnect, use "Export text file" and import it in Anki with File → Import. Text export includes up to 2,000 requested words per call, omits audio and leaves the local Anki status unchanged. The browser reports how many words lack a definition before downloading. Card creation supports the same loose matching as lookup.

## Audio diagnostics

Run from a full checkout on a machine with access to the same dictionary and data directories. Supply a local sound file or the actual `/api/audio/…` URL copied from the browser network panel.

```bash
python -m tools.audio_probe "path/to/word.spx"
```

The tool reads local files only. For a copied URL it builds a temporary index of the matching dictionary. It saves the source, available decoded WAV files, fresh browser and Anki conversions when needed and any matching cached MP3 under `DATA_DIR/diagnostics/`. Keep these samples private. See the [comparison guide and playback findings](docs/AUDIO.zh-CN.md).

## API and tests

With the server running, open [interactive API documentation](http://127.0.0.1:8000/api/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). Use [a read-only lookup](http://127.0.0.1:8000/api/lookup?q=went&record=false) for a smoke check. Omitting `record=false` can update the word book.

Run the offline checks on Python 3.12 after installing the dependencies.

```bash
python -m unittest discover -s tests -v
```

Tests use temporary databases, generated MDX/MDD files and a simulated AI error. To test the playback controller with Node 22.7 or later, run `node --test tests/playback.test.mjs`. See the [review and follow-up](docs/REVIEW.zh-CN.md).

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
  audio.py       WAV/MP3 conversion and content-aware disk cache (ffmpeg)
  content.py     shared entry and card HTML policy (nh3)
  fonts.py       font folder scanning and font-name reading
  sounds.py      sound:// link handling
  store.py       word book / groups / settings (SQLite, transaction-safe, validated settings)
  static/
    index.html   page structure (all text comes from the translation table)
    style.css    styles; entry.css holds base styles inside entries
    js/          frontend modules:
      main.js          entry point and router
      bus.js           shared event notifications between modules
      state.js         state
      nav.js           navigation
      i18n.js          translations; messages.js is the translation table
      prefs.js         interface preferences
      util.js          helpers
      entry.js         entry rendering
      audio.js         buffered playback, fades and speech synthesis fallback
      lookup.js / bang.js / words.js / anki.js / settings.js / groups.js   pages
```

## License

GPL-3.0 — see [LICENSE](LICENSE).
