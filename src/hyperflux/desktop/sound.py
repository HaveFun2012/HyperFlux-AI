"""The sound of an audio file or a video, for Apex 2 (Gemma 4's built-in audio reader).

Gemma 4's vision file also holds an audio encoder that listens to 16 kHz mono sound. Windows'
own converter (Windows.Media.Transcoding) turns MP3, M4A, WAV, WMA, FLAC or a video's sound track
into exactly that, so there is nothing to install. Long recordings are cut: sound costs about 25
tokens a second, so two minutes is about 3,000 tokens of the conversation memory.

Measured with Gemma 4 E4B on a GTX 1050 4 GB (2026-12-09): a 6-second clip was written down word
for word in 13 s; a 114-second recording was understood in 51 s.
"""

import base64
import json
import os
import subprocess
import tempfile
import wave
from pathlib import Path

AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".aac", ".wma", ".flac")
MAX_AUDIO_BYTES = 100 * 1024 * 1024
MAX_SECONDS = 120
TOKENS_PER_SECOND = 25
TIMEOUT_SECONDS = 180

# Prints one JSON object: {"duration": seconds} once the sound is in -Out, or {"error": ..., "nosound": bool}.
_SCRIPT = r"""
param([string]$Path, [string]$Out, [double]$MaxSeconds)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
foreach ($type in 'Windows.Storage.StorageFile, Windows.Storage', 'Windows.Storage.StorageFolder, Windows.Storage',
    'Windows.Storage.FileProperties.MusicProperties, Windows.Storage', 'Windows.Storage.FileProperties.VideoProperties, Windows.Storage',
    'Windows.Media.Transcoding.MediaTranscoder, Windows.Media.Transcoding',
    'Windows.Media.Transcoding.PrepareTranscodeResult, Windows.Media.Transcoding',
    'Windows.Media.MediaProperties.MediaEncodingProfile, Windows.Media.MediaProperties',
    'Windows.Media.MediaProperties.AudioEncodingProperties, Windows.Media.MediaProperties') {
    $parts = $type.Split(',')
    $null = Invoke-Expression ('[' + $parts[0] + ', ' + $parts[1].Trim() + ', ContentType = WindowsRuntime]')
}
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$asTask = ($methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$asTaskProgress = ($methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncActionWithProgress`1' })[0]
function Await($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $null = $task.Wait(-1)
    $task.Result
}
try {
    $source = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
    $duration = (Await ($source.Properties.GetMusicPropertiesAsync()) ([Windows.Storage.FileProperties.MusicProperties])).Duration.TotalSeconds
    if ($duration -le 0) {
        $duration = (Await ($source.Properties.GetVideoPropertiesAsync()) ([Windows.Storage.FileProperties.VideoProperties])).Duration.TotalSeconds
    }
    $folder = Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync((Split-Path $Out))) ([Windows.Storage.StorageFolder])
    $target = Await ($folder.CreateFileAsync((Split-Path $Out -Leaf), [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])
    $profile = [Windows.Media.MediaProperties.MediaEncodingProfile]::CreateWav([Windows.Media.MediaProperties.AudioEncodingQuality]::Low)
    $profile.Audio = [Windows.Media.MediaProperties.AudioEncodingProperties]::CreatePcm(16000, 1, 16)
    $profile.Video = $null  # sound only, also from a video
    $transcoder = New-Object Windows.Media.Transcoding.MediaTranscoder
    $transcoder.TrimStopTime = [TimeSpan]::FromSeconds($MaxSeconds)
    $prepared = Await ($transcoder.PrepareFileTranscodeAsync($source, $target, $profile)) ([Windows.Media.Transcoding.PrepareTranscodeResult])
    if (-not $prepared.CanTranscode) {
        @{ error = [string]$prepared.FailureReason; nosound = $true } | ConvertTo-Json -Compress
        exit 0
    }
    $task = $asTaskProgress.MakeGenericMethod([double]).Invoke($null, @($prepared.TranscodeAsync()))
    $null = $task.Wait(-1)
    @{ duration = [Math]::Round($duration, 1) } | ConvertTo-Json -Compress
} catch {
    @{ error = [string]$_.Exception.GetBaseException().Message; nosound = $false } | ConvertTo-Json -Compress
}
"""


def is_audio_name(name):
    return Path(str(name or "")).suffix.lower() in AUDIO_SUFFIXES


def wav_seconds(path):
    with wave.open(str(path), "rb") as sound:
        return sound.getnframes() / float(sound.getframerate() or 1)


def describe(wav_bytes, used_seconds, full_seconds, max_seconds):
    """What the page gets: the sound as a data URL and how much of the recording it is."""
    full = max(full_seconds or 0, used_seconds)
    return {
        "sound": "data:audio/wav;base64," + base64.b64encode(wav_bytes).decode("ascii"),
        "seconds": round(used_seconds, 1),
        "duration": round(full, 1),
        "cut": full > max_seconds + 0.5,
    }


def extract_sound(path, max_seconds=MAX_SECONDS):
    """The first `max_seconds` of the sound in the audio or video file at `path`, or None when it has
    no sound. Raises OSError when Windows can't read the file."""
    script = Path(tempfile.gettempdir()) / "hyperflux-sound.ps1"
    script.write_text(_SCRIPT, encoding="utf-8-sig")  # PowerShell 5.1 wants a BOM for UTF-8
    handle, out = tempfile.mkstemp(suffix=".wav", prefix="hyperflux-sound-")  # one extension: a second one fails
    os.close(handle)
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        completed = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
             "-Path", str(Path(path).resolve()), "-Out", out, "-MaxSeconds", str(max_seconds)],
            capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            data = json.loads("".join(c for c in completed.stdout.strip() if c >= " ") or "{}")
        except json.JSONDecodeError as error:
            raise OSError("Windows' audio converter returned something unreadable.") from error
        if data.get("nosound"):
            return None
        if data.get("error") or not data:
            raise OSError("Windows could not read the sound in this file (" +
                          str(data.get("error") or completed.stderr or "no answer").strip()[:200] + ").")
        wav_bytes = Path(out).read_bytes()
        used = wav_seconds(out)
        if used < 0.2:
            return None
        return describe(wav_bytes, used, data.get("duration"), max_seconds)
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass
