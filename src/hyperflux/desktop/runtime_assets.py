"""Runtime asset handling for the first-run setup: file checks, saved paths, downloads.

Kept free of Qt so it can be tested and reused without a GUI.
"""

import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import requests

from hyperflux.paths import user_data_directory

KOBOLD_RELEASE_API = "https://api.github.com/repos/LostRuins/koboldcpp/releases/latest"
APP_DATA = user_data_directory()
RUNTIME_CONFIG = APP_DATA / "runtime.json"

# Downloadable models, each pinned to one exact file: a fixed repository commit, size,
# and SHA-256, so the download can't silently change. (Checked against Hugging Face
# on 2026-11-03.) Bolt is pre-selected in setup; the reasons are in docs/recommended-model.md.
_GEMMA_LICENSE = {
    "credit": "Gemma 4 is made by Google and released",
    "license_name": "Apache License 2.0",
    "license_url": "https://ai.google.dev/gemma/docs/gemma_4_license",
}


def _pinned_gemma(size_name, commit, size, sha256, repo=None, filename=None, label=None, **details):
    repo = repo or f"lmstudio-community/gemma-4-{size_name}-it-GGUF"
    filename = filename or f"gemma-4-{size_name}-it-Q4_K_M.gguf"
    return {
        "label": label or f"Gemma 4 {size_name} (Q4_K_M)",
        "display_name": f"Gemma 4 {size_name}",
        "filename": filename,
        "url": f"https://huggingface.co/{repo}/resolve/{commit}/{filename}",
        "size": size,
        "sha256": sha256,
        "source_page": f"https://huggingface.co/{repo}",
        **_GEMMA_LICENSE,
        **details,
    }


GEMMA_MODELS = {
    # NVIDIA's further training of Gemma 4 E4B, so it uses the E4B picture and sound file. This exact file
    # was tested with HyperFlux's tools, pictures and recordings. (Checked against Hugging Face on 2026-12-22.)
    "bolt": {
        "label": "NVIDIA Nemotron 3.5 Bolt E4B (Unsloth Q3_K_XL)",
        "display_name": "NVIDIA Nemotron 3.5 Bolt E4B",
        "filename": "NVIDIA-Nemotron-3.5-Bolt-E4B-UD-Q3_K_XL.gguf",
        "url": "https://huggingface.co/unsloth/NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF/resolve/"
               "b738967d6da3441a7d1c71fcec15e49e32e16ecd/NVIDIA-Nemotron-3.5-Bolt-E4B-UD-Q3_K_XL.gguf",
        "size": 4_219_133_120,
        "sha256": "3f8032b9d2c18536c4ac51b97959a563cc27434de99823640c98147edc62ce9b",
        "source_page": "https://huggingface.co/unsloth/NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF",
        "credit": "Bolt is made by NVIDIA from Google's Gemma 4 (Apache License 2.0) and released",
        "license_name": "OpenMDW License 1.1",
        "license_url": "https://openmdw.ai/license/1-1/",
        "summary": "Recommended. Follows instructions best; with 8 GB of RAM it needs a 4 GB graphics card.",
        "min_ram_gb": 12,
        "family": "e4b",
    },
    # The smallest: for PCs with 8 GB of RAM and no graphics card of their own.
    "e2b": _pinned_gemma(
        "E2B", "eed445ccfb8aef2e279df1a97e133baf06e443b4", 3_427_880_384,
        "71e6e8cb64a76da1a734fb8f6ba389d2784950d9902f5e87244fca0a15190c94",
        summary="Lighter and faster. For 8 GB of RAM without a graphics card.",
        min_ram_gb=8,
    ),
    # Better at trick questions and real-world reasoning, but slower and heavier. This is
    # Unsloth's "dynamic" quantisation (the sensitive layers keep more precision); HyperFlux
    # answers with temperature 0.5 when it runs it. (Checked against Hugging Face on 2026-11-23.)
    "e4b": _pinned_gemma(
        "E4B", "bfc15c382204943c3a8fff0c750b94ae2364d7a3", 5_126_306_944,
        "3cf61de12daa015ee0f7b68e7b7c541405bf220e1e942bad8b47cab827d7df80",
        repo="unsloth/gemma-4-E4B-it-GGUF", filename="gemma-4-E4B-it-UD-Q4_K_XL.gguf",
        label="Gemma 4 E4B (Unsloth Q4_K_XL)",
        summary="Google's original. Larger and slower; best with 16 GB of RAM.",
        min_ram_gb=16,
        temperature=0.5,
    ),
}
DEFAULT_GEMMA = "bolt"
# The E4B file earlier versions downloaded (lmstudio Q4_K_M): still recognised, no longer offered.
LEGACY_GEMMA = {"gemma-4-e4b-it-q4_k_m.gguf": "e4b"}
LEGACY_GEMMA_SIZES = {5_335_291_936: "e4b"}
GEMMA_MODEL = GEMMA_MODELS[DEFAULT_GEMMA]


