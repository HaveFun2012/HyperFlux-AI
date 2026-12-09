"""Video input: frames from Windows' own decoder, and the bridge route that serves them."""

import base64
import io
import json
import os
import sys
import threading
import wave
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from hyperflux.desktop import sound, video
from hyperflux.search.bridge import create_search_bridge


class DecoderResultTests(unittest.TestCase):
    def test_frames_become_data_urls_with_their_times(self):
        output = json.dumps({"duration": 9.0, "frames": [{"time": 1.1, "jpeg": "AAAA"}]})
        self.assertEqual(video.parse_result(output),
                         {"duration": 9.0, "frames": [{"time": 1.1, "image": "data:image/jpeg;base64,AAAA"}]})

    def test_failures_are_explained(self):
        for output in (json.dumps({"error": "The parameter is incorrect."}), json.dumps({"frames": []}), "garbage"):
            with self.assertRaises(OSError):
                video.parse_result(output)

    def test_only_video_names_are_accepted(self):
        self.assertTrue(video.is_video_name("Holiday.MP4"))
        self.assertFalse(video.is_video_name("script.ps1"))
        self.assertFalse(video.is_video_name(""))


class VideoRouteTests(unittest.TestCase):
    def setUp(self):
        self.server = create_search_bridge(None, port=0, log_token="tok")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/video/frames"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, query, body=b"x" * 200_000):
        return requests.post(self.base + query, data=body, timeout=10)

    def test_needs_the_desktop_token_and_a_video_name(self):
        self.assertEqual(self.post("?name=a.mp4").status_code, 403)
        self.assertEqual(self.post("?token=tok&name=a.exe").status_code, 415)

    def test_upload_reaches_the_decoder_and_is_deleted_afterwards(self):
        seen = {}

        def fake(path):
            seen["path"] = Path(path)
            seen["bytes"] = Path(path).read_bytes()
            return {"duration": 2.0, "frames": []}

        body = bytes(range(256)) * 9000  # larger than one read
        with patch("hyperflux.desktop.video.extract_frames", side_effect=fake):
            response = self.post("?token=tok&name=..%5C..%5Cclip.mp4", body)
        self.assertEqual(response.json(), {"duration": 2.0, "frames": []})
        self.assertEqual(seen["bytes"], body)
        self.assertTrue(seen["path"].name.startswith("hyperflux-video-"))  # not the name that was sent
        self.assertFalse(seen["path"].exists())

    def test_sound_is_added_only_when_asked_and_a_missing_track_is_not_an_error(self):
        frames = {"duration": 2.0, "frames": []}
        with patch("hyperflux.desktop.video.extract_frames", side_effect=lambda path: dict(frames)), \
                patch("hyperflux.desktop.sound.extract_sound", return_value={"sound": "data:audio/wav;base64,AA"}) as hear:
            self.assertNotIn("sound", self.post("?token=tok&name=a.mp4").json())
            self.assertEqual(self.post("?token=tok&name=a.mp4&sound=1").json()["sound"]["sound"], "data:audio/wav;base64,AA")
            self.assertEqual(hear.call_count, 1)
        with patch("hyperflux.desktop.video.extract_frames", side_effect=lambda path: dict(frames)), \
                patch("hyperflux.desktop.sound.extract_sound", side_effect=OSError("no codec")):
            self.assertIsNone(self.post("?token=tok&name=a.mp4&sound=1").json()["sound"])

    def test_unreadable_video_is_reported(self):
        with patch("hyperflux.desktop.video.extract_frames", side_effect=OSError("Windows could not read this video")):
            response = self.post("?token=tok&name=a.mp4")
        self.assertEqual(response.status_code, 502)
        self.assertIn("could not read", response.json()["error"])



class AudioRouteTests(unittest.TestCase):
    def setUp(self):
        self.server = create_search_bridge(None, port=0, log_token="tok")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/audio/read"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, query, body=b"x" * 50_000):
        return requests.post(self.base + query, data=body, timeout=10)

    def test_needs_the_desktop_token_and_an_audio_name(self):
        self.assertEqual(self.post("?name=a.mp3").status_code, 403)
        self.assertEqual(self.post("?token=tok&name=a.exe").status_code, 415)
        self.assertEqual(self.post("?token=tok&name=a.mp4").status_code, 415)  # videos go to /video/frames

    def test_upload_reaches_the_converter_and_is_deleted(self):
        seen = {}

        def fake(path):
            seen["path"] = Path(path)
            seen["bytes"] = Path(path).read_bytes()
            return {"sound": "data:audio/wav;base64,AA", "seconds": 3.0, "duration": 3.0, "cut": False}

        with patch("hyperflux.desktop.sound.extract_sound", side_effect=fake):
            response = self.post("?token=tok&name=..%5Ctalk.MP3", b"abc" * 1000)
        self.assertEqual(response.json()["seconds"], 3.0)
        self.assertEqual(seen["bytes"], b"abc" * 1000)
        self.assertTrue(seen["path"].name.startswith("hyperflux-audio-") and seen["path"].suffix == ".mp3")
        self.assertFalse(seen["path"].exists())

    def test_no_sound_and_unreadable_files_are_explained(self):
        with patch("hyperflux.desktop.sound.extract_sound", return_value=None):
            self.assertEqual(self.post("?token=tok&name=a.wav").status_code, 422)
        with patch("hyperflux.desktop.sound.extract_sound", side_effect=OSError("bad file")):
            self.assertEqual(self.post("?token=tok&name=a.wav").status_code, 502)


class SoundTests(unittest.TestCase):
    def test_names(self):
        self.assertTrue(sound.is_audio_name("Voice Memo.M4A"))
        self.assertFalse(sound.is_audio_name("clip.mp4"))

    def test_description_marks_a_cut_recording(self):
        info = sound.describe(b"RIFF", 120.0, 300.0, 120)
        self.assertTrue(info["cut"])
        self.assertTrue(info["sound"].startswith("data:audio/wav;base64,"))
        self.assertFalse(sound.describe(b"RIFF", 6.8, 6.8, 120)["cut"])
        self.assertEqual(sound.describe(b"RIFF", 6.8, None, 120)["duration"], 6.8)

    @unittest.skipUnless(sys.platform == "win32", "Windows' audio converter")
    def test_real_conversion_of_a_spoken_clip(self):
        import subprocess
        import tempfile
        folder = tempfile.mkdtemp()
        raw = os.path.join(folder, "spoken.wav")
        made = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                               "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                               f"$s.SetOutputToWaveFile('{raw}'); $s.Speak('Testing one two three.'); $s.Dispose()"],
                              capture_output=True, timeout=120)
        if made.returncode or not os.path.exists(raw):
            self.skipTest("Windows speech isn't available here")
        info = sound.extract_sound(raw, max_seconds=1)
        self.assertEqual(info["seconds"], 1.0)
        self.assertTrue(info["cut"])
        data = base64.b64decode(info["sound"].split(",", 1)[1])
        with wave.open(io.BytesIO(data)) as clip:
            self.assertEqual((clip.getframerate(), clip.getnchannels(), clip.getsampwidth()), (16000, 1, 2))


if __name__ == "__main__":
    unittest.main()
