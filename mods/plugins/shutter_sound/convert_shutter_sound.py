#!/usr/bin/env python3
"""Convert audio to headerless 48 kHz s16le stereo PCM for /LUMIX/SHUTTER/."""
import argparse
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import wave

RATE = 48000
MAX_FRAMES = 16384


def wav_samples(path):
    """Decode just the required prefix of a PCM WAV, including one overflow frame."""
    with wave.open(str(path), "rb") as wav:
        channels, width, rate, total = wav.getparams()[:4]
        if width not in (1, 2, 3, 4) or not channels or not rate:
            raise ValueError("Unsupported WAV sample layout")
        stride = channels * width
        count = min(total, math.ceil((MAX_FRAMES + 1) * rate / RATE) + 1)
        raw = wav.readframes(count)
        if len(raw) != count * stride:
            raise ValueError("Truncated WAV data")
        mono = []
        for frame in range(0, len(raw), stride):
            value = 0
            for pos in range(frame, frame + stride, width):
                sample = int.from_bytes(raw[pos:pos+width], "little", signed=width > 1)
                value += sample - 128 if width == 1 else sample
            mono.append(value * 2 ** (16 - width * 8) / channels)
        frames = min(MAX_FRAMES + 1, (total * RATE + rate - 1) // rate)
        for i in range(frames):
            index, remainder = divmod(i * rate, RATE)
            left = mono[index]
            right = mono[min(index + 1, len(mono) - 1)]
            yield left + (right - left) * remainder / RATE


def decode(path):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        args = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", str(path.resolve()),
                "-map", "0:a:0", "-ac", "1", "-af",
                f"aresample={RATE},atrim=end_sample={MAX_FRAMES + 1}",
                "-ar", str(RATE), "-f", "f32le", "pipe:1"]
        raw = subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout
        return [v * 32768 for (v,) in struct.iter_unpack("<f", raw)]
    if path.suffix.lower() in (".wav", ".wave"):
        try:
            return list(wav_samples(path))
        except wave.Error:
            pass
    raise ValueError("Install ffmpeg for compressed audio or supply a PCM WAV")


def convert(source, output, trim=False, gain_db=-3.0):
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise ValueError("Choose an output different from the input")
    if not math.isfinite(gain_db) or not -96 <= gain_db <= 0:
        raise ValueError("Gain must be between -96 and 0 dB")
    samples = decode(source)
    if not samples:
        raise ValueError("No audio frames")
    if len(samples) > MAX_FRAMES and not trim:
        raise ValueError("Clip exceeds 16384 frames (341.33 ms). Use --trim to keep the start.")
    gain = 10 ** (gain_db / 20)
    pcm = bytearray()
    for value in samples[:MAX_FRAMES]:
        scaled = round(value * gain)
        if not -32768 <= scaled <= 32767:
            raise ValueError("Output would clip. Lower --gain-db.")
        pcm.extend(struct.pack("<hh", scaled, scaled))
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
            name = Path(tmp.name)
            tmp.write(pcm)
        os.replace(name, output)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)
    return len(pcm)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", nargs="?", type=Path, default=Path("SHUTTER.RAW"),
                        help="output RAW path (default SHUTTER.RAW). Use an 8.3 filename on the SD card.")
    parser.add_argument("--trim", action="store_true", help="keep the first 341.33 ms of long clips")
    parser.add_argument("--gain-db", type=float, default=-3.0)
    args = parser.parse_args()
    try:
        size = convert(args.source, args.output, args.trim, args.gain_db)
    except (OSError, ValueError, EOFError, wave.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"{args.output}  {size} bytes  {size * 1000 / (RATE * 4):.2f} ms")


if __name__ == "__main__":
    main()