def _pinned_vision(size_name, commit, size, sha256):
    repo = f"lmstudio-community/gemma-4-{size_name}-it-GGUF"
    filename = f"mmproj-gemma-4-{size_name}-it-BF16.gguf"
    return {
        "label": f"Gemma 4 {size_name} vision",
        "filename": filename,
        "url": f"https://huggingface.co/{repo}/resolve/{commit}/{filename}",
        "size": size,
        "sha256": sha256,
        "source_page": f"https://huggingface.co/{repo}",
        **_GEMMA_LICENSE,
    }


# Image input: each Gemma 4 model needs its own vision projector ("mmproj") file,
# loaded by KoboldCpp with --mmproj. Same repository commits as the models above.
VISION_FILES = {
    "e2b": _pinned_vision("E2B", "eed445ccfb8aef2e279df1a97e133baf06e443b4", 986_833_248,
                          "04125f8e2a1135824e48064c32157356704e6681a9f3af669af321a3c70c39d7"),
    "e4b": _pinned_vision("E4B", "99210a71094c6aa8559f764e0cadedd7d89de94d", 991_551_840,
                          "bdfc4935857658dfdc8d1adebfa3897c2fec8b3323410f4f73ade36d6efa02be"),
}


def is_vision_file(path):
    """Vision projectors are GGUF files too, but never a chat model."""
    return Path(path).name.casefold().startswith("mmproj")


def model_family(model_path):
    """'e2b' or 'e4b' for a model built on Gemma 4 (by name, pinned size or header), else None."""
    if not model_path:
        return None
    path = Path(model_path)
    for key, info in GEMMA_MODELS.items():
        if path.name.casefold() == info["filename"].casefold():
            return info.get("family", key)
    if LEGACY_GEMMA.get(path.name.casefold()) in GEMMA_MODELS:
        return LEGACY_GEMMA[path.name.casefold()]
    try:
        size = path.stat().st_size
    except OSError:
        return None
    for key, info in GEMMA_MODELS.items():
        if size == info["size"]:
            return info.get("family", key)
    if LEGACY_GEMMA_SIZES.get(size) in GEMMA_MODELS:
        return LEGACY_GEMMA_SIZES[size]
    name = (gguf_model_name(path) or "") + " " + path.stem
    for key in VISION_FILES:
        if re.search(rf"(?<![a-z0-9]){key}(?![a-z0-9])", name, re.IGNORECASE):
            return key
    return None


def vision_download_path(family):
    return APP_DATA / "models" / VISION_FILES[family]["filename"]


def vision_file_for(model_path):
    """The vision file that matches this model, if it is on this PC (else None)."""
    family = model_family(model_path)
    if family is None:
        return None
    name = VISION_FILES[family]["filename"]
    for candidate in (vision_download_path(family), Path(model_path).parent / name):
        if candidate.is_file() and candidate.stat().st_size == VISION_FILES[family]["size"]:
            return candidate
    return None


def download_vision_file(model_path, progress, log, is_cancelled):
    """Download (or reuse) the vision file for this model; returns its path."""
    family = model_family(model_path)
    if family is None:
        raise OSError("Image input needs a Gemma 4 E2B or E4B model.")
    existing = vision_file_for(model_path)
    if existing is not None:
        return existing
    info = VISION_FILES[family]
    destination = vision_download_path(family)
    if destination.exists():
        destination.unlink()  # our own earlier file with the wrong size
    log(f"Downloading {info['label']} ({info['size'] / 1e9:.1f} GB) from Hugging Face...")
    download(info["url"], destination, info["size"], info["sha256"], progress, log, is_cancelled)
    return destination


