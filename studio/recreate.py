"""PeakCut AI Video Recreation Studio — isolated project storage."""
import json
import re
import time
import uuid
from pathlib import Path

from . import config, media, ai, usage, brain

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".ts", ".flv"}


def _uid(uid):
    if not re.fullmatch(r"[A-Za-z0-9_]{6,40}", uid or ""):
        raise ValueError("Invalid user ID")
    return uid


def _project_id(pid):
    if not re.fullmatch(r"[a-f0-9]{32}", pid or ""):
        raise ValueError("Invalid project ID")
    return pid


def _root(uid):
    return config.user_dir(_uid(uid)) / "recreations"


def _folder(uid, pid):
    return _root(uid) / _project_id(pid)


def create_project(uid, prompt=""):
    """Create an isolated workspace for one recreation project."""
    uid = _uid(uid)
    prompt = str(prompt or "").strip()
    if len(prompt) > 4000:
        raise ValueError("Prompt is too long (maximum 4000 characters).")

    pid = uuid.uuid4().hex
    folder = _folder(uid, pid)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "uploads").mkdir()
    (folder / "output").mkdir()

    project = {
        "id": pid,
        "status": "waiting_for_uploads",
        "prompt": prompt,
        "created_at": int(time.time()),
        "updated_at": int(time.time()),
        "original": None,
        "reference": None,
        "style_analysis": None,
        "output": None,
        "error": None,
    }
    save_project(uid, pid, project)
    return project


def save_project(uid, pid, project):
    folder = _folder(uid, pid)
    folder.mkdir(parents=True, exist_ok=True)
    project["updated_at"] = int(time.time())
    temp = folder / "project.json.tmp"
    target = folder / "project.json"
    temp.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(target)
    return project


def get_project(uid, pid):
    path = _folder(uid, pid) / "project.json"
    if not path.is_file():
        raise FileNotFoundError("Recreation project not found.")
    project = json.loads(path.read_text(encoding="utf-8"))
    if project.get("id") != pid:
        raise ValueError("Project metadata does not match.")
    return project


def list_projects(uid):
    root = _root(uid)
    if not root.is_dir():
        return []
    projects = []
    for folder in root.iterdir():
        if not folder.is_dir() or not re.fullmatch(r"[a-f0-9]{32}", folder.name):
            continue
        try:
            projects.append(get_project(uid, folder.name))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return sorted(projects, key=lambda p: p.get("updated_at", 0), reverse=True)


def validate_video(path):
    path = Path(path)
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video format.")
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("Video file is missing or empty.")
    return path


def probe_video(path):
    """Read basic video metadata using FFprobe."""
    path = validate_video(path)
    raw = media.run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height",
        "-of", "json", str(path)
    ], timeout=60)
    data = json.loads(raw)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video:
        raise ValueError("The uploaded file has no video stream.")
    duration = float((data.get("format") or {}).get("duration") or 0)
    if duration <= 0 or duration > 24 * 60 * 60:
        raise ValueError("Video duration is invalid or too long.")
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
    }


def extract_reference_frames(path, output_dir, max_frames=3):
    """Extract a few evenly spaced JPEG frames from a reference video."""
    info = probe_video(path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    count = max(1, min(int(max_frames), 3))
    frames = []
    for index in range(count):
        timestamp = info["duration"] * ((index + 1) / (count + 1))
        target = output_dir / f"reference_{index + 1}.jpg"
        media.run([
            "ffmpeg", "-y", "-v", "error", "-ss", f"{timestamp:.3f}",
            "-i", str(path), "-frames:v", "1",
            "-vf", "scale=640:-2", "-q:v", "4", str(target)
        ], timeout=120)
        if target.is_file() and target.stat().st_size > 0:
            frames.append(target)
    if not frames:
        raise RuntimeError("Could not extract frames from the reference video.")
    return frames, info
