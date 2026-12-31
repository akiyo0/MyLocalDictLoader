"""Compare one local MyDict sound with a fresh conversion and any cached copy."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app.audio import PLAYABLE, AudioConverter
from app.config import Config
from app.dicts import Registry


def read_source(source: str, cfg: Config, scratch: Path) -> tuple[str, bytes, str | None]:
    """Accept a local audio file or a copied API URL. Never make a network request."""
    path = unquote(urlsplit(source).path)
    if not path.startswith("/api/audio/"):
        file = Path(source)
        return file.name, file.read_bytes(), None
    did, _, name = path.removeprefix("/api/audio/").partition("/")
    registry = Registry(cfg.dict_dir, str(scratch / "index"))
    dictionary = next((d for d in registry.discover() if d.id == did), None)
    if dictionary is None or not name:
        raise ValueError("No matching dictionary or resource path. Check DICT_DIR and the audio URL.")
    try:
        dictionary.open()
        if not dictionary.ready:
            raise ValueError(dictionary.error)
        data = dictionary.resource(name)
        if data is None:
            raise ValueError("Sound not found in the local dictionary.")
        return name, data, f"{did}/{name}"
    finally:
        dictionary.close()


def decode(ffmpeg: str, data: bytes, dest: Path, decoder: str | None = None) -> None:
    options = ["-c:a", decoder] if decoder else []
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-n", *options, "-i", "pipe:0", "-vn", "-c:a", "pcm_s16le", str(dest)],
        input=data, capture_output=True, timeout=20,
    )
    if result.returncode:
        print(f"{dest.name} unavailable: {result.stderr.decode(errors='replace')[:250]}")


def compare(source: str, cfg: Config, output_dir: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        name, raw, cache_key = read_source(source, cfg, scratch)
        if not raw:
            raise ValueError("Empty audio resource.")
        output_dir.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="probe-", dir=output_dir))
        print("Output folder:", out.resolve())
        ext = Path(name).suffix.lower()
        if ext not in PLAYABLE and ext != ".spx":
            ext = ".bin"
        (out / ("01-source" + ext)).write_bytes(raw)
        converter = AudioConverter(tmp)
        print("ffmpeg:", converter.ffmpeg or "not found")
        if converter.ffmpeg:
            decode(converter.ffmpeg, raw, out / "02-decoded.wav")
            if b"Speex" in raw[:120]:
                decode(converter.ffmpeg, raw, out / "02-libspeex.wav", "libspeex")
        current = converter.get(cache_key or name, name, raw)
        if current is None:
            print("No playable output. Check ffmpeg and the source format.")
        elif current[0] == raw:
            print("Direct playback. The server returns the source bytes unchanged.")
        else:
            (out / "03-fresh.mp3").write_bytes(current[0])
            print("Fresh conversion:", len(current[0]), "bytes")
            if converter.ffmpeg:
                browser = converter.get(cache_key or name, name, raw, playback=True)
                if browser:
                    (out / "05-browser.wav").write_bytes(browser[0])
        if cache_key and (current is None or current[0] != raw):
            cached = converter.cache_path(cfg.data_dir, cache_key, raw)
            if not cached.is_file():
                # A pre-upgrade MP3 can still be useful as an A/B reference.
                key = hashlib.sha1(cache_key.encode()).hexdigest()
                cached = Path(cfg.data_dir) / "audio" / key[:2] / (key + ".mp3")
            if cached.is_file():
                previous = cached.read_bytes()
                (out / "04-cached.mp3").write_bytes(previous)
                if current:
                    print("Cached and fresh bytes match:", previous == current[0])
            else:
                print("No cached MP3 at the configured DATA_DIR.")
        return out


def main() -> None:
    cfg = Config.from_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Local file or /api/audio/... URL from this dictionary installation")
    parser.add_argument("--out", type=Path, default=Path(cfg.data_dir) / "diagnostics")
    args = parser.parse_args()
    try:
        compare(args.source, cfg, args.out)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