def total_ram_gb():
    """This PC's installed memory in GB, or None if Windows doesn't say."""
    try:
        import ctypes

        class _MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                        ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong),
                        ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
                        ("available_extended", ctypes.c_ulonglong)]

        status = _MemoryStatus()
        status.length = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return status.total / 1024 ** 3
    except (AttributeError, OSError):
        return None


def is_gguf(path):
    try:
        with Path(path).open("rb") as source:
            return source.read(4) == b"GGUF"
    except OSError:
        return False


def is_windows_executable(path):
    try:
        with Path(path).open("rb") as source:
            dos_header = source.read(64)
            if len(dos_header) < 64 or dos_header[:2] != b"MZ":
                return False
            pe_offset = int.from_bytes(dos_header[60:64], "little")
            if not 64 <= pe_offset <= 16 * 1024 * 1024:
                return False
            source.seek(pe_offset)
            pe_header = source.read(6)
            return (
                pe_header[:4] == b"PE\0\0"
                and int.from_bytes(pe_header[4:6], "little") in {0x014C, 0x8664}
            )
    except OSError:
        return False


def find_file(filename, extra_paths=()):
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    program_files_x86 = Path(
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    )
    local_programs = Path(os.environ.get("LOCALAPPDATA", APP_DATA.parent)) / "Programs"
    candidates = [
        Path(sys.executable).resolve().parent / filename,
        APP_DATA / filename,
        Path.home() / "Downloads" / filename,
        Path.home() / "Documents" / filename,
        Path.home() / "Desktop" / filename,
        local_programs / "KoboldCpp" / filename,
        program_files / "KoboldCpp" / filename,
        program_files_x86 / "KoboldCpp" / filename,
        Path.cwd() / filename,
        *map(Path, extra_paths),
    ]
    return next((path for path in candidates if path.is_file()), None)


def find_gguf_models():
    directories = [
        APP_DATA / "models",
        Path.home() / "Downloads",
        Path.home() / "Documents",
        Path.home() / "Desktop",
        Path(sys.executable).resolve().parent,
        Path.cwd(),
    ]
    candidates = {}
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in directory.glob("*.gguf"):
            if path.is_file() and is_gguf(path) and not is_vision_file(path):
                candidates[str(path.resolve()).casefold()] = path.resolve()
    preferred_names = {"model.gguf": 0}
    return sorted(
        candidates.values(),
        key=lambda path: (
            preferred_names.get(path.name.casefold(), 2),
            str(path).casefold(),
        ),
    )


_GGUF_SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def gguf_model_name(path):
    """The model name stored in a GGUF file's header (e.g. "Gemma 4 E4B"), or None."""
    found = _gguf_general(path)
    name = found.get("general.basename") or found.get("general.name")
    if not name:
        return None
    # "Gemma-4-E4B-It" -> "Gemma 4 E4B"
    name = re.sub(r"[-_]+", " ", name).strip()
    name = re.sub(r"\s+(?:it|instruct|chat)$", "", name, flags=re.IGNORECASE)
    return name or None


def gguf_architecture(path):
    """What a model is built on ("gemma4", "qwen3"...), whatever its name says, or ''."""
    return _gguf_general(path).get("general.architecture", "")


def _gguf_general(path):
    """The general.* texts of a GGUF header; {} if the file can't be read.

    Reads only the first metadata entries; the general.* keys come before the
    large tokenizer tables, so this stops long before the model weights.
    """
    def read(source, fmt):
        size = struct.calcsize("<" + fmt)
        data = source.read(size)
        if len(data) != size:
            raise ValueError("truncated GGUF header")
        return struct.unpack("<" + fmt, data)[0]

    def skip(source, kind):
        if kind == 8:
            source.seek(read(source, "Q"), 1)
        elif kind == 9:
            inner, count = read(source, "I"), read(source, "Q")
            for _ in range(min(count, 1_000_000)):
                skip(source, inner)
        else:
            source.seek(struct.calcsize("<" + _GGUF_SCALARS[kind]), 1)

    found = {}
    try:
        with open(path, "rb") as source:
            if source.read(4) != b"GGUF":
                return {}
            read(source, "I")  # version
            read(source, "Q")  # tensor count
            for _ in range(min(read(source, "Q"), 64)):
                key_length = read(source, "Q")
                if key_length > 256:
                    break
                key = source.read(key_length).decode("utf-8", "replace")
                kind = read(source, "I")
                if not key.startswith("general."):
                    break  # past the general.* block
                if kind == 8 and key in ("general.architecture", "general.basename", "general.name"):
                    length = read(source, "Q")
                    if length > 256:
                        break
                    found[key] = source.read(length).decode("utf-8", "replace")
                elif kind in _GGUF_SCALARS or kind in (8, 9):
                    skip(source, kind)
                else:
                    break
    except (OSError, ValueError, KeyError, struct.error):
        return {}
    return found


