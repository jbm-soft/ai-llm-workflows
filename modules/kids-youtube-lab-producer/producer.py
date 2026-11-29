"""Local kids video producer — real motion animation (not still slideshows)."""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..config import OUTPUT_DIR

FPS = 24
PALETTES = [
    {"bg": (8, 22, 48), "a": (61, 255, 181), "b": (255, 107, 74), "c": (255, 229, 102), "d": (110, 200, 255)},
    {"bg": (28, 12, 42), "a": (255, 180, 70), "b": (120, 255, 210), "c": (255, 120, 160), "d": (160, 200, 255)},
    {"bg": (10, 36, 32), "a": (255, 220, 90), "b": (80, 220, 255), "c": (255, 120, 80), "d": (180, 255, 170)},
]


def _font(size: int):
    for name in (
        "C:/Windows/Fonts/malgunbd.ttf",
        "C:/Windows/Fonts/malgun.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        p = Path(name)
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def build_script_from_insights(
    title: str,
    format_type: str,
    style_notes: str,
    channel_summaries: list[str],
) -> str:
    insights = " ".join(channel_summaries[:2]) if channel_summaries else "밝은 색감과 반복 훅을 사용합니다."
    if format_type == "short":
        return textwrap.dedent(
            f"""
            안녕! 오늘은 {title} 시간이야!
            하나, 둘, 셋! 함께 따라해 볼까?
            {style_notes or '색깔과 숫자를 재미있게 배워보자!'}
            와! 정말 잘했어! 또 만나자!
            """
        ).strip()
    return textwrap.dedent(
        f"""
        안녕하세요 친구들! 오늘은 {title}를 함께 배워볼 거예요.
        벤치마크 인사이트: {insights[:180]}
        먼저 천천히 따라오고, 그다음 크게 소리 내어 말해봐요.
        {style_notes or '밝고 친절한 톤으로, 반복해서 익혀볼까요?'}
        오늘도 멋진 하루 보내요. 구독과 좋아요도 잊지 마세요!
        """
    ).strip()


async def synthesize_voice(text: str, out_path: Path) -> None:
    try:
        import edge_tts

        communicate = edge_tts.Communicate(text, voice="ko-KR-SunHiNeural", rate="+8%")
        await communicate.save(str(out_path))
    except Exception:
        duration = max(6, min(45, len(text.split()) // 2))
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=44100:cl=stereo",
                "-t",
                str(duration),
                str(out_path),
            ],
            check=True,
            capture_output=True,
        )


def _probe_duration(path: Path) -> float:
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(json.loads(probe.stdout)["format"]["duration"])


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def _draw_mascot(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: float, palette: dict, blink: bool):
    r = int(90 * scale)
    # body
    draw.ellipse((cx - r, cy - r, cx + r, cy + r + int(20 * scale)), fill=palette["a"])
    # ears
    ear = int(34 * scale)
    draw.ellipse((cx - r - 10, cy - r - ear, cx - r + ear, cy - r + ear), fill=palette["b"])
    draw.ellipse((cx + r - ear, cy - r - ear, cx + r + 10, cy - r + ear), fill=palette["b"])
    # face plate
    fr = int(r * 0.72)
    draw.ellipse((cx - fr, cy - fr + 8, cx + fr, cy + fr + 8), fill=(255, 255, 255))
    # eyes
    if blink:
        draw.line((cx - 28, cy - 8, cx - 12, cy - 8), fill=(30, 30, 40), width=4)
        draw.line((cx + 12, cy - 8, cx + 28, cy - 8), fill=(30, 30, 40), width=4)
    else:
        draw.ellipse((cx - 32, cy - 22, cx - 8, cy + 2), fill=(30, 30, 40))
        draw.ellipse((cx + 8, cy - 22, cx + 32, cy + 2), fill=(30, 30, 40))
        draw.ellipse((cx - 24, cy - 18, cx - 16, cy - 10), fill=(255, 255, 255))
        draw.ellipse((cx + 16, cy - 18, cx + 24, cy - 10), fill=(255, 255, 255))
    # smile
    draw.arc((cx - 28, cy + 4, cx + 28, cy + 36), start=20, end=160, fill=palette["b"], width=5)
    # cheeks
    draw.ellipse((cx - 55, cy + 4, cx - 35, cy + 22), fill=(255, 170, 170))
    draw.ellipse((cx + 35, cy + 4, cx + 55, cy + 22), fill=(255, 170, 170))


def _draw_orb(draw: ImageDraw.ImageDraw, x: float, y: float, radius: float, color: tuple[int, int, int]):
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)


