"""The standalone server launcher starts the same model, the same way, as the desktop app."""

import unittest
from unittest.mock import patch

from hyperflux.desktop import start_server


class StartServerTests(unittest.TestCase):
    config = {"model_path": r"C:\HF\gemma-4-E4B-it-UD-Q4_K_XL.gguf", "kobold_path": r"C:\HF\koboldcpp.exe"}

    def test_command_matches_the_desktop_app(self):
        settings = {"pictures": "auto", "context": 8096, "layers": "speed"}
        with patch.object(start_server.assets, "vision_file_for", return_value=r"C:\HF\mmproj-gemma-4-E4B-it-BF16.gguf"), \
                patch.object(start_server.assets, "recommended_temperature", return_value=0.5):
            command = start_server.server_command(self.config, settings, vram_mb=4096)
        self.assertEqual(command[:6], [self.config["kobold_path"], "--model", self.config["model_path"],
                                       "--port", "5001", "--skiplaunch"])
        self.assertIn("--mmproj", command)
        self.assertIn("--mmprojcpu", command)  # 4 GB card: the vision file stays on the processor
        self.assertEqual(command[command.index("--contextsize") + 1], "8096")
        self.assertIn("--gpulayers", command)

    def test_no_vision_file_means_no_mmproj(self):
        with patch.object(start_server.assets, "vision_file_for", return_value=None), \
                patch.object(start_server.assets, "recommended_temperature", return_value=None):
            command = start_server.server_command(self.config, {"pictures": "auto", "context": None, "layers": "auto"})
        self.assertNotIn("--mmproj", command)
        self.assertNotIn("--gpulayers", command)

    def test_does_nothing_when_a_server_already_runs(self):
        with patch.object(start_server, "server_model", return_value="gemma"), \
                patch.object(start_server.subprocess, "Popen") as popen:
            self.assertEqual(start_server.main(), 0)
        popen.assert_not_called()

    def test_explains_when_nothing_is_set_up(self):
        with patch.object(start_server, "server_model", return_value=None), \
                patch.object(start_server.assets, "load_config", return_value=None), \
                patch.object(start_server.subprocess, "Popen") as popen:
            self.assertEqual(start_server.main(), 1)
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