def recommended_temperature(model_path):
    """The temperature HyperFlux uses with a model it was tuned for (the pinned Unsloth dynamic
    E4B), or None. Found by file name, or by exact size when the file was renamed."""
    path = Path(model_path)
    for info in GEMMA_MODELS.values():
        if "temperature" not in info:
            continue
        try:
            if path.name.casefold() == info["filename"].casefold() or path.stat().st_size == info["size"]:
                return info["temperature"]
        except OSError:
            continue
    return None


def describe_local_models(active_path):
    """The GGUF models this PC has, for the model picker: the active one first-class,
    friendly names for the downloadable Gemma files, file names for the rest."""
    # Recognised by file name, or by exact size when renamed (e.g. model.gguf).
    def display(info):
        return info.get("display_name") or info["label"].replace(" (Q4_K_M)", "")

    known = {info["filename"].casefold(): display(info) for info in GEMMA_MODELS.values()}
    known_sizes = {info["size"]: display(info) for info in GEMMA_MODELS.values()}
    # Files earlier versions downloaded: still named properly (only when that model is still listed).
    known.update({name: display(GEMMA_MODELS[key]) for name, key in LEGACY_GEMMA.items() if key in GEMMA_MODELS})
    known_sizes.update({size: display(GEMMA_MODELS[key]) for size, key in LEGACY_GEMMA_SIZES.items()
                        if key in GEMMA_MODELS})
    paths = {}
    for path in [Path(active_path)] if active_path else []:
        if path.is_file():
            paths[str(path.resolve()).casefold()] = path.resolve()
    for path in find_gguf_models():
        paths.setdefault(str(path).casefold(), path)
    # Models kept next to the current one (e.g. a second model in the same folder).
    if active_path and Path(active_path).parent.is_dir():
        for path in Path(active_path).parent.glob("*.gguf"):
            if path.is_file() and is_gguf(path) and not is_vision_file(path):
                paths.setdefault(str(path.resolve()).casefold(), path.resolve())
    active_key = str(Path(active_path).resolve()).casefold() if active_path else ""
    models = []
    for key, path in paths.items():
        try:
            size = path.stat().st_size
        except OSError:
            continue
        entry = {
            "path": str(path),
            "name": (known.get(path.name.casefold()) or known_sizes.get(size)
                     or gguf_model_name(path) or path.stem),
            "file": path.name,
            "size_gb": round(size / 1e9, 1),
            "active": key == active_key,
            "architecture": gguf_architecture(path),
        }
        temperature = recommended_temperature(path)
        if temperature is not None:
            entry["temperature"] = temperature  # HyperFlux's own setting for this exact model
        models.append(entry)
    models.sort(key=lambda model: (not model["active"], model["name"].casefold()))
    return models


