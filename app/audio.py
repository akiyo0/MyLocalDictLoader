"""Converts dictionary sounds into something browsers and Anki can play."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

log = logging.getLogger("mydict.audio")


def _is_speex(data: bytes) -> bool:
    return data.startswith(b"OggS") and b"Speex" in data[:120]


PLAYABLE = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
            ".aac": "audio/aac", ".opus": "audio/ogg", ".flac": "audio/flac"}


class AudioConverter:
    """Decode Speex once to PCM for the browser. Keep the MP3 contract for Anki."""

    def __init__(self, data_dir: str, max_parallel: int = 4):
        self.data_dir = data_dir
        self.ffmpeg = shutil.which("ffmpeg")
        self._sem = threading.Semaphore(max_parallel)

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg)

    @staticmethod
    def cache_path(data_dir: str, cache_key: str, data: bytes, *, playback: bool = False) -> Path:
        # Include source bytes and recipe so a replaced MDD cannot reuse an old conversion.
        fmt = "wav" if playback else "mp3"
        digest = hashlib.sha256(f"audio-v2:{fmt}:{cache_key}\0".encode())
        digest.update(data)
        key = digest.hexdigest()
        return Path(data_dir) / "audio" / key[:2] / f"{key}.{fmt}"

    def get(self, cache_key: str, path: str, data: bytes, *, playback: bool = False) -> tuple[bytes, str] | None:
        """-> (body, content type), or None when the sound cannot be made playable."""
        ext = os.path.splitext(path)[1].lower()
        if not data:
            return None
        if ext in PLAYABLE and not _is_speex(data):
            return data, PLAYABLE[ext]
        if not self.ffmpeg:
            return None
        out = self.cache_path(self.data_dir, cache_key, data, playback=playback)
        mime = PLAYABLE[out.suffix]
        try:
            cached = out.read_bytes()
            if cached:
                return cached, mime
        except OSError:
            pass
        body = self._convert(path, data, playback=playback)
        if not body:
            return None
        tmp = out.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(body)
            os.replace(tmp, out)
        except OSError as e:
            log.warning("cannot cache %s: %s", path, e)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        return body, mime

    def _convert(self, path: str, data: bytes, *, playback: bool) -> bytes | None:
        # A seekable output lets ffmpeg finalize the RIFF sizes and MP3 gapless metadata.
        # Prefer the reference decoder when available, with the native decoder as fallback.
        decoders = [["-c:a", "libspeex"], []] if _is_speex(data) else [[]]
        codec = ["-c:a", "pcm_s16le"] if playback else ["-c:a", "libmp3lame", "-b:a", "96k"]
        try:
            with self._sem, tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / ("sound.wav" if playback else "sound.mp3")
                for decoder in decoders:
                    result = subprocess.run(
                        [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *decoder,
                         "-i", "pipe:0", "-map", "0:a:0", "-ac", "1", *codec, str(dest)],
                        input=data, capture_output=True, timeout=20)
                    if not result.returncode and dest.is_file() and dest.stat().st_size:
                        return dest.read_bytes()
                log.warning("ffmpeg failed for %s: %s", path, result.stderr.decode("utf-8", "ignore")[:300])
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("ffmpeg failed for %s: %s", path, e)
        return None
