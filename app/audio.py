"""Converts dictionary sounds into something browsers and Anki can play."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import threading
import uuid

log = logging.getLogger("mydict.audio")

PLAYABLE = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
            ".aac": "audio/aac", ".opus": "audio/ogg", ".flac": "audio/flac"}


class AudioConverter:
    """Transcodes Speex (.spx, unsupported by browsers) to MP3 with ffmpeg; results are cached on disk."""

    def __init__(self, data_dir: str, max_parallel: int = 4):
        self.cache_dir = os.path.join(data_dir, "audio")
        os.makedirs(self.cache_dir, exist_ok=True)
        self.ffmpeg = shutil.which("ffmpeg")
        self._sem = threading.Semaphore(max_parallel)

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg)

    def get(self, cache_key: str, path: str, data: bytes) -> tuple[bytes, str] | None:
        """-> (body, content type), or None when the sound cannot be made playable."""
        ext = os.path.splitext(path)[1].lower()
        if ext in PLAYABLE and not (ext == ".ogg" and b"Speex" in data[:120]):
            return data, PLAYABLE[ext]
        if not self.ffmpeg:
            return None
        h = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()
        out = os.path.join(self.cache_dir, h[:2], h + ".mp3")
        try:
            with open(out, "rb") as f:
                return f.read(), "audio/mpeg"
        except FileNotFoundError:
            pass
        body = self._convert(path, data)
        if body is None:
            return None
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            tmp = f"{out}.{uuid.uuid4().hex}.tmp"  # unique: two requests may convert the same file at once
            with open(tmp, "wb") as f:
                f.write(body)
            os.replace(tmp, out)
        except OSError as e:  # a read-only cache must not break playback
            log.warning("cannot cache %s: %s", path, e)
        return body, "audio/mpeg"

    def _convert(self, path: str, data: bytes) -> bytes | None:
        with self._sem:
            try:
                r = subprocess.run(
                    [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                     "-ac", "1", "-codec:a", "libmp3lame", "-b:a", "64k", "-f", "mp3", "pipe:1"],
                    input=data, capture_output=True, timeout=20)
            except (OSError, subprocess.TimeoutExpired) as e:
                log.warning("ffmpeg failed for %s: %s", path, e)
                return None
        if r.returncode != 0 or not r.stdout:
            log.warning("ffmpeg failed for %s: %s", path, r.stderr.decode("utf-8", "ignore")[:300])
            return None
        return r.stdout