def load_config():
    try:
        config = json.loads(RUNTIME_CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not read saved runtime settings: {error}") from error
    if not isinstance(config, dict):
        raise RuntimeError("Saved runtime settings are not a JSON object.")
    model_value = config.get("model_path")
    kobold_value = config.get("kobold_path")
    if not isinstance(model_value, str) or not isinstance(kobold_value, str):
        raise RuntimeError("Saved runtime settings contain invalid asset paths.")
    model_path = Path(model_value)
    kobold_path = Path(kobold_value)
    if not is_gguf(model_path):
        return None
    if not is_windows_executable(kobold_path):
        return None
    return {"model_path": str(model_path), "kobold_path": str(kobold_path)}


def save_config(model_path, kobold_path):
    APP_DATA.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        # Callers may pass str or Path (the setup wizard passes str).
        {
            "model_path": str(Path(model_path).resolve()),
            "kobold_path": str(Path(kobold_path).resolve()),
        },
        indent=2,
    )
    handle, temporary_path = tempfile.mkstemp(
        prefix="runtime-", suffix=".tmp", dir=APP_DATA
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        os.replace(temporary_path, RUNTIME_CONFIG)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def download(
    url, destination, expected_size, expected_hash, progress, log, is_cancelled,
    request_headers=None,
):
    destination.parent.mkdir(parents=True, exist_ok=True)
    free_bytes = shutil.disk_usage(destination.parent).free
    if free_bytes < expected_size + 64 * 1024 * 1024:
        raise OSError(
            f"Not enough free disk space for {destination.name}; "
            f"at least {expected_size + 64 * 1024 * 1024:,} bytes are required."
        )

    partial = destination.with_suffix(destination.suffix + ".part")
    if destination.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing asset {destination}; choose or remove it explicitly."
        )
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > expected_size:
        partial.unlink()
        offset = 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    headers.update(request_headers or {})
    response = requests.get(url, headers=headers, stream=True, timeout=(20, 90))
    try:
        response.raise_for_status()
        resume = offset > 0 and response.status_code == 206
        if resume and not response.headers.get("Content-Range", "").startswith(
            f"bytes {offset}-"
        ):
            response.close()
            partial.unlink(missing_ok=True)
            raise OSError("Download server returned an invalid range for resume.")
        if offset and not resume:
            offset = 0
            log("Server does not support resuming; restarting this asset download.")
        total = expected_size
        received = offset
        digest = hashlib.sha256()
        if resume:
            with partial.open("rb") as existing:
                for chunk in iter(lambda: existing.read(1024 * 1024), b""):
                    digest.update(chunk)
        mode = "ab" if resume else "wb"
        with partial.open(mode) as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if is_cancelled():
                    raise InterruptedError("Setup cancelled; the partial download is available for retry.")
                if not chunk:
                    continue
                output.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                progress(min(100, received * 100 // total))
        if received != expected_size:
            raise OSError(
                f"Downloaded size mismatch for {destination.name}: "
                f"expected {expected_size:,} bytes, received {received:,}."
            )
        if expected_hash and digest.hexdigest().lower() != expected_hash.lower():
            partial.unlink(missing_ok=True)
            raise OSError(f"SHA-256 verification failed for {destination.name}.")
        os.replace(partial, destination)
    finally:
        response.close()




def sha256_of(path, is_cancelled=lambda: False):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            if is_cancelled():
                raise InterruptedError("Setup cancelled.")
            digest.update(chunk)
    return digest.hexdigest()


def _gemma(model_key):
    if model_key is None:
        return GEMMA_MODEL  # looked up at call time so tests can replace it
    if model_key not in GEMMA_MODELS:
        raise ValueError(f"Unknown model choice: {model_key!r}")
    return GEMMA_MODELS[model_key]


def model_download_path(model_key=None):
    """Where a downloadable model is saved (outside the install folder, per user)."""
    return APP_DATA / "models" / _gemma(model_key)["filename"]


def download_gemma_model(progress, log, is_cancelled, model_key=None):
    """Download a pinned model (the recommended one unless model_key says otherwise), or reuse a
    verified copy; returns its path.

    The file must match the pinned size and SHA-256. An unfinished download resumes
    from its .part file; an unexpected file at the destination is never overwritten.
    """
    model = _gemma(model_key)
    destination = model_download_path(model_key)
    if destination.exists():
        log("Checking the model that was downloaded earlier...")
        if destination.stat().st_size == model["size"] and sha256_of(destination, is_cancelled) == model["sha256"]:
            log("Reusing the verified model already on this PC.")
            return destination
        raise OSError(
            f"{destination} exists but is not the expected model. "
            "Move or delete it, then retry."
        )
    log(f"Downloading {model['label']} ({model['size'] / 1e9:.1f} GB) from Hugging Face. "
        "This can take a while; you can cancel and resume later.")
    download(model["url"], destination, model["size"], model["sha256"], progress, log, is_cancelled)
    log("Model downloaded and verified (SHA-256 matches).")
    return destination
