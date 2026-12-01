"""What the agent hears: this computer's microphone, or a sound file played in as if it were one.

    stream = listen(device, mic_file=None, quasi=False, off=False)     # None when nothing was opened here; close it when done

The agent takes 16 kHz mono in 30 ms frames (device.hear). A robot gives its own microphone the same way.
"""

import threading
import time
import wave

import numpy as np

MIC_RATE, MIC_FRAME = 16000, 480  # what the agent's hearing takes: 16 kHz, here in 30 ms frames


def play_in(device, path):
    """A WAV said into the microphone, in real time: for a run with nobody there."""
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("Microphone WAV files must contain 16-bit PCM")
        rate = w.getframerate()
        sound = (
            np.frombuffer(w.readframes(w.getnframes()), "<i2")
            .astype(np.float32)
            .reshape(-1, w.getnchannels())
            .mean(axis=1)
            / 32768
        )
    sound = np.interp(
        np.arange(0, len(sound), rate / MIC_RATE), np.arange(len(sound)), sound
    ).astype(np.float32)
    start = time.monotonic()
    for i in range(0, len(sound), MIC_FRAME):
        time.sleep(max(0, start + i / MIC_RATE - time.monotonic()))
        device.hear(sound[i : i + MIC_FRAME])


def listen(device, mic_file=None, quasi=False, off=False):
    if mic_file:
        threading.Thread(target=play_in, args=(device, mic_file), daemon=True).start()
    elif quasi:
        print(
            "Quasi full duplex: the agent has the microphone and speaker, with its echo canceller. Talk over the robot to cut in.",
            flush=True,
        )
    elif not off:
        import sounddevice

        stream = sounddevice.InputStream(
            samplerate=MIC_RATE,
            channels=1,
            dtype="float32",
            blocksize=MIC_FRAME,
            callback=lambda data, frames, at, status: device.hear(data[:, 0].copy()),
        )
        stream.start()
        print("The microphone is on. It is shut while the robot speaks.", flush=True)
        return stream
    return None