def render_motion_sequence(
    job_dir: Path,
    title: str,
    lines: list[str],
    format_type: str,
    duration: float,
) -> tuple[Path, Path]:
    w, h = (1080, 1920) if format_type == "short" else (1920, 1080)
    palette = PALETTES[abs(hash(title)) % len(PALETTES)]
    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    scenes = [title] + lines[:8]
    if not scenes:
        scenes = [title]
    total_frames = max(FPS * 4, int(duration * FPS))
    scene_len = max(1, total_frames // len(scenes))
    body_font = _font(58 if format_type == "short" else 64)
    small_font = _font(28)
    title_font = _font(70 if format_type == "short" else 76)

    thumb_path = job_dir / "thumbnail.png"

    for fi in range(total_frames):
        t = fi / FPS
        scene_idx = min(len(scenes) - 1, fi // scene_len)
        local = (fi % scene_len) / scene_len
        enter = _ease_out(min(1.0, local * 3.2))
        text = scenes[scene_idx]

        # animated gradient-ish background via layered ellipses
        img = Image.new("RGB", (w, h), palette["bg"])
        draw = ImageDraw.Draw(img, "RGBA") if False else ImageDraw.Draw(img)

        pulse = 0.5 + 0.5 * math.sin(t * 2.2)
        ox = int(80 * math.sin(t * 0.9))
        oy = int(60 * math.cos(t * 0.7))
        draw.ellipse((-300 + ox, -250 + oy, 700 + ox, 750 + oy), fill=tuple(min(255, c + 28) for c in palette["bg"]))
        draw.ellipse(
            (w - 900 + oy, h - 900 + ox, w + 200, h + 200),
            fill=palette["b"] if int(t * 2) % 2 == 0 else palette["d"],
        )

        # floating learning orbs
        for i, color in enumerate((palette["a"], palette["c"], palette["d"], palette["b"])):
            ang = t * (1.1 + i * 0.25) + i
            radius = 120 + i * 55
            x = w * 0.5 + math.cos(ang) * radius
            y = h * (0.28 if format_type == "short" else 0.32) + math.sin(ang * 1.3) * (70 + i * 12)
            _draw_orb(draw, x, y, 28 + 10 * math.sin(t * 3 + i), color)

        # bouncing numbers / shapes row
        for n in range(5):
            bx = int(w * 0.15 + n * w * 0.16)
            by = int(h * 0.72 + math.sin(t * 4 + n) * 36)
            size = 42 + int(8 * pulse)
            if n % 2 == 0:
                draw.rounded_rectangle((bx - size, by - size, bx + size, by + size), radius=16, fill=palette["c"])
                draw.text((bx - 12, by - 22), str(n + 1), fill=palette["bg"], font=small_font)
            else:
                draw.ellipse((bx - size, by - size, bx + size, by + size), fill=palette["a"])

        # mascot with hop + blink
        hop = abs(math.sin(t * 5.2)) * 40
        scale = 1.05 + 0.08 * math.sin(t * 3.0)
        blink = int(t * 2) % 7 == 0
        mx = int(w * 0.5 + math.sin(t * 1.4) * 40)
        my = int(h * (0.48 if format_type == "short" else 0.50) - hop)
        _draw_mascot(draw, mx, my, scale, palette, blink)

        # top brand chip
        chip_y = int(_lerp(-80, 120, enter))
        draw.rounded_rectangle((70, chip_y, w - 70, chip_y + 110), radius=36, fill=palette["a"])
        draw.text((100, chip_y + 18), "KIDS YT LAB", fill=palette["bg"], font=small_font)
        draw.text((100, chip_y + 48), title[:28], fill=palette["bg"], font=_font(34))

        # main caption with slide-in
        wrapped = textwrap.fill(text, width=14 if format_type == "short" else 26)
        text_x = int(_lerp(-w * 0.4, 90, enter))
        text_y = int(h * (0.78 if format_type == "short" else 0.76))
        # soft panel behind text
        base = img.convert("RGBA")
        panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(panel)
        pdraw.rounded_rectangle(
            (60, text_y - 24, w - 60, text_y + 200),
            radius=28,
            fill=(7, 17, 31, 150),
        )
        img = Image.alpha_composite(base, panel).convert("RGB")
        draw = ImageDraw.Draw(img)
        draw.multiline_text((text_x, text_y), wrapped, fill=(255, 255, 255), font=body_font, spacing=14)

        # progress bar
        bar_w = int((w - 160) * ((fi + 1) / total_frames))
        draw.rounded_rectangle((80, h - 70, w - 80, h - 48), radius=10, fill=(255, 255, 255, 40))
        draw.rounded_rectangle((80, h - 70, 80 + bar_w, h - 48), radius=10, fill=palette["c"])

        frame_path = frames_dir / f"f_{fi:05d}.png"
        img.save(frame_path, optimize=False)

        if fi == int(FPS * 0.8):
            thumb = img.copy()
            tdraw = ImageDraw.Draw(thumb)
            tdraw.rounded_rectangle((80, 160, w - 80, 320), radius=40, fill=palette["b"])
            tdraw.text((110, 200), title[:36], fill=(255, 255, 255), font=title_font)
            thumb.save(thumb_path)

    if not thumb_path.exists():
        Image.open(frames_dir / "f_00000.png").save(thumb_path)

    return frames_dir, thumb_path


def encode_video_with_audio(
    frames_dir: Path,
    voice: Path,
    out_video: Path,
    format_type: str,
    duration: float,
) -> int:
    size = "1080x1920" if format_type == "short" else "1920x1080"
    bgm = voice.parent / "bgm.mp3"
    # gentle looping kids-like pad under narration
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=523.25:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=659.25:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=783.99:duration={duration}",
            "-filter_complex",
            "[0:a][1:a][2:a]amix=inputs=3:duration=longest,volume=0.045,afade=t=in:st=0:d=0.8,afade=t=out:st={0}:d=1.2".format(
                max(0.5, duration - 1.2)
            ),
            str(bgm),
        ],
        check=True,
        capture_output=True,
    )

    mixed = voice.parent / "mix.m4a"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(voice),
            "-i",
            str(bgm),
            "-filter_complex",
            "[0:a]volume=1.0[a0];[1:a]volume=1.0[a1];[a0][a1]amix=inputs=2:duration=first:dropout_transition=2",
            "-c:a",
            "aac",
            str(mixed),
        ],
        check=True,
        capture_output=True,
    )

    # slight zoom pulse via zoompan for extra motion feel on top of animated frames
    vf = (
        f"scale={size},fps={FPS},format=yuv420p,"
        f"zoompan=z='min(zoom+0.00035,1.04)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={size}:fps={FPS}"
    )
    # zoompan on already-animated frames can be heavy/glitchy; use simpler scale+eq
    vf = f"scale={size},fps={FPS},format=yuv420p,eq=contrast=1.05:saturation=1.15"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            str(FPS),
            "-i",
            str(frames_dir / "f_%05d.png"),
            "-i",
            str(mixed),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_video),
        ],
        check=True,
        capture_output=True,
    )
    return int(duration)


