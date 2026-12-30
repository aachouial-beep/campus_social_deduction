import math
import os
import random
import struct
import wave

SR = 44100
MSR = 22050
RNG = random.Random(42)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if os.path.basename(BASE_DIR).lower() == "client":
    BASE_DIR = os.path.dirname(BASE_DIR)

SFX_DIR = os.path.join(BASE_DIR, "assets", "audio", "sfx")
MUSIC_DIR = os.path.join(BASE_DIR, "assets", "audio", "music")


def save_wav(path, samples, sr=SR):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    buf = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, s))
        buf += struct.pack("<h", int(v * 32767))
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def env_ad(i, n, attack=0.01, decay=1.0):
    t = i / max(1, n - 1)
    if t < attack and attack > 0:
        return t / attack
    rem = (1.0 - t) / max(1e-6, 1.0 - attack)
    return max(0.0, rem) ** decay


def tone(freq, dur, vol=0.5, wave_type="sine", decay=1.5, attack=0.01, sr=SR):
    n = max(1, int(dur * sr))
    out = []
    for i in range(n):
        t = i / sr
        ph = 2.0 * math.pi * freq * t
        if wave_type == "sine":
            s = math.sin(ph)
        elif wave_type == "tri":
            s = (2.0 / math.pi) * math.asin(math.sin(ph))
        elif wave_type == "sq":
            s = 0.65 if math.sin(ph) >= 0 else -0.65
        else:
            s = math.sin(ph) + 0.35 * math.sin(2.0 * ph)
        out.append(s * vol * env_ad(i, n, attack, decay))
    return out


def sweep(f0, f1, dur, vol=0.5, decay=1.2, attack=0.01, wave_type="sine", sr=SR):
    n = max(1, int(dur * sr))
    ph = 0.0
    out = []
    for i in range(n):
        u = i / max(1, n - 1)
        f = f0 + (f1 - f0) * u
        ph += 2.0 * math.pi * f / sr
        if wave_type == "tri":
            s = (2.0 / math.pi) * math.asin(math.sin(ph))
        elif wave_type == "sq":
            s = 0.6 if math.sin(ph) >= 0 else -0.6
        else:
            s = math.sin(ph)
        out.append(s * vol * env_ad(i, n, attack, decay))
    return out


def filtered_noise(dur, vol=0.4, alpha=0.2, decay=2.0, attack=0.01, sr=SR):
    n = max(1, int(dur * sr))
    y = 0.0
    out = []
    for i in range(n):
        x = RNG.uniform(-1.0, 1.0)
        y += alpha * (x - y)
        out.append(y * vol * env_ad(i, n, attack, decay))
    return out


def concat(*parts, gap_s=0.0, sr=SR):
    gap = [0.0] * int(gap_s * sr)
    out = []
    for idx, p in enumerate(parts):
        if idx > 0 and gap:
            out.extend(gap)
        out.extend(p)
    return out


def mix(*parts):
    m = max((len(p) for p in parts), default=0)
    out = [0.0] * m
    for p in parts:
        for i, v in enumerate(p):
            out[i] += v
    return out


def make_loop_pad(chords, chord_dur=4.0, vol=0.14, sr=MSR, pulse_hz=0.0):
    total_dur = len(chords) * chord_dur
    total_n = int(total_dur * sr)
    out = [0.0] * total_n
    seg_n = int(chord_dur * sr)
    fade_n = int(0.45 * sr)
    for ci, chord in enumerate(chords):
        qfreqs = [round(f * total_dur) / total_dur for f in chord]
        start = ci * seg_n
        for i in range(seg_n):
            idx = start + i
            t = idx / sr
            win = 1.0
            if i < fade_n:
                win = i / fade_n
            elif i > seg_n - fade_n:
                win = (seg_n - i) / fade_n
            s = sum(math.sin(2.0 * math.pi * f * t) for f in qfreqs) / max(1, len(qfreqs))
            if pulse_hz > 0:
                pf = round(pulse_hz * total_dur) / total_dur
                s *= 0.8 + 0.2 * math.sin(2.0 * math.pi * pf * t)
            out[idx] += s * vol * win
    return out


def generate_all():
    sfx = {
        "step": mix(
            filtered_noise(0.08, vol=0.45, alpha=0.12, decay=2.8, attack=0.02),
            sweep(130, 65, 0.07, vol=0.22, decay=2.5),
        ),
        "kill": mix(
            sweep(190, 42, 0.28, vol=0.85, decay=1.8, attack=0.005, wave_type="tri"),
            filtered_noise(0.16, vol=0.55, alpha=0.35, decay=2.4, attack=0.005),
        ),
        "flash": mix(
            filtered_noise(0.10, vol=0.65, alpha=0.55, decay=3.2, attack=0.002),
            sweep(2800, 1200, 0.35, vol=0.25, decay=2.2, attack=0.01),
        ),
        "report": concat(
            mix(tone(440, 0.16, 0.45, "tri", 1.2), tone(554.37, 0.16, 0.35, "sine", 1.2)),
            mix(tone(392, 0.28, 0.50, "tri", 1.4), tone(587.33, 0.28, 0.35, "sine", 1.4)),
            gap_s=0.04,
        ),
        "sabotage": concat(
            sweep(520, 780, 0.20, 0.42, 1.0, wave_type="tri"),
            sweep(780, 480, 0.20, 0.42, 1.0, wave_type="tri"),
            sweep(520, 820, 0.22, 0.42, 1.2, wave_type="tri"),
        ),
        "sabotage_fixed": concat(
            sweep(300, 660, 0.16, 0.38, 1.2),
            mix(tone(660, 0.24, 0.35, "tri", 1.8), tone(880, 0.24, 0.28, "sine", 1.8)),
        ),
        "alarm_tick": tone(980, 0.08, 0.45, "sq", 2.8, attack=0.003),
        "task_open": concat(tone(420, 0.07, 0.32, "sine", 1.6), tone(560, 0.09, 0.32, "sine", 1.8), gap_s=0.02),
        "task_close": sweep(420, 260, 0.10, 0.28, 2.0),
        "task_ok": concat(
            tone(523.25, 0.09, 0.40, "tri", 1.6),
            tone(659.25, 0.09, 0.40, "tri", 1.6),
            tone(783.99, 0.22, 0.46, "tri", 2.0),
            gap_s=0.02,
        ),
        "task_fail": concat(
            tone(220, 0.14, 0.42, "sq", 1.4),
            tone(175, 0.24, 0.45, "sq", 1.8),
            gap_s=0.03,
        ),
        "mixer_slide": sweep(360, 620, 0.055, 0.25, 2.2),
        "printer_print": concat(
            filtered_noise(0.06, 0.35, 0.40, 1.5),
            filtered_noise(0.06, 0.30, 0.35, 1.5),
            filtered_noise(0.08, 0.38, 0.45, 2.0),
            gap_s=0.03,
        ),
        "projector_click": mix(
            tone(1200, 0.035, 0.35, "tri", 3.5, attack=0.002),
            filtered_noise(0.04, 0.25, 0.50, 3.0, attack=0.002),
        ),
        "wire_connect": mix(
            sweep(520, 1080, 0.09, 0.35, 2.2),
            filtered_noise(0.05, 0.30, 0.65, 3.0, attack=0.002),
        ),
        "ui_click": tone(760, 0.045, 0.32, "tri", 3.2, attack=0.002),
        "lobby_join": concat(tone(494, 0.07, 0.35, "sine", 1.8), tone(740, 0.13, 0.38, "sine", 2.0), gap_s=0.02),
        "role_reveal": mix(
            sweep(220, 330, 0.65, 0.35, 1.1, attack=0.12),
            sweep(330, 440, 0.65, 0.28, 1.2, attack=0.15),
            tone(659.25, 0.65, 0.22, "tri", 1.4, attack=0.18),
        ),
        "portal": sweep(260, 740, 0.22, 0.32, 1.6, attack=0.03),
        "phone_alert": concat(
            tone(1046.5, 0.08, 0.32, "sine", 2.2),
            tone(1318.5, 0.14, 0.36, "sine", 2.2),
            gap_s=0.04,
        ),
        "chat_msg": tone(880, 0.07, 0.25, "sine", 2.8, attack=0.004),
        "vote_cast": mix(
            sweep(420, 260, 0.06, 0.36, 2.4),
            tone(620, 0.05, 0.22, "tri", 3.0),
        ),
        "eject": mix(
            sweep(320, 82, 0.65, 0.55, 1.5, attack=0.01, wave_type="tri"),
            filtered_noise(0.55, 0.32, 0.14, 1.8, attack=0.05),
        ),
        "win": concat(
            tone(523.25, 0.11, 0.42, "tri", 1.5),
            tone(659.25, 0.11, 0.42, "tri", 1.5),
            tone(783.99, 0.11, 0.42, "tri", 1.5),
            mix(tone(1046.5, 0.42, 0.48, "tri", 1.8), tone(523.25, 0.42, 0.26, "sine", 1.6)),
            gap_s=0.025,
        ),
        "lose": concat(
            tone(392.00, 0.18, 0.40, "tri", 1.4),
            tone(349.23, 0.18, 0.40, "tri", 1.4),
            tone(311.13, 0.22, 0.40, "tri", 1.4),
            tone(261.63, 0.48, 0.44, "tri", 1.8),
            gap_s=0.03,
        ),
        "ghost": mix(
            sweep(600, 920, 0.32, 0.24, 1.4, attack=0.05),
            sweep(880, 620, 0.36, 0.18, 1.6, attack=0.08),
        ),
        "map_toggle": filtered_noise(0.11, 0.30, 0.28, 2.2, attack=0.01),
    }

    for name, data in sfx.items():
        save_wav(os.path.join(SFX_DIR, f"{name}.wav"), data, sr=SR)

    menu_chords = [
        (220.00, 261.63, 329.63),
        (174.61, 220.00, 261.63),
        (196.00, 246.94, 293.66),
        (164.81, 196.00, 246.94),
    ]
    game_chords = [
        (146.83, 220.00, 261.63),
        (130.81, 196.00, 246.94),
        (110.00, 164.81, 220.00),
        (123.47, 174.61, 220.00),
    ]
    save_wav(os.path.join(MUSIC_DIR, "menu.wav"), make_loop_pad(menu_chords, 4.0, vol=0.14), sr=MSR)
    save_wav(os.path.join(MUSIC_DIR, "game.wav"), make_loop_pad(game_chords, 4.0, vol=0.12, pulse_hz=1.5), sr=MSR)

    print(f"OK: {len(sfx)} SFX + 2 musiques generes dans {os.path.join(BASE_DIR, 'assets', 'audio')}")


if __name__ == "__main__":
    generate_all()