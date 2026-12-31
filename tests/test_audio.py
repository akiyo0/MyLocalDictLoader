"""Exercise binary dictionary resources without a sound device or network."""

import io
import math
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app.audio import AudioConverter
from app.config import Config
from app.dicts import Registry
from tests.fixtures import write_mdd, write_mdx
from tools.audio_probe import compare


class AudioChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Config(str(self.root / "Dict"), str(self.root / "data"), "", "")
        self.mdx = self.root / "Dict" / "Sounds" / "words.mdx"
        write_mdx(self.mdx, {"go": '<a href="sound://uk/go now.wav">UK</a>'})
        self.did = Registry(self.cfg.dict_dir, str(self.root / "index")).discover()[0].id

    def test_mdd_resource_and_direct_playback(self):
        sample = io.BytesIO()
        with wave.open(sample, "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00" * 800)
        data = sample.getvalue()
        write_mdd(self.mdx.with_suffix(".mdd"), {r"\uk\go now.wav": data, r"\us\go.wav": b"other"})
        with patch("app.audio.shutil.which", return_value=None), patch("builtins.print"):
            out = compare(f"/api/audio/{self.did}/uk/go%20now.wav", self.cfg, self.root / "report")
        self.assertEqual((out / "01-source.wav").read_bytes(), data)
        self.assertFalse((out / "03-fresh.mp3").exists())
        self.assertFalse(Path(self.cfg.data_dir).exists())

    def test_probe_preserves_previous_cache(self):
        write_mdd(self.mdx.with_suffix(".mdd"), {r"\uk\go.spx": b"sample"})
        key = f"{self.did}/uk/go.spx"
        with (patch("app.audio.shutil.which", return_value="mock"),
              patch.object(AudioConverter, "_convert", side_effect=[b"old", b"new", b"pcm"]),
              patch("tools.audio_probe.decode"), patch("builtins.print")):
            converter = AudioConverter(self.cfg.data_dir)
            converter.get(key, "uk/go.spx", b"sample")
            out = compare(f"/api/audio/{key}", self.cfg, self.root / "report")
        self.assertEqual((out / "03-fresh.mp3").read_bytes(), b"new")
        self.assertEqual((out / "04-cached.mp3").read_bytes(), b"old")
        self.assertEqual((out / "05-browser.wav").read_bytes(), b"pcm")
        saved = list((Path(self.cfg.data_dir) / "audio").rglob("*.mp3"))
        self.assertEqual([path.read_bytes() for path in saved], [b"old"])

    def test_changed_source_and_playback_format_are_distinct(self):
        converter = AudioConverter(self.cfg.data_dir)
        converter.ffmpeg = "mock"
        key = "example/uk/word.spx"
        with patch.object(converter, "_convert", side_effect=[b"first", b"replacement", b"pcm"]) as convert:
            self.assertEqual(converter.get(key, key, b"one"), (b"first", "audio/mpeg"))
            self.assertEqual(converter.get(key, key, b"two"), (b"replacement", "audio/mpeg"))
            self.assertEqual(converter.get(key, key, b"two", playback=True), (b"pcm", "audio/wav"))
            self.assertEqual(converter.get(key, key, b"two", playback=True), (b"pcm", "audio/wav"))
        self.assertEqual(convert.call_count, 3)

    def test_speex_decoder_fallback(self):
        converter = AudioConverter(self.cfg.data_dir)
        converter.ffmpeg = "ffmpeg"
        calls = []

        def transcode(args, **kwargs):
            calls.append(args)
            if "libspeex" in args:
                return subprocess.CompletedProcess(args, 1, stderr=b"decoder unavailable")
            Path(args[-1]).write_bytes(b"pcm")
            return subprocess.CompletedProcess(args, 0)

        with patch("app.audio.subprocess.run", side_effect=transcode):
            result = converter.get("example", "word.ogg", b"OggS...Speex", playback=True)
        self.assertEqual(result, (b"pcm", "audio/wav"))
        self.assertEqual(len(calls), 2)
        self.assertIn("pcm_s16le", calls[-1])
        self.assertNotIn("libmp3lame", calls[-1])

    def test_browser_pcm_matches_reference_decoder(self):
        converter = AudioConverter(self.cfg.data_dir)
        if not converter.available:
            self.skipTest("ffmpeg unavailable")

        def ffmpeg(data, *args):
            return subprocess.run([converter.ffmpeg, "-hide_banner", "-loglevel", "error", *args],
                                  input=data, capture_output=True, check=True, timeout=20).stdout

        if any(b"libspeex" not in ffmpeg(b"", option) for option in ("-encoders", "-decoders")):
            self.skipTest("requires ffmpeg with libspeex encoding and decoding")
        for rate in (8000, 16000, 32000):
            with self.subTest(rate=rate):
                pcm = b"".join(struct.pack("<h", round(16000 * math.sin(440 * math.tau * i / rate)))
                               for i in range(rate // 4))
                source = ffmpeg(pcm, "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                                "-c:a", "libspeex", "-f", "ogg", "pipe:1")
                reference = ffmpeg(source, "-c:a", "libspeex", "-i", "pipe:0", "-f", "s16le", "pipe:1")
                body, mime = converter.get("example", "word.spx", source, playback=True)
                self.assertEqual(mime, "audio/wav")
                self.assertTrue(reference)
                with wave.open(io.BytesIO(body), "rb") as wav:
                    self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, rate))
                    self.assertEqual(wav.readframes(wav.getnframes()), reference)

    def test_supported_formats_pass_through_even_without_ffmpeg(self):
        converter = AudioConverter(self.cfg.data_dir)
        converter.ffmpeg = None
        self.assertEqual(converter.get("id", "a.mp3", b"abc", playback=True), (b"abc", "audio/mpeg"))
        self.assertIsNone(converter.get("id", "word.spx", b"speex", playback=True))
        self.assertIsNone(converter.get("id", "word.mp3", b""))