async def produce_local_video(
    job_id: int,
    title: str,
    format_type: str,
    script: str,
    style_notes: str = "",
) -> dict:
    del style_notes  # reserved for future style routing
    job_dir = OUTPUT_DIR / f"job_{job_id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
    job_dir.mkdir(parents=True, exist_ok=True)
    lines = [ln.strip() for ln in script.splitlines() if ln.strip()]

    audio_path = job_dir / "voice.mp3"
    await synthesize_voice(script, audio_path)
    duration = _probe_duration(audio_path)
    # keep shorts snappy; long can follow narration
    if format_type == "short":
        duration = min(duration, 45.0)
    else:
        duration = min(max(duration, 12.0), 90.0)

    frames_dir, thumb_path = await asyncio.to_thread(
        render_motion_sequence, job_dir, title, lines, format_type, duration
    )
    out_video = job_dir / ("short.mp4" if format_type == "short" else "long.mp4")
    sec = await asyncio.to_thread(
        encode_video_with_audio, frames_dir, audio_path, out_video, format_type, duration
    )

    # cleanup heavy PNG frames to save disk (keep video + thumb + audio)
    for png in frames_dir.glob("*.png"):
        png.unlink(missing_ok=True)

    meta = {
        "output_path": str(out_video),
        "thumbnail_path": str(thumb_path),
        "duration_sec": sec,
        "job_dir": str(job_dir),
        "engine": "motion-anim-v2",
    }
    (job_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta
