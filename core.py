from __future__ import annotations

import difflib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
VENDOR_DIR = APP_DIR / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))


class CancelledError(Exception):
    pass


@dataclass
class EngineResult:
    segments: list[dict] = field(default_factory=list)
    has_timestamps: bool = True
    language: str = ""
    model: str = ""


# ---------------------------------------------------------------------------
# small helpers

def mmss(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def nlen(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def slugify(name: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name, flags=re.UNICODE).strip("_")
    return s[:80] or "audio"


def find_ffmpeg(configured: str | None = None) -> str:
    if configured:
        p = Path(configured).expanduser()
        if p.is_file():
            return str(p)
    for c in (APP_DIR / "ffmpeg" / "ffmpeg.exe", APP_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"):
        if c.is_file():
            return str(c)
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    for c in (r"C:\Program Files\ffmpeg\bin\ffmpeg.exe", r"C:\ffmpeg\bin\ffmpeg.exe"):
        if Path(c).is_file():
            return c
    raise RuntimeError("找不到 ffmpeg。请在设置里填写 ffmpeg.exe 路径，或把 ffmpeg 加入 PATH。")


def run(cmd: list[str], *, check: bool = True, timeout: int | None = None):
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        tail = ((proc.stderr or "") + "\n" + (proc.stdout or ""))[-600:]
        raise RuntimeError(f"命令失败：{Path(cmd[0]).name}\n{tail.strip()}")
    return proc


def to_wav(src: Path, wav: Path, ffmpeg: str) -> float:
    run(
        [
            ffmpeg, "-y", "-v", "error", "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav),
        ],
        timeout=1800,
    )
    with wave.open(str(wav), "rb") as wf:
        return wf.getnframes() / wf.getframerate()


def to_mp3(src: Path, mp3: Path, ffmpeg: str) -> None:
    run(
        [
            ffmpeg, "-y", "-v", "error", "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "64k", str(mp3),
        ],
        timeout=1800,
    )


def find_model() -> tuple[str, str]:
    env_m, env_t = os.environ.get("TRANSCRIBE_MODEL"), os.environ.get("TRANSCRIBE_TOKENS")
    candidates: list[tuple[Path, Path]] = []
    if env_m and env_t:
        candidates.append((Path(env_m), Path(env_t)))
    candidates.append((APP_DIR / "models" / "model.int8.onnx", APP_DIR / "models" / "tokens.txt"))
    for m, t in candidates:
        if m.is_file() and t.is_file():
            return str(m), str(t)
    raise RuntimeError("找不到本地 SenseVoice 模型（models/model.int8.onnx + tokens.txt）。")


# ---------------------------------------------------------------------------
# URL download (Bilibili / YouTube / any yt-dlp supported URL)

def normalize_url(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    bv = re.search(r"BV[0-9A-Za-z]{10}", raw)
    if bv and not re.match(r"^https?://", raw, re.I):
        return f"https://www.bilibili.com/video/{bv.group(0)}"
    m = re.search(r"https?://\S+", raw, re.I)
    if m:
        return m.group(0).rstrip("，。；;）)】]》>")
    return ""


def ensure_ytdlp() -> None:
    try:
        import yt_dlp  # noqa: F401
    except Exception as exc:
        raise RuntimeError(
            '处理 B站/YouTube 链接需要 yt-dlp。请运行：pip install "yt-dlp[default]"'
        ) from exc


def download_url(
    url: str,
    workdir: Path,
    *,
    progress=None,
    cancel=None,
    cookies_file: str = "",
    cookies_from_browser: str = "",
) -> tuple[Path, dict]:
    """Download the best audio stream with yt-dlp and return (file, info)."""
    ensure_ytdlp()
    import yt_dlp

    if cancel is not None and cancel.is_set():
        raise CancelledError()

    def hook(d: dict) -> None:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            got = d.get("downloaded_bytes") or 0
            frac = min(1.0, got / total) if total else 0.0
            if progress:
                progress(frac, f"下载中 {frac * 100:.0f}%")
        elif status == "finished":
            if progress:
                progress(1.0, "下载完成，准备音频…")

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(workdir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "windowsfilenames": True,
    }
    try:
        opts["ffmpeg_location"] = str(Path(find_ffmpeg()).parent)
    except Exception:
        pass
    if cookies_file:
        p = Path(cookies_file).expanduser()
        if not p.is_file():
            raise RuntimeError(f"找不到 cookies 文件：{p}")
        opts["cookiefile"] = str(p)
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser.strip(),)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info.get("entries"):
                info = next((e for e in info["entries"] if e), info)
            filepath = ""
            req = info.get("requested_downloads") or []
            if req and isinstance(req[0], dict):
                filepath = req[0].get("filepath") or req[0].get("filename") or ""
            if not filepath:
                filepath = ydl.prepare_filename(info) or ""
            path = Path(filepath)
            if not path.is_file():
                cands = sorted(workdir.glob("source.*"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not cands:
                    raise RuntimeError("yt-dlp 没有产生音频文件。")
                path = cands[0]
    except Exception as exc:
        if cancel is not None and cancel.is_set():
            raise CancelledError() from exc
        if isinstance(exc, yt_dlp.utils.DownloadError):
            msg = str(exc)
            if "sign in to confirm" in msg.lower() or "cookies" in msg.lower():
                msg += "\n提示：YouTube 可能需要 cookies。请在设置里填写 cookies.txt 或浏览器名称。"
            raise RuntimeError(msg) from exc
        raise

    if cancel is not None and cancel.is_set():
        raise CancelledError()
    return path, (info if isinstance(info, dict) else {})


def url_identity(info: dict, url: str) -> tuple[str, str, str]:
    info = info or {}
    page_url = str(info.get("webpage_url") or url)
    vid = str(info.get("id") or "")
    bv = re.search(r"BV[0-9A-Za-z]{10}", f"{vid} {page_url}")
    if bv:
        base_id = bv.group(0)
    elif vid:
        base_id = slugify(vid)
    else:
        base_id = slugify(str(info.get("title") or "video"))
    platform = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    return base_id, page_url, platform


# ---------------------------------------------------------------------------
# local engine

WINDOW = 29.0
STRONG_END = set("。！？!?")
WEAK_END = set("；;，,")
SKIP = set("。！？!?；;，,、：:”’\"')）】》…— ")


def _next_speech(text: str, start: int) -> int:
    j = start
    while j < len(text) and text[j] in SKIP:
        j += 1
    return j


class LocalEngine:
    """SenseVoice int8 via sherpa-onnx. CPU only, fully offline."""

    def __init__(self, threads: int | None = None):
        self.threads = threads or min(8, os.cpu_count() or 4)
        self._rec = None
        self._lang = None

    def _ensure(self, lang: str):
        if self._rec is not None and self._lang == lang:
            return
        import sherpa_onnx

        model_path, tokens_path = find_model()
        self._rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model_path,
            tokens=tokens_path,
            num_threads=max(1, self.threads),
            use_itn=True,
            language=lang,
        )
        self._lang = lang

    def transcribe(self, wav: Path, lang: str = "zh", progress=None, cancel=None) -> EngineResult:
        import numpy as np

        if cancel is not None and cancel.is_set():
            raise CancelledError()
        if progress:
            progress(0.0, "加载本地模型…")
        self._ensure(lang)
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        duration = len(data) / sr
        segs: list[dict] = []
        pos = 0.0
        if progress:
            progress(0.02, "开始识别…")
        while pos < duration - 0.05:
            if cancel is not None and cancel.is_set():
                raise CancelledError()
            end = min(duration, pos + WINDOW)
            seg = data[int(pos * sr):int(end * sr)]
            if seg.size == 0:
                break
            rms = float(np.sqrt(np.mean(seg * seg)))
            if rms < 0.0008:
                pos = end if end < duration else duration
                continue
            stream = self._rec.create_stream()
            stream.accept_waveform(sr, seg)
            self._rec.decode_stream(stream)
            text = " ".join((getattr(stream.result, "text", "") or "").split())
            if not text:
                pos = end if end < duration else duration
                continue
            if end >= duration - 0.05:
                segs.append({"start": round(pos, 2), "end": round(duration, 2), "text": text})
                break
            ts = getattr(stream.result, "timestamps", None)
            cut = None
            piece = text
            if ts is not None and len(ts) == len(text):
                abs_ts = [pos + float(t) for t in ts]
                max_cut = pos + WINDOW - 0.6
                for marks in (STRONG_END, WEAK_END):
                    for i in range(len(text) - 1, -1, -1):
                        if text[i] in marks and abs_ts[i] <= max_cut:
                            j = _next_speech(text, i + 1)
                            if j < len(text) and abs_ts[j] > pos + 0.2:
                                piece = text[:j].strip()
                                cut = abs_ts[j]
                                break
                    if cut is not None:
                        break
                if cut is None:
                    j = len(text) - 1
                    while j > 0 and abs_ts[j] > max_cut:
                        j -= 1
                    piece = text[:j + 1].strip()
                    cut = abs_ts[j + 1] if j + 1 < len(abs_ts) else max_cut
            else:
                cut = pos + 27.0
            if not piece:
                piece = text
            cut = min(max(cut or pos + 27.0, pos + 0.5), end)
            segs.append({"start": round(pos, 2), "end": round(cut, 2), "text": piece})
            pos = cut
            if progress:
                progress(min(0.99, pos / max(duration, 0.01)), f"识别中 {mmss(pos)} / {mmss(duration)}")
        out: list[dict] = []
        for s in segs:
            if out and out[-1]["text"] == s["text"]:
                out[-1]["end"] = s["end"]
            else:
                out.append(s)
        if progress:
            progress(1.0, "本地识别完成")
        return EngineResult(segments=out, has_timestamps=True, language=lang, model="SenseVoiceSmall int8")


# ---------------------------------------------------------------------------
# cloud engine (OpenAI-compatible /audio/transcriptions)

class CloudEngine:
    def __init__(self, base_url: str, api_key: str, model: str = "whisper-1", timeout: int = 600):
        self.base_url = (base_url or "https://api.openai.com/v1").strip()
        self.api_key = (api_key or "").strip()
        self.model = (model or "whisper-1").strip()
        self.timeout = int(timeout or 600)

    def _endpoint(self) -> str:
        u = self.base_url.rstrip("/")
        if u.endswith("/audio/transcriptions"):
            return u
        return u + "/audio/transcriptions"

    def _request(self, mp3: Path, lang: str, response_format: str, cancel=None) -> dict:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        boundary = "----TranscribeGui" + uuid.uuid4().hex
        fields = [("model", self.model), ("response_format", response_format)]
        if lang and lang != "auto":
            fields.append(("language", lang))
        body = bytearray()
        for name, val in fields:
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{val}\r\n".encode("utf-8")
        ctype = mimetypes.guess_type(str(mp3))[0] or "audio/mpeg"
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.mp3\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode("utf-8")
        body += mp3.read_bytes()
        body += f"\r\n--{boundary}--\r\n".encode("utf-8")

        req = urllib.request.Request(
            self._endpoint(),
            data=bytes(body),
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "Accept": "application/json",
                "Authorization": f"Bearer {self.api_key}" if self.api_key else "",
                "User-Agent": "TranscribeGui/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise RuntimeError(f"云端 API 返回 HTTP {e.code}：{detail[:500]}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"云端 API 连接失败：{e.reason}") from e
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"text": raw}

    def transcribe(self, mp3: Path, duration: float = 0.0, lang: str = "auto",
                   progress=None, cancel=None) -> EngineResult:
        if not self.api_key:
            raise RuntimeError("请先在设置中填写云端 API Key。")
        if progress:
            progress(0.05, "上传音频到云端…")
        try:
            data = self._request(mp3, lang, "verbose_json", cancel)
        except RuntimeError as e:
            # Some compatible providers only support response_format=json.
            if "HTTP 400" in str(e) or "HTTP 415" in str(e) or "HTTP 422" in str(e):
                if progress:
                    progress(0.10, "云端不支持详细格式，改用简单格式重试…")
                data = self._request(mp3, lang, "json", cancel)
            else:
                raise
        if progress:
            progress(0.95, "解析云端结果…")
        segs: list[dict] = []
        has_ts = False
        if isinstance(data, dict):
            raw_segs = data.get("segments")
            if isinstance(raw_segs, list):
                for s in raw_segs:
                    if not isinstance(s, dict):
                        continue
                    text = " ".join(str(s.get("text", "")).split())
                    if not text:
                        continue
                    st = float(s.get("start", 0.0) or 0.0)
                    en = float(s.get("end", 0.0) or 0.0)
                    if en <= st:
                        en = duration if duration > st else st + 1.0
                    segs.append({"start": round(st, 2), "end": round(en, 2), "text": text})
                has_ts = bool(segs)
            text = data.get("text") or data.get("transcript") or ""
            if not segs and text:
                segs = [{"start": 0.0, "end": round(duration or 0.0, 2), "text": " ".join(str(text).split())}]
        elif isinstance(data, str) and data.strip():
            segs = [{"start": 0.0, "end": round(duration or 0.0, 2), "text": data.strip()}]
        if not segs:
            raise RuntimeError("云端 API 没有返回可用的识别文本。")
        if progress:
            progress(1.0, "云端识别完成")
        return EngineResult(
            segments=segs,
            has_timestamps=has_ts,
            language=(data.get("language") if isinstance(data, dict) else None) or lang,
            model=self.model,
        )


# ---------------------------------------------------------------------------
# optional LLM proofreading (OpenAI-compatible chat/completions)

POLISH_SYSTEM = (
    "你是语音转写校对员。请逐行修正 ASR 文本中的同音字、错别字、标点和明显的专有名词误识别。\n"
    "规则：只做必要修正，不改写、不扩写、不删减、不总结、不翻译；保持原意、语气和每行原有语言；"
    "没有把握就保持原样。不要解释。\n"
    "输入每行格式为：编号|||原文。输出必须逐行使用：编号|||修正后文本，编号和行数必须与输入一一对应。"
)


def _chat_endpoint(base_url: str) -> str:
    u = (base_url or "").strip().rstrip("/")
    if not u:
        raise RuntimeError("请先填写 LLM 的 Base URL。")
    if u.endswith("/chat/completions"):
        return u
    return u + "/chat/completions"


def chat_complete(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    *,
    timeout: int = 600,
    max_tokens: int = 2048,
) -> str:
    if not (model or "").strip():
        raise RuntimeError("请先填写 LLM 模型名。")
    payload = {
        "model": model.strip(),
        "messages": messages,
        "temperature": 0,
        "stream": False,
        "max_tokens": int(max_tokens),
    }
    req = urllib.request.Request(
        _chat_endpoint(base_url),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TranscribeGui/1.0",
            **({"Authorization": f"Bearer {api_key.strip()}"} if (api_key or "").strip() else {}),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RuntimeError(f"LLM 接口返回 HTTP {e.code}：{detail[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"LLM 连接失败：{e.reason}") from e
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError(f"LLM 返回非 JSON：{raw[:200]}") from None
    choices = obj.get("choices") or []
    if not choices:
        raise RuntimeError(f"LLM 响应中没有 choices：{raw[:300]}")
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    if not content:
        content = choices[0].get("text") or ""
    if not content:
        raise RuntimeError("LLM 没有返回文本。")
    return str(content)


def _strip_llm_wrapper(content: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S | re.I).strip()
    if text.startswith("```"):
        text = re.sub(r"^```[^\n]*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()


def _extract_polish_mapping(content: str, expected: int) -> dict[int, str]:
    text = _strip_llm_wrapper(content)
    mapping: dict[int, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s*\|\|\|\s*(.*)$", line)
        if m:
            idx = int(m.group(1))
            if 0 <= idx < expected:
                mapping[idx] = m.group(2).strip()
    if not mapping:
        for line in text.splitlines():
            m = re.match(r"^\s*[\[【(（]?\s*(\d+)\s*[\]】)）、.:：]\s*(.*)$", line)
            if m:
                idx = int(m.group(1))
                if 0 <= idx < expected:
                    mapping[idx] = m.group(2).strip()
    if not mapping:
        plain = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(plain) == expected:
            mapping = {i: plain[i] for i in range(expected)}
    return mapping


def polish_segments(segments: list[dict], cfg: dict, progress=None, cancel=None) -> tuple[list[dict], dict]:
    base_url = (cfg.get("base_url") or "").strip()
    model = (cfg.get("model") or "").strip()
    if not base_url or not model:
        raise RuntimeError("请先在设置中填写精校 LLM 的 Base URL 和模型名。")
    api_key = (cfg.get("api_key") or "").strip()
    timeout = int(cfg.get("timeout") or 600)
    cleaned = [dict(s) for s in segments]
    batches: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    chars = 0
    for idx, seg in enumerate(cleaned):
        txt = (seg.get("text") or "").strip()
        if not txt:
            continue
        if cur and (len(cur) >= 4 or chars + len(txt) > 900):
            batches.append(cur)
            cur = []
            chars = 0
        cur.append((idx, txt))
        chars += len(txt) + 12
    if cur:
        batches.append(cur)

    for bi, batch in enumerate(batches):
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        user_text = "\n".join(f"{i}|||{txt}" for i, (_idx, txt) in enumerate(batch))
        max_tokens = max(512, min(4096, int(sum(len(t) for _i, t in batch) * 2.2)))
        content = chat_complete(
            base_url,
            api_key,
            model,
            [{"role": "system", "content": POLISH_SYSTEM}, {"role": "user", "content": user_text}],
            timeout=timeout,
            max_tokens=max_tokens,
        )
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        mapping = _extract_polish_mapping(content, len(batch))
        if not mapping:
            raise RuntimeError(f"LLM 返回格式无法解析（第 {bi + 1}/{len(batches)} 批）。")
        for local_i, (orig_idx, orig_text) in enumerate(batch):
            corrected = mapping.get(local_i)
            if corrected is None:
                continue
            corrected = " ".join(corrected.split())
            if not corrected:
                continue
            if len(orig_text) >= 8:
                ratio = difflib.SequenceMatcher(None, orig_text, corrected).ratio()
                if ratio < 0.55:
                    continue
            cleaned[orig_idx]["text"] = corrected
        if progress:
            progress((bi + 1) / len(batches), f"LLM 精校 {bi + 1}/{len(batches)}")
    return cleaned, {"model": model, "batches": len(batches)}


def llm_ping(cfg: dict, timeout: int = 60) -> str:
    """Small connectivity test for the optional proofreading endpoint."""
    content = chat_complete(
        (cfg.get("base_url") or "").strip(),
        (cfg.get("api_key") or "").strip(),
        (cfg.get("model") or "").strip(),
        [{"role": "user", "content": "只回复：OK"}],
        timeout=min(int(cfg.get("timeout") or timeout), timeout),
        max_tokens=32,
    )
    return _strip_llm_wrapper(content).strip()[:200]


# ---------------------------------------------------------------------------
# output + index

def _srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    ms = int(round((sec - int(sec)) * 1000))
    s = int(sec) % 60
    m = (int(sec) // 60) % 60
    h = int(sec) // 3600
    if ms >= 1000:
        ms = 0
        s += 1
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def allocate_id(root: Path, stem: str, source_path: str) -> str:
    base = slugify(stem)
    ident = base
    n = 1
    while (root / ident / "meta.json").exists():
        try:
            m = json.loads((root / ident / "meta.json").read_text(encoding="utf-8"))
        except Exception:
            m = {}
        if m.get("source_path") == source_path:
            break
        n += 1
        ident = f"{base}_{n}"
    return ident


def write_outputs(root: Path, meta: dict, segs: list[dict], raw_segs: list[dict] | None = None) -> dict:
    out_dir = root / meta["id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    ident = meta["id"]
    body = "\n\n".join(s["text"] for s in segs)
    txt = out_dir / f"{ident}_语音稿.txt"
    md = out_dir / f"{ident}_语音稿.md"
    srt = out_dir / f"{ident}_字幕.srt"
    jsonl = out_dir / "transcript.jsonl"
    meta_path = out_dir / "meta.json"

    txt.write_text(body + "\n", encoding="utf-8")
    header = [f"# {meta.get('title', ident)} — 语音稿", ""]
    if meta.get("url"):
        header.append(f"- 视频：[{ident}]({meta['url']})")
    else:
        header.append(f"- 文件：{meta.get('source_name') or meta.get('title') or ident}")
    if meta.get("uploader"):
        header.append(f"- UP主：{meta['uploader']}")
    header += [
        f"- 时长：{mmss(meta.get('duration', 0))}",
        f"- 版本：{meta.get('quality', '原始ASR')}",
        f"- 转写：{meta.get('asr_engine', 'SenseVoice')}",
        "- 说明：自动转写可能有同音字，引用关键句前以音频原声为准。",
        "",
        "## 正文",
        "",
    ]
    for s in segs:
        header.append(f"**[{mmss(s['start'])}]** {s['text']}")
        header.append("")
    md.write_text("\n".join(header), encoding="utf-8")

    duration = float(meta.get("duration", 0.0) or 0.0)
    with srt.open("w", encoding="utf-8") as fh:
        for i, s in enumerate(segs, 1):
            st = float(s["start"])
            en = float(s["end"])
            if en <= st:
                en = duration if duration > st else st + 1.0
            fh.write(f"{i}\n{_srt_time(st)} --> {_srt_time(en)}\n{s['text']}\n\n")

    with jsonl.open("w", encoding="utf-8") as fh:
        for s in segs:
            fh.write(json.dumps({"start": s["start"], "end": s["end"], "text": s["text"]}, ensure_ascii=False) + "\n")

    meta = dict(meta)
    meta["files"] = {"md": md.name, "txt": txt.name, "srt": srt.name, "jsonl": jsonl.name}
    if raw_segs is not None:
        raw_jsonl = out_dir / "transcript_raw.jsonl"
        with raw_jsonl.open("w", encoding="utf-8") as fh:
            for s in raw_segs:
                fh.write(json.dumps({"start": s["start"], "end": s["end"], "text": s["text"]}, ensure_ascii=False) + "\n")
        meta["files"]["raw_jsonl"] = raw_jsonl.name
    meta["chars"] = nlen(body)
    meta["segments"] = len(segs)
    meta["transcribed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def load_items(root: Path) -> list[dict]:
    items: list[dict] = []
    if not root.is_dir():
        return items
    for meta_path in sorted(root.glob("*/meta.json")):
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict) or not data.get("id"):
            continue
        data["_dir"] = meta_path.parent.name
        items.append(data)
    items.sort(key=lambda x: (x.get("transcribed_at") or "", x.get("id", "")), reverse=True)
    return items


def update_index(root: Path) -> None:
    items = load_items(root)
    payload = {
        "schema": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(items),
        "items": [{k: v for k, v in it.items() if k != "_dir"} | {"dir": it["_dir"]} for it in items],
    }
    (root / "index.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# 转录文本稿索引",
        "",
        f"共 {len(items)} 篇；由 `transcribe-to-text` / 音转稿 维护。",
        "",
        "| 视频 | 标题 | UP主 | 时长 | 字数 | 版本 |",
        "|---|---|---|---:|---:|---|",
    ]
    for it in items:
        d = it["_dir"]
        md = f"{d}/{it.get('files', {}).get('md', d + '_语音稿.md')}"
        title = str(it.get("title", "")).replace("|", "\\|")
        uploader = str(it.get("uploader", "")).replace("|", "\\|")
        ver = str(it.get("quality", "原始ASR")).replace("|", "\\|")
        lines.append(
            f"| [{it['id']}]({md}) | {title} | {uploader or '—'} | {mmss(it.get('duration', 0))} | "
            f"{it.get('chars', 0)} | {ver} |"
        )
    (root / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
