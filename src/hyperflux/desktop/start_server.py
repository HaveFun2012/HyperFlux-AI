"""Start the model server on its own, the way the desktop app starts it, for the terminal app.

    python -m hyperflux.desktop.start_server      (scripts\\Start_HyperFlux_Server.bat)

It uses the model chosen in the desktop app (the saved runtime settings), its vision file when
there is one (pictures and listening), and the speed settings from Settings > Model. The server
runs while this window stays open; closing the window or pressing Ctrl+C stops it.
"""

import subprocess
import sys
import time
from pathlib import Path

import requests

from hyperflux.desktop import performance
from hyperflux.desktop import runtime_assets as assets
from hyperflux.desktop.process_tree import descendant_pids, terminate_pid
from hyperflux.paths import KOBOLD_LOG_PATH, user_data_directory

PORT = 5001
MODEL_URL = f"http://127.0.0.1:{PORT}/api/v1/model"
READY_TIMEOUT = 600  # seconds; a large model on a slow disk can take minutes to load


def server_model():
    """The loaded model's name when a server already answers on the port, else None."""
    try:
        response = requests.get(MODEL_URL, timeout=3)
        response.raise_for_status()
        return str(response.json().get("result") or "a model")
    except (requests.RequestException, ValueError):
        return None


def server_command(config, settings=None, vram_mb=None):
    """[koboldcpp.exe, arguments...] exactly as the desktop app builds them."""
    model = config["model_path"]
    arguments = [config["kobold_path"], "--model", model, "--port", str(PORT), "--skiplaunch"]
    vision = assets.vision_file_for(model)
    if vision is not None:
        arguments += ["--mmproj", str(vision)]
    arguments += performance.launch_arguments(
        settings if settings is not None else performance.load_settings(),
        vision is not None,
        vram_mb,
        assets.recommended_temperature(model) is not None,
    )
    return arguments


def _stop(process):
    # koboldcpp.exe unpacks itself and runs a child process; stop both.
    for pid in descendant_pids(process.pid) + [process.pid]:
        terminate_pid(pid)


def main():
    running = server_model()
    if running:
        print(f"The model server is already running ({running}). You can use the terminal now.")
        return 0
    try:
        config = assets.load_config()
    except RuntimeError as error:
        print(f"Could not read HyperFlux's model settings: {error}")
        return 1
    if config is None:
        print("No model is set up yet. Open the HyperFlux desktop app once to choose or download one.")
        return 1
    for label, path in (("KoboldCpp", config["kobold_path"]), ("The model", config["model_path"])):
        if not Path(path).is_file():
            print(f"{label} was not found at {path}. Open the HyperFlux desktop app to set it up again.")
            return 1

    command = server_command(config, vram_mb=performance.gpu_memory_mb())
    print(f"Starting {Path(config['model_path']).name}"
          + (" with pictures and listening" if "--mmproj" in command else "") + " on port 5001...")
    KOBOLD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(KOBOLD_LOG_PATH, "wb") as log:
        process = subprocess.Popen(command, cwd=str(user_data_directory()), stdout=log,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            started = time.monotonic()
            while server_model() is None:
                if process.poll() is not None:
                    print(f"The model server stopped while loading. Details: {KOBOLD_LOG_PATH}")
                    return 1
                if time.monotonic() - started > READY_TIMEOUT:
                    print(f"The model server didn't answer within {READY_TIMEOUT // 60} minutes. "
                          f"Details: {KOBOLD_LOG_PATH}")
                    _stop(process)
                    return 1
                time.sleep(2)
            print(f"Ready in {time.monotonic() - started:.0f}s. Open Run_HyperFlux_Terminal.bat to chat.")
            print("Keep this window open while you use HyperFlux; close it or press Ctrl+C to stop the model.")
            process.wait()
            print(f"The model server stopped. Details: {KOBOLD_LOG_PATH}")
            return process.returncode or 0
        except KeyboardInterrupt:
            print("Stopping the model server...")
            _stop(process)
            return 0


if __name__ == "__main__":
    sys.exit(main())
