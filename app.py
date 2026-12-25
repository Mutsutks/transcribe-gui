from __future__ import annotations

import copy
import logging
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
import traceback
import uuid
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

APP_DIR = Path(__file__).resolve().parent
VENDOR_DIR = APP_DIR / "vendor"
if str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))

import customtkinter as ctk

import config as app_config
import core

HAS_DND = False
DND_ERROR = ""
try:
    from tkinterdnd2 import COPY, DND_FILES, TkinterDnD

    ctk.set_ctk_parent_class(TkinterDnD.Tk)
    HAS_DND = True
except Exception as exc:  # pragma: no cover - optional feature
    DND_ERROR = str(exc)

LOG_PATH = APP_DIR / "app.log"
logging.basicConfig(
    filename=str(LOG_PATH),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)

ctk.set_default_color_theme("blue")

MEDIA_EXTS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".ts", ".mts", ".m2ts",
    ".m4v", ".3gp", ".mpg", ".mpeg",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma", ".amr", ".aiff", ".aif", ".m4s",
}

LANG_LABELS = {
    "中文": "zh",
    "自动检测": "auto",
    "English": "en",
    "日本語": "ja",
    "한국어": "ko",
    "粤语": "yue",
}
LANG_TO_LABEL = {v: k for k, v in LANG_LABELS.items()}

ENGINE_LABELS = {"本地模型": "local", "云端 API": "cloud"}
ENGINE_TO_LABEL = {v: k for k, v in ENGINE_LABELS.items()}

APPEARANCE_LABELS = {"深色": "dark", "浅色": "light", "跟随系统": "system"}
APPEARANCE_TO_LABEL = {v: k for k, v in APPEARANCE_LABELS.items()}


def shorten(text: str, n: int) -> str:
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Job:
    uid: str
    path: Path | None = None
    url: str = ""
    source_type: str = "file"      # file | url
    title: str = ""
    uploader: str = ""
    duration: float = 0.0
    status: str = "queued"
    progress: float = 0.0
    message: str = ""
    output_dir: str = ""

    @property
    def display_name(self) -> str:
        if self.path is not None:
            return self.path.name
        if self.title:
            return self.title
        return self.url or "链接任务"


class App(ctk.CTk):
    ACCENT = "#3B82F6"
    ACCENT_HOVER = "#2563EB"
    GREEN = "#22C55E"
    RED = "#EF4444"
    AMBER = "#F59E0B"
    MUTED = ("gray42", "gray68")
    CARD = ("gray95", "gray14")
    CARD2 = ("gray90", "gray17")
    BORDER = ("gray80", "gray28")
    STATUS_COLORS = {
        "queued": ("gray45", "gray65"),
        "running": "#3B82F6",
        "done": "#22C55E",
        "error": "#EF4444",
        "canceled": "#F59E0B",
    }
    STATUS_TEXTS = {
        "queued": "排队中",
        "running": "处理中",
        "done": "完成",
        "error": "失败",
        "canceled": "已取消",
    }

    def __init__(self):
        self.config_data = app_config.load_config()
        ctk.set_appearance_mode(self.config_data.get("appearance", "dark"))
        super().__init__()
        self.jobs: dict[str, Job] = {}
        self.rows: dict[str, dict] = {}
        self.event_queue: queue.Queue = queue.Queue()
        self.running = False
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self._preview_text = ""
        self._settings_win: ctk.CTkToplevel | None = None
        self._hist_win: ctk.CTkToplevel | None = None
        self._last_completed_dir: str | None = None

        self.title("音转稿 · 语音转文字")
        self.geometry(self._centered_geometry(1120, 760))
        self.minsize(980, 680)
        self._make_fonts()
        self._build_ui()
        self._apply_initial_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-o>", lambda _e: self._pick_files())
        self.after(500, self._set_icon)
        self.after(100, self._poll_events)
        if HAS_DND:
            self._register_dnd()
        else:
            logging.warning("drag & drop unavailable: %s", DND_ERROR)

    # ------------------------------------------------------------------ setup
    def _centered_geometry(self, width: int, height: int) -> str:
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2 - 24)
        return f"{width}x{height}+{x}+{y}"

    def _make_fonts(self) -> None:
        families = set(tkfont.families(self))
        self.font_family = "Microsoft YaHei UI" if "Microsoft YaHei UI" in families else "Segoe UI"
        self.font_title = ctk.CTkFont(family=self.font_family, size=28, weight="bold")
        self.font_h2 = ctk.CTkFont(family=self.font_family, size=16, weight="bold")
        self.font_h3 = ctk.CTkFont(family=self.font_family, size=14, weight="bold")
        self.font_body = ctk.CTkFont(family=self.font_family, size=13)
        self.font_small = ctk.CTkFont(family=self.font_family, size=12)
        self.font_tiny = ctk.CTkFont(family=self.font_family, size=11)
        self.font_big_button = ctk.CTkFont(family=self.font_family, size=14, weight="bold")
        self.font_preview = ctk.CTkFont(family=self.font_family, size=13)

    def _build_ui(self) -> None:
        # header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=22, pady=(16, 10))

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(title_box, text="音转稿", font=self.font_title).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="本地 SenseVoice / 云端 API · 音视频转文字稿",
            font=self.font_small,
            text_color=self.MUTED,
        ).pack(anchor="w", pady=(2, 0))

        right_head = ctk.CTkFrame(header, fg_color="transparent")
        right_head.pack(side="right")
        self.engine_seg = ctk.CTkSegmentedButton(
            right_head,
            values=["本地模型", "云端 API"],
            command=self._on_engine_change,
            width=230,
            height=34,
            font=self.font_small,
        )
        self.engine_seg.pack(side="left", padx=(0, 8))
        self.theme_btn = ctk.CTkButton(
            right_head,
            text="",
            width=88,
            height=34,
            font=self.font_small,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray22"),
            command=self._toggle_theme,
        )
        self.theme_btn.pack(side="left", padx=(0, 8))
        self.settings_btn = ctk.CTkButton(
            right_head,
            text="设置",
            width=68,
            height=34,
            font=self.font_small,
            command=self._open_settings,
        )
        self.settings_btn.pack(side="left")

        # body
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=22, pady=(0, 18))
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # left panel
        left = ctk.CTkFrame(body, width=338, corner_radius=18, fg_color=self.CARD)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.grid_propagate(False)

        self.drop_zone = ctk.CTkFrame(
            left,
            height=150,
            corner_radius=14,
            fg_color=self.CARD2,
            border_width=2,
            border_color=("#AFC8F5", "#314A72"),
        )
        self.drop_zone.pack(fill="x", padx=16, pady=(16, 14))
        self.drop_zone.pack_propagate(False)
        self.drop_title = ctk.CTkLabel(
            self.drop_zone,
            text="把音频 / 视频拖到这里",
            font=self.font_h3,
        )
        self.drop_title.pack(pady=(18, 2))
        self.drop_sub = ctk.CTkLabel(
            self.drop_zone,
            text="或点击下面按钮选择 · 支持批量",
            font=self.font_small,
            text_color=self.MUTED,
        )
        self.drop_sub.pack(pady=(0, 10))
        drop_btns = ctk.CTkFrame(self.drop_zone, fg_color="transparent")
        drop_btns.pack()
        self.add_files_btn = ctk.CTkButton(
            drop_btns, text="选择文件", width=120, height=32, font=self.font_small, command=self._pick_files
        )
        self.add_files_btn.pack(side="left", padx=(0, 8))
        self.add_folder_btn = ctk.CTkButton(
            drop_btns,
            text="选择文件夹",
            width=120,
            height=32,
            font=self.font_small,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._pick_folder,
        )
        self.add_folder_btn.pack(side="left")

        # URL entry (Bilibili / YouTube)
        url_row = ctk.CTkFrame(left, fg_color="transparent")
        url_row.pack(fill="x", padx=16, pady=(0, 10))
        self.url_entry = ctk.CTkEntry(
            url_row,
            placeholder_text="粘贴 B站 / YouTube 链接",
            font=self.font_small,
            height=32,
        )
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.url_btn = ctk.CTkButton(
            url_row,
            text="添加",
            width=56,
            height=32,
            font=self.font_small,
            command=self._add_url,
        )
        self.url_btn.pack(side="right", padx=(6, 0))
        self.url_entry.bind("<Return>", lambda _e: self._add_url())

        # options
        opts = ctk.CTkFrame(left, fg_color="transparent")
        opts.pack(fill="x", padx=16, pady=(0, 10))
        ctk.CTkLabel(opts, text="识别语言", font=self.font_small, text_color=self.MUTED).pack(side="left")
        self.lang_menu = ctk.CTkOptionMenu(
            opts,
            values=list(LANG_LABELS.keys()),
            command=self._on_lang_change,
            width=150,
            height=32,
            font=self.font_small,
        )
        self.lang_menu.pack(side="right")

        polish_row = ctk.CTkFrame(left, fg_color="transparent")
        polish_row.pack(fill="x", padx=16, pady=(0, 10))
        self.polish_var = tk.BooleanVar(value=bool((self.config_data.get("polish") or {}).get("enabled")))
        self.polish_switch = ctk.CTkSwitch(
            polish_row,
            text="LLM 精校（可选）",
            variable=self.polish_var,
            command=self._on_polish_toggle,
            font=self.font_small,
        )
        self.polish_switch.pack(side="left")
        ctk.CTkLabel(
            polish_row,
            text="OpenAI 兼容",
            font=self.font_tiny,
            text_color=self.MUTED,
        ).pack(side="right")

        ctk.CTkLabel(
            left,
            text="输出：Markdown · TXT · SRT · JSONL",
            font=self.font_tiny,
            text_color=self.MUTED,
        ).pack(anchor="w", padx=18, pady=(0, 12))

        # actions
        action = ctk.CTkFrame(left, fg_color="transparent")
        action.pack(fill="x", padx=16, pady=(0, 10))
        action.grid_columnconfigure(0, weight=1)
        action.grid_columnconfigure(1, weight=0)
        self.start_btn = ctk.CTkButton(
            action,
            text="开始转写",
            height=44,
            font=self.font_big_button,
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            command=self._start,
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.cancel_btn = ctk.CTkButton(
            action,
            text="取消",
            width=92,
            height=44,
            font=self.font_small,
            state="disabled",
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._cancel,
        )
        self.cancel_btn.grid(row=0, column=1, sticky="e")

        self.status_label = ctk.CTkLabel(
            left,
            text="就绪",
            font=self.font_small,
            text_color=self.MUTED,
            anchor="w",
            justify="left",
            wraplength=290,
        )
        self.status_label.pack(fill="x", padx=18, pady=(0, 4))

        self.out_label = ctk.CTkLabel(
            left,
            text="",
            font=self.font_tiny,
            text_color=self.MUTED,
            anchor="w",
            justify="left",
            wraplength=292,
        )
        self.out_label.pack(fill="x", padx=18, pady=(0, 8))

        nav = ctk.CTkFrame(left, fg_color="transparent")
        nav.pack(fill="x", padx=16, pady=(0, 16))
        nav.grid_columnconfigure(0, weight=1)
        nav.grid_columnconfigure(1, weight=1)
        self.history_btn = ctk.CTkButton(
            nav,
            text="历史稿件",
            height=34,
            font=self.font_small,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._show_history,
        )
        self.history_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.open_out_btn = ctk.CTkButton(
            nav,
            text="打开输出目录",
            height=34,
            font=self.font_small,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._open_output_folder,
        )
        self.open_out_btn.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        # right side
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=0)
        right.grid_rowconfigure(1, weight=1)

        qcard = ctk.CTkFrame(right, fg_color=self.CARD, corner_radius=18)
        qcard.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        qhead = ctk.CTkFrame(qcard, fg_color="transparent")
        qhead.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(qhead, text="任务队列", font=self.font_h2).pack(side="left")
        self.queue_count = ctk.CTkLabel(qhead, text="0 个文件", font=self.font_tiny, text_color=self.MUTED)
        self.queue_count.pack(side="left", padx=(10, 0))
        self.clear_btn = ctk.CTkButton(
            qhead,
            text="清理",
            width=66,
            height=28,
            font=self.font_tiny,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._clear_finished,
        )
        self.clear_btn.pack(side="right")
        self.queue_area = ctk.CTkScrollableFrame(qcard, height=172, fg_color="transparent")
        self.queue_area.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        self.empty_label = ctk.CTkLabel(
            self.queue_area,
            text="还没有文件\n拖入音频或视频开始",
            font=self.font_small,
            text_color=self.MUTED,
            justify="center",
        )
        self.empty_label.pack(pady=48)

        pcard = ctk.CTkFrame(right, fg_color=self.CARD, corner_radius=18)
        pcard.grid(row=1, column=0, sticky="nsew")
        phead = ctk.CTkFrame(pcard, fg_color="transparent")
        phead.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(phead, text="结果预览", font=self.font_h2).pack(side="left")
        self.open_job_btn = ctk.CTkButton(
            phead,
            text="打开文件夹",
            width=86,
            height=28,
            font=self.font_tiny,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._open_last_output,
        )
        self.open_job_btn.pack(side="right", padx=(6, 0))
        self.copy_btn = ctk.CTkButton(
            phead,
            text="复制",
            width=56,
            height=28,
            font=self.font_tiny,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=self._copy_preview,
        )
        self.copy_btn.pack(side="right")
        self.preview = ctk.CTkTextbox(
            pcard,
            wrap="word",
            font=self.font_preview,
            fg_color=self.CARD2,
            corner_radius=10,
            state="disabled",
        )
        self.preview.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._set_preview("转写完成后，文字稿会显示在这里。")

    def _register_dnd(self) -> None:
        # CTk's root is initialized through TkinterDnD.Tk (so tkdnd is loaded),
        # but the root itself is not a DnDWrapper; register the child widgets.
        widgets = [self.drop_zone, self.drop_title, self.drop_sub]
        for w in widgets:
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self._on_drop)
            except Exception as exc:
                logging.warning("dnd register failed on %s: %s", type(w).__name__, exc)

    def _set_icon(self) -> None:
        icon = APP_DIR / "assets" / "icon.ico"
        if icon.is_file():
            try:
                self.iconbitmap(default=str(icon))
            except Exception:
                logging.warning("icon load failed: %s", traceback.format_exc())

    def _apply_initial_state(self) -> None:
        self.engine_seg.set(ENGINE_TO_LABEL.get(self.config_data.get("engine", "local"), "本地模型"))
        self.lang_menu.set(LANG_TO_LABEL.get(self.config_data.get("language", "zh"), "中文"))
        self.polish_var.set(bool((self.config_data.get("polish") or {}).get("enabled")))
        self._update_theme_button()
        self._update_output_label()
        self._update_queue_ui()
        if self.config_data.get("engine") == "cloud":
            if not (self.config_data.get("cloud") or {}).get("api_key"):
                self._set_status("云端 API 模式：请先在设置中填写 API Key")
            else:
                self._set_status("就绪 · 云端 API 模式")
        else:
            self._set_status("就绪 · 本地 SenseVoiceSmall int8 离线识别")

    # ------------------------------------------------------------- UI helpers
    def _update_theme_button(self) -> None:
        mode = self.config_data.get("appearance", "dark")
        if mode == "system":
            text = "跟随系统"
        elif mode == "light":
            text = "浅色模式"
        else:
            text = "深色模式"
        self.theme_btn.configure(text=text)

    def _update_output_label(self) -> None:
        root = self.config_data.get("output_root", "")
        self.out_label.configure(text=f"输出：{shorten(root, 46)}")

    def _set_status(self, text: str) -> None:
        self.status_label.configure(text=text)

    def _set_preview(self, text: str) -> None:
        self._preview_text = text or ""
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", self._preview_text)
        self.preview.configure(state="disabled")

    def _copy_preview(self) -> None:
        if not self._preview_text:
            return
        self.clipboard_clear()
        self.clipboard_append(self._preview_text)
        self._set_status("已复制到剪贴板")

    def _update_queue_ui(self) -> None:
        n = len(self.jobs)
        self.queue_count.configure(text=f"{n} 个文件")
        if n:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(pady=48)
        removable = any(j.status in ("done", "error", "canceled") for j in self.jobs.values())
        self.clear_btn.configure(state="normal" if removable and not self.running else "disabled")

    def _on_engine_change(self, value: str) -> None:
        self.config_data["engine"] = ENGINE_LABELS.get(value, "local")
        app_config.save_config(self.config_data)
        if self.config_data["engine"] == "cloud":
            if not (self.config_data.get("cloud") or {}).get("api_key"):
                self._set_status("云端 API 模式：请先在设置中填写 API Key")
            else:
                self._set_status("云端 API 模式 · 音频会上传到所配置的服务")
        else:
            self._set_status("本地 SenseVoiceSmall int8 离线识别")

    def _on_lang_change(self, value: str) -> None:
        self.config_data["language"] = LANG_LABELS.get(value, "zh")
        app_config.save_config(self.config_data)

    def _on_polish_toggle(self) -> None:
        polish = self.config_data.setdefault("polish", {})
        polish["enabled"] = bool(self.polish_var.get())
        app_config.save_config(self.config_data)
        if polish["enabled"]:
            self._set_status(f"LLM 精校已开启（{polish.get('model', '')}）")
        else:
            self._set_status("LLM 精校已关闭")

    def _toggle_theme(self) -> None:
        current = self.config_data.get("appearance", "dark")
        if current == "system":
            current_effective = ctk.get_appearance_mode().lower()
            new = "light" if current_effective == "dark" else "dark"
        else:
            new = "light" if current == "dark" else "dark"
        self.config_data["appearance"] = new
        app_config.save_config(self.config_data)
        ctk.set_appearance_mode(new)
        self._update_theme_button()

    # ----------------------------------------------------------- file handling
    def _pick_files(self) -> None:
        if self.running:
            return
        files = filedialog.askopenfilenames(
            parent=self,
            title="选择音频或视频",
            filetypes=[
                ("媒体文件", " ".join(f"*{e}" for e in sorted(MEDIA_EXTS))),
                ("所有文件", "*.*"),
            ],
        )
        if files:
            self._add_paths([Path(f) for f in files])

    def _pick_folder(self) -> None:
        if self.running:
            return
        folder = filedialog.askdirectory(parent=self, title="选择包含媒体的文件夹")
        if folder:
            self._add_paths([Path(folder)])

    def _add_url(self) -> None:
        if self.running:
            return
        raw = self.url_entry.get().strip()
        if not raw:
            self._set_status("请先粘贴 B站 或 YouTube 链接")
            return
        url = core.normalize_url(raw)
        if not url:
            self._set_status("链接格式不够明确：请粘贴完整 http(s) 链接或 BV 号")
            return
        for j in self.jobs.values():
            if j.source_type == "url" and j.url == url and j.status in ("queued", "running", "error", "canceled"):
                self._set_status("这个链接已经在队列里了")
                return
        job = Job(uid=uuid.uuid4().hex, url=url, source_type="url")
        self.jobs[job.uid] = job
        self._make_row(job)
        self.url_entry.delete(0, "end")
        self._update_queue_ui()
        self._set_status("已添加链接，点击“开始转写”后下载")

    def _on_drop(self, event):
        if self.running:
            self._set_status("正在转写，暂不接受新文件")
            return getattr(event, "action", None) or "copy"
        try:
            raw = self.tk.splitlist(event.data)
        except Exception:
            raw = [event.data]
        self._add_paths([Path(p) for p in raw])
        return getattr(event, "action", None) or "copy"

    def _expand_paths(self, paths: list[Path]) -> list[Path]:
        out: list[Path] = []
        for p in paths:
            try:
                p = p.expanduser().resolve()
            except Exception:
                continue
            if p.is_dir():
                for root, _dirs, files in os.walk(p):
                    for name in sorted(files):
                        q = Path(root) / name
                        if q.suffix.lower() in MEDIA_EXTS:
                            out.append(q)
            elif p.is_file():
                out.append(p)
        return out

    def _add_paths(self, paths: list[Path]) -> None:
        if self.running:
            return
        expanded = self._expand_paths(paths)
        active = {
            j.path.resolve()
            for j in self.jobs.values()
            if j.path is not None and j.status in ("queued", "running", "error", "canceled")
        }
        added = 0
        skipped = 0
        for path in expanded:
            try:
                rp = path.resolve()
            except Exception:
                continue
            if rp in active:
                skipped += 1
                continue
            job = Job(uid=uuid.uuid4().hex, path=rp, source_type="file")
            self.jobs[job.uid] = job
            self._make_row(job)
            active.add(rp)
            added += 1
        self._update_queue_ui()
        if added:
            self._set_status(f"已添加 {added} 个文件" + (f"，跳过 {skipped} 个重复项" if skipped else ""))
        elif skipped:
            self._set_status(f"这 {skipped} 个文件已在队列中")

    def _make_row(self, job: Job) -> None:
        row = ctk.CTkFrame(self.queue_area, fg_color="transparent")
        row.pack(fill="x", padx=2, pady=(2, 6))
        row.grid_columnconfigure(0, weight=1)
        name = ctk.CTkLabel(row, text=shorten(job.display_name, 44), anchor="w", font=self.font_body)
        name.grid(row=0, column=0, sticky="w")
        status = ctk.CTkLabel(
            row,
            text=self.STATUS_TEXTS.get(job.status, job.status),
            width=60,
            anchor="e",
            font=self.font_small,
            text_color=self.STATUS_COLORS.get(job.status, self.MUTED),
        )
        status.grid(row=0, column=1, padx=(8, 8), sticky="e")
        bar = ctk.CTkProgressBar(row, width=150, height=8, corner_radius=4, progress_color=self.ACCENT)
        bar.grid(row=0, column=2, sticky="e")
        bar.set(0)
        detail = ctk.CTkLabel(row, text="等待开始", anchor="w", font=self.font_tiny, text_color=self.MUTED)
        detail.grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self.rows[job.uid] = {"frame": row, "name": name, "status": status, "bar": bar, "detail": detail}

    def _row(self, uid: str) -> dict | None:
        return self.rows.get(uid)

    def _set_row(self, uid: str, status: str, progress: float | None = None, detail: str | None = None) -> None:
        row = self._row(uid)
        if not row:
            return
        row["status"].configure(
            text=self.STATUS_TEXTS.get(status, status),
            text_color=self.STATUS_COLORS.get(status, self.MUTED),
        )
        if progress is not None:
            row["bar"].set(max(0.0, min(1.0, progress)))
        if detail is not None:
            row["detail"].configure(text=detail)

    def _clear_finished(self) -> None:
        if self.running:
            return
        removed = 0
        for uid, job in list(self.jobs.items()):
            if job.status not in ("done", "error", "canceled"):
                continue
            row = self.rows.pop(uid, None)
            if row:
                row["frame"].destroy()
            del self.jobs[uid]
            removed += 1
        self._update_queue_ui()
        if removed:
            self._set_status(f"已清理 {removed} 个任务")

    # --------------------------------------------------------------- run logic
    def _current_engine(self) -> str:
        return self.config_data.get("engine", "local") or "local"

    def _validate_start(self, batch: list[Job]) -> bool:
        if any(j.source_type == "url" for j in batch):
            try:
                core.ensure_ytdlp()
            except Exception as exc:
                messagebox.showerror("yt-dlp", str(exc), parent=self)
                return False
        if self._current_engine() == "cloud":
            cloud = self.config_data.get("cloud") or {}
            if not (cloud.get("api_key") or "").strip():
                messagebox.showwarning("云端 API", "请先在设置中填写云端 API Key。", parent=self)
                self._open_settings()
                return False
            if not (cloud.get("base_url") or "").strip():
                messagebox.showwarning("云端 API", "请先在设置中填写云端 API 地址。", parent=self)
                self._open_settings()
                return False
        else:
            try:
                core.find_model()
            except Exception as exc:
                messagebox.showerror("本地模型", str(exc), parent=self)
                return False
        polish = self.config_data.get("polish") or {}
        if polish.get("enabled"):
            if not str(polish.get("base_url") or "").strip() or not str(polish.get("model") or "").strip():
                messagebox.showwarning(
                    "LLM 精校",
                    "请先在设置中填写精校 LLM 的 Base URL 和模型名。",
                    parent=self,
                )
                self._open_settings()
                return False
        try:
            core.find_ffmpeg(self.config_data.get("ffmpeg_path", ""))
        except Exception as exc:
            messagebox.showerror("ffmpeg", str(exc), parent=self)
            return False
        return True

    def _start(self) -> None:
        if self.running:
            return
        batch: list[Job] = []
        for job in self.jobs.values():
            if job.status in ("queued", "error", "canceled"):
                job.status = "queued"
                job.progress = 0.0
                job.message = ""
                self._set_row(job.uid, "queued", 0.0, "等待开始")
                batch.append(job)
        if not batch:
            self._set_status("队列中没有待转写文件")
            self.bell()
            return
        if not self._validate_start(batch):
            return

        self.running = True
        self.stop_event.clear()
        self.start_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.clear_btn.configure(state="disabled")
        self.add_files_btn.configure(state="disabled")
        self.add_folder_btn.configure(state="disabled")
        self.url_entry.configure(state="disabled")
        self.url_btn.configure(state="disabled")
        self._set_status(f"开始处理 {len(batch)} 个文件…")

        cfg = copy.deepcopy(self.config_data)
        engine = self._current_engine()
        lang = cfg.get("language", "zh")
        self.worker = threading.Thread(target=self._worker, args=(batch, engine, lang, cfg), daemon=True)
        self.worker.start()

    def _cancel(self) -> None:
        if not self.running:
            return
        self.stop_event.set()
        self.cancel_btn.configure(state="disabled")
        self._set_status("正在取消…")

    def _emit_progress(self, uid: str, fraction: float, message: str) -> None:
        self.event_queue.put(("progress", uid, fraction, message))

    def _worker(self, batch: list[Job], engine: str, lang: str, cfg: dict) -> None:
        polish_cfg = cfg.get("polish") or {}
        polish_enabled = bool(polish_cfg.get("enabled"))
        try:
            ffmpeg = core.find_ffmpeg(cfg.get("ffmpeg_path", ""))
            out_root = Path(cfg.get("output_root", ""))
            out_root.mkdir(parents=True, exist_ok=True)
            local = core.LocalEngine() if engine == "local" else None
            cloud = None
            if engine == "cloud":
                c = cfg.get("cloud") or {}
                cloud = core.CloudEngine(
                    c.get("base_url", ""), c.get("api_key", ""), c.get("model", "whisper-1"), c.get("timeout", 600)
                )
            download_cfg = cfg.get("download") or {}
        except Exception as exc:  # configuration/setup error
            logging.exception("worker init failed")
            for job in batch:
                self.event_queue.put(("error", job.uid, str(exc)))
            self.event_queue.put(("worker_done",))
            return

        for job in batch:
            if self.stop_event.is_set():
                break
            self.event_queue.put(("job", job.uid, "running", 0.0, "准备中…"))
            workdir = out_root / ".work" / job.uid
            try:
                workdir.mkdir(parents=True, exist_ok=True)
                wav = workdir / "audio_16k.wav"
                is_url = job.source_type == "url"
                info: dict = {}
                if is_url:
                    self._emit_progress(job.uid, 0.01, "下载音频…")

                    def dl_progress(f, m, u=job.uid):
                        self._emit_progress(u, 0.01 + 0.11 * f, m)

                    source_path, info = core.download_url(
                        job.url,
                        workdir,
                        progress=dl_progress,
                        cancel=self.stop_event,
                        cookies_file=(download_cfg.get("cookies_file") or "").strip(),
                        cookies_from_browser=(download_cfg.get("cookies_from_browser") or "").strip(),
                    )
                    job.title = str(info.get("title") or job.url)
                    job.uploader = str(info.get("uploader") or info.get("channel") or "")
                    try:
                        job.duration = float(info.get("duration") or 0.0)
                    except (TypeError, ValueError):
                        job.duration = 0.0
                    self.event_queue.put(("job_info", job.uid, job.title, job.uploader))
                    self._emit_progress(job.uid, 0.12, "提取音频…")
                    base_frac = 0.14
                else:
                    source_path = job.path
                    if source_path is None:
                        raise RuntimeError("任务没有可用的本地文件。")
                    base_frac = 0.03

                if self.stop_event.is_set():
                    raise core.CancelledError()
                duration = core.to_wav(source_path, wav, ffmpeg)
                if self.stop_event.is_set():
                    raise core.CancelledError()
                if engine == "local":
                    engine_start = base_frac + 0.02
                    engine_end = 0.90 if polish_enabled else 0.95
                    result = local.transcribe(
                        wav,
                        lang,
                        progress=lambda f, m, u=job.uid, s=engine_start, e=engine_end: self._emit_progress(
                            u, s + (e - s) * f, m
                        ),
                        cancel=self.stop_event,
                    )
                else:
                    mp3 = workdir / "audio.mp3"
                    self._emit_progress(job.uid, base_frac + 0.02, "压缩音频…")
                    core.to_mp3(wav, mp3, ffmpeg)
                    if self.stop_event.is_set():
                        raise core.CancelledError()
                    engine_start = base_frac + 0.04
                    engine_end = 0.90 if polish_enabled else 0.95
                    result = cloud.transcribe(
                        mp3,
                        duration,
                        lang,
                        progress=lambda f, m, u=job.uid, s=engine_start, e=engine_end: self._emit_progress(
                            u, s + (e - s) * f, m
                        ),
                        cancel=self.stop_event,
                    )
                if self.stop_event.is_set():
                    raise core.CancelledError()

                raw_segs = [dict(s) for s in result.segments]
                final_segs = raw_segs
                polish_status = "off"
                polish_engine = ""
                polish_note = ""
                if polish_enabled:
                    polish_engine = str(polish_cfg.get("model") or "")
                    self._emit_progress(job.uid, 0.90, "LLM 精校中…")
                    try:
                        final_segs, _pinfo = core.polish_segments(
                            raw_segs,
                            polish_cfg,
                            progress=lambda f, m, u=job.uid: self._emit_progress(u, 0.90 + 0.08 * f, m),
                            cancel=self.stop_event,
                        )
                        polish_status = "ok"
                    except core.CancelledError:
                        raise
                    except Exception as exc:
                        logging.exception("LLM polish failed")
                        polish_status = "failed"
                        polish_engine = str(polish_cfg.get("model") or "")
                        polish_note = f"LLM 精校失败，已保留原始稿：{shorten(str(exc), 70)}"
                if self.stop_event.is_set():
                    raise core.CancelledError()
                self._emit_progress(job.uid, 0.985, "写入文件…")

                if is_url:
                    base_id, page_url, platform = core.url_identity(info, job.url)
                    source_key = page_url
                    source_name = job.title or job.url
                    title = job.title or base_id
                    uploader = job.uploader
                    source_type = "url"
                    source_url = page_url
                    source_path_value = ""
                else:
                    base_id = job.path.stem
                    source_key = str(job.path.resolve())
                    source_name = job.path.name
                    title = job.path.stem
                    uploader = ""
                    source_type = "local"
                    source_url = ""
                    platform = ""
                    source_path_value = source_key
                ident = core.allocate_id(out_root, base_id, source_key)
                asr_engine = "SenseVoice（本地）" if engine == "local" else f"云端 API（{result.model or cloud.model}）"
                meta = {
                    "id": ident,
                    "title": title,
                    "uploader": uploader,
                    "duration": duration,
                    "url": source_url,
                    "source_type": source_type,
                    "source_platform": platform,
                    "source_path": source_path_value,
                    "source_name": source_name,
                    "language": result.language or lang,
                    "asr_engine": asr_engine,
                    "engine": engine,
                    "quality": "LLM精校" if polish_status == "ok" else "原始ASR",
                    "has_timestamps": result.has_timestamps,
                    "polish_status": polish_status,
                    "polish_engine": polish_engine,
                }
                if polish_status == "failed":
                    meta["polish_error"] = polish_note
                meta = core.write_outputs(out_root, meta, final_segs, raw_segs if polish_enabled else None)
                core.update_index(out_root)
                job.output_dir = str(out_root / ident)
                self.event_queue.put(("done", job.uid, job.output_dir, ident, polish_note))
            except core.CancelledError:
                self.event_queue.put(("canceled", job.uid))
            except Exception as exc:
                logging.exception("transcription failed: %s", job.display_name)
                self.event_queue.put(("error", job.uid, str(exc)))
            finally:
                shutil.rmtree(workdir, ignore_errors=True)
                try:
                    (out_root / ".work").rmdir()
                except OSError:
                    pass
        self.event_queue.put(("worker_done",))

    def _poll_events(self) -> None:
        try:
            while True:
                ev = self.event_queue.get_nowait()
                self._handle_event(ev)
        except queue.Empty:
            pass
        except Exception:
            logging.exception("event handling failed")
        if self.winfo_exists():
            self.after(100, self._poll_events)

    def _handle_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "job":
            _, uid, status, progress, message = ev
            job = self.jobs.get(uid)
            if job and status == "running":
                self._set_row(uid, "running", progress, message)
        elif kind == "job_info":
            _, uid, title, uploader = ev
            job = self.jobs.get(uid)
            if job:
                job.title = title
                job.uploader = uploader
                row = self._row(uid)
                if row:
                    row["name"].configure(text=shorten(title or job.display_name, 44))
                self._set_status(f"已识别链接：{shorten(title, 40)}")
        elif kind == "progress":
            _, uid, fraction, message = ev
            if uid in self.jobs:
                self._set_row(uid, "running", fraction, message)
        elif kind == "done":
            _, uid, out_dir, ident = ev[:4]
            note = ev[4] if len(ev) > 4 else ""
            job = self.jobs.get(uid)
            if job:
                job.status = "done"
                job.progress = 1.0
                job.output_dir = out_dir
                self._last_completed_dir = out_dir
                detail = shorten(note, 90) if note else f"已保存：{shorten(out_dir, 60)}"
                self._set_row(uid, "done", 1.0, detail)
                txt = Path(out_dir) / f"{ident}_语音稿.txt"
                try:
                    text = txt.read_text(encoding="utf-8")
                except Exception:
                    text = ""
                self._set_preview(shorten(text, 20000))
                self._set_status(f"完成：{job.display_name}")
        elif kind == "error":
            _, uid, message = ev
            job = self.jobs.get(uid)
            if job:
                job.status = "error"
                job.message = message
            self._set_row(uid, "error", None, shorten(message, 90))
            self._set_status(f"失败：{shorten(message, 50)}")
            logging.error("job error %s: %s", uid, message)
        elif kind == "canceled":
            _, uid = ev
            job = self.jobs.get(uid)
            if job:
                job.status = "canceled"
            self._set_row(uid, "canceled", None, "已取消")
            self._set_status("已取消当前任务")
        elif kind == "worker_done":
            self.running = False
            self.worker = None
            self.stop_event.clear()
            self.start_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            self.add_files_btn.configure(state="normal")
            self.add_folder_btn.configure(state="normal")
            self.url_entry.configure(state="normal")
            self.url_btn.configure(state="normal")
            self._update_queue_ui()
            done = sum(1 for j in self.jobs.values() if j.status == "done")
            err = sum(1 for j in self.jobs.values() if j.status == "error")
            canceled = sum(1 for j in self.jobs.values() if j.status == "canceled")
            queued = sum(1 for j in self.jobs.values() if j.status == "queued")
            if queued:
                self._set_status(f"已停止：完成 {done}，失败 {err}，剩余 {queued} 个排队")
            elif err:
                self._set_status(f"结束：完成 {done}，失败 {err}")
            elif canceled:
                self._set_status(f"已取消：完成 {done}，取消 {canceled}")
            else:
                self._set_status(f"全部完成：{done} 个文件")

    # ------------------------------------------------------------- output ops
    def _open_output_folder(self) -> None:
        root = Path(self.config_data.get("output_root", ""))
        try:
            root.mkdir(parents=True, exist_ok=True)
            os.startfile(str(root))
        except Exception as exc:
            messagebox.showerror("打开目录失败", str(exc), parent=self)

    def _open_last_output(self) -> None:
        if self._last_completed_dir:
            try:
                os.startfile(self._last_completed_dir)
                return
            except Exception:
                logging.exception("open output failed")
        self._open_output_folder()

    # ---------------------------------------------------------------- settings
    def _open_settings(self) -> None:
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        win = ctk.CTkToplevel(self)
        self._settings_win = win
        win.title("设置")
        win.geometry(self._centered_geometry(760, 740))
        win.resizable(False, False)
        win.transient(self)
        win.grab_set()

        def close() -> None:
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()
            self._settings_win = None

        win.protocol("WM_DELETE_WINDOW", close)

        bottom = ctk.CTkFrame(win, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=22, pady=(8, 14))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(side="top", fill="both", expand=True, padx=18, pady=(14, 6))

        def add_row(form, r: int, label: str, widget, button=None):
            ctk.CTkLabel(form, text=label, font=self.font_small).grid(row=r, column=0, sticky="w", padx=(14, 10), pady=8)
            widget.grid(row=r, column=1, sticky="ew", padx=(0, 8 if button else 14), pady=8)
            if button:
                button.grid(row=r, column=2, sticky="e", padx=(0, 14), pady=8)

        ctk.CTkLabel(body, text="本地与输出", font=self.font_h3).pack(anchor="w")
        form = ctk.CTkFrame(body, fg_color=self.CARD, corner_radius=14)
        form.pack(fill="x", pady=(8, 14))
        form.grid_columnconfigure(1, weight=1)

        out_entry = ctk.CTkEntry(form, font=self.font_small)
        out_entry.insert(0, self.config_data.get("output_root", ""))
        out_btn = ctk.CTkButton(form, text="浏览", width=64, height=30, font=self.font_tiny, command=lambda: self._browse_dir(out_entry))
        add_row(form, 0, "输出目录", out_entry, out_btn)

        ff_entry = ctk.CTkEntry(form, font=self.font_small, placeholder_text="留空自动从 PATH 查找")
        ff_entry.insert(0, self.config_data.get("ffmpeg_path", ""))
        ff_btn = ctk.CTkButton(form, text="浏览", width=64, height=30, font=self.font_tiny, command=lambda: self._browse_ffmpeg(ff_entry))
        add_row(form, 1, "ffmpeg.exe", ff_entry, ff_btn)

        ctk.CTkLabel(body, text="云端 API（可选）", font=self.font_h3).pack(anchor="w", pady=(0, 4))
        cloud_form = ctk.CTkFrame(body, fg_color=self.CARD, corner_radius=14)
        cloud_form.pack(fill="x", pady=(8, 14))
        cloud_form.grid_columnconfigure(1, weight=1)
        cloud = self.config_data.get("cloud") or {}

        url_entry = ctk.CTkEntry(cloud_form, font=self.font_small)
        url_entry.insert(0, cloud.get("base_url", "https://api.openai.com/v1"))
        add_row(cloud_form, 0, "Base URL", url_entry)
        key_entry = ctk.CTkEntry(cloud_form, font=self.font_small, show="●")
        key_entry.insert(0, cloud.get("api_key", ""))
        add_row(cloud_form, 1, "API Key", key_entry)
        model_entry = ctk.CTkEntry(cloud_form, font=self.font_small)
        model_entry.insert(0, cloud.get("model", "whisper-1"))
        add_row(cloud_form, 2, "模型", model_entry)
        timeout_entry = ctk.CTkEntry(cloud_form, font=self.font_small, width=100)
        timeout_entry.insert(0, str(cloud.get("timeout", 600)))
        add_row(cloud_form, 3, "超时（秒）", timeout_entry)
        ctk.CTkLabel(
            cloud_form,
            text="云端模式下音频会上传到 Base URL；不使用时不联网。API Key 仅保存在本机 config.json。",
            font=self.font_tiny,
            text_color=self.MUTED,
            justify="left",
            wraplength=600,
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 12))

        ctk.CTkLabel(body, text="链接下载（yt-dlp）", font=self.font_h3).pack(anchor="w", pady=(0, 4))
        dl_form = ctk.CTkFrame(body, fg_color=self.CARD, corner_radius=14)
        dl_form.pack(fill="x", pady=(8, 14))
        dl_form.grid_columnconfigure(1, weight=1)
        dl = self.config_data.get("download") or {}
        cookies_entry = ctk.CTkEntry(dl_form, font=self.font_small, placeholder_text="可选：cookies.txt 路径")
        cookies_entry.insert(0, dl.get("cookies_file", ""))
        cookies_btn = ctk.CTkButton(
            dl_form,
            text="浏览",
            width=64,
            height=30,
            font=self.font_tiny,
            command=lambda: self._browse_file(cookies_entry, "选择 cookies.txt", [("cookies.txt", "*.txt"), ("所有文件", "*.*")]),
        )
        add_row(dl_form, 0, "Cookies 文件", cookies_entry, cookies_btn)
        browser_entry = ctk.CTkEntry(dl_form, font=self.font_small, placeholder_text="例如 chrome / edge / firefox（可留空）")
        browser_entry.insert(0, dl.get("cookies_from_browser", ""))
        add_row(dl_form, 1, "从浏览器读取", browser_entry)
        ctk.CTkLabel(
            dl_form,
            text="B站通常不需要登录；YouTube 遇到“确认你不是机器人”时，填写 cookies.txt 或浏览器名称。",
            font=self.font_tiny,
            text_color=self.MUTED,
            justify="left",
            wraplength=600,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 12))

        ctk.CTkLabel(body, text="LLM 精校（可选）", font=self.font_h3).pack(anchor="w", pady=(0, 4))
        polish_form = ctk.CTkFrame(body, fg_color=self.CARD, corner_radius=14)
        polish_form.pack(fill="x", pady=(8, 14))
        polish_form.grid_columnconfigure(1, weight=1)
        polish = self.config_data.get("polish") or {}
        polish_enabled_var = tk.BooleanVar(value=bool(polish.get("enabled")))
        polish_switch = ctk.CTkSwitch(
            polish_form,
            text="启用 LLM 精校",
            variable=polish_enabled_var,
            font=self.font_small,
        )
        polish_switch.grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 2))
        p_base_entry = ctk.CTkEntry(polish_form, font=self.font_small)
        p_base_entry.insert(0, polish.get("base_url", "http://127.0.0.1:11434/v1"))
        add_row(polish_form, 1, "Base URL", p_base_entry)
        p_model_entry = ctk.CTkEntry(polish_form, font=self.font_small)
        p_model_entry.insert(0, polish.get("model", "qwen2.5:3b"))
        add_row(polish_form, 2, "模型", p_model_entry)
        p_key_entry = ctk.CTkEntry(polish_form, font=self.font_small, show="●")
        p_key_entry.insert(0, polish.get("api_key", ""))
        add_row(polish_form, 3, "API Key（本地可留空）", p_key_entry)
        p_timeout_entry = ctk.CTkEntry(polish_form, font=self.font_small, width=100)
        p_timeout_entry.insert(0, str(polish.get("timeout", 600)))
        add_row(polish_form, 4, "超时（秒）", p_timeout_entry)

        test_label = ctk.CTkLabel(
            polish_form,
            text="",
            font=self.font_tiny,
            text_color=self.MUTED,
            anchor="w",
            justify="left",
            wraplength=560,
        )
        test_label.grid(row=5, column=1, sticky="w", padx=(0, 14), pady=(0, 2))

        def _polish_test_cfg() -> dict:
            try:
                pto = int(p_timeout_entry.get().strip() or "60")
            except ValueError:
                pto = 60
            return {
                "base_url": p_base_entry.get().strip(),
                "api_key": p_key_entry.get().strip(),
                "model": p_model_entry.get().strip(),
                "timeout": max(10, pto),
            }

        test_queue: queue.Queue = queue.Queue()

        def test_poll() -> None:
            if not win.winfo_exists():
                return
            try:
                kind, msg = test_queue.get_nowait()
            except queue.Empty:
                win.after(200, test_poll)
                return
            if kind == "ok":
                test_label.configure(text=f"连接成功：{shorten(msg, 80)}", text_color=self.GREEN)
            else:
                test_label.configure(text=f"连接失败：{shorten(msg, 120)}", text_color=self.RED)

        def test_connection() -> None:
            cfg_test = _polish_test_cfg()
            if not cfg_test["base_url"] or not cfg_test["model"]:
                test_label.configure(text="请先填写 Base URL 和模型名。", text_color=self.AMBER)
                return
            test_label.configure(text="测试中…", text_color=self.MUTED)

            def run() -> None:
                try:
                    out = core.llm_ping(cfg_test, timeout=min(60, int(cfg_test["timeout"])))
                    test_queue.put(("ok", out))
                except Exception as exc:
                    test_queue.put(("err", str(exc)))

            threading.Thread(target=run, daemon=True).start()
            win.after(200, test_poll)

        test_btn = ctk.CTkButton(
            polish_form,
            text="测试连接",
            width=90,
            height=28,
            font=self.font_tiny,
            command=test_connection,
        )
        test_btn.grid(row=5, column=0, sticky="w", padx=14, pady=(0, 2))
        ctk.CTkLabel(
            polish_form,
            text="本地可用 Ollama / LM Studio / llama.cpp（OpenAI 兼容）。Ollama 示例：模型 qwen2.5:3b，Base URL http://127.0.0.1:11434/v1，API Key 留空。",
            font=self.font_tiny,
            text_color=self.MUTED,
            justify="left",
            wraplength=600,
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 12))

        ctk.CTkLabel(body, text="外观", font=self.font_h3).pack(anchor="w")
        appearance_frame = ctk.CTkFrame(body, fg_color=self.CARD, corner_radius=14)
        appearance_frame.pack(fill="x", pady=(8, 14))
        appear_var = tk.StringVar(value=APPEARANCE_TO_LABEL.get(self.config_data.get("appearance", "dark"), "深色"))
        appear_menu = ctk.CTkOptionMenu(
            appearance_frame, values=list(APPEARANCE_LABELS.keys()), variable=appear_var, font=self.font_small, width=150
        )
        appear_menu.pack(anchor="w", padx=14, pady=10)

        ctk.CTkLabel(
            body,
            text="本地模型：SenseVoiceSmall int8（已内置，可离线运行）",
            font=self.font_tiny,
            text_color=self.MUTED,
        ).pack(anchor="w", pady=(0, 10))

        def save() -> None:
            out_root = out_entry.get().strip()
            if not out_root:
                messagebox.showerror("设置", "输出目录不能为空。", parent=win)
                return
            try:
                Path(out_root).expanduser().mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                messagebox.showerror("设置", f"输出目录不可用：{exc}", parent=win)
                return
            try:
                timeout = int(timeout_entry.get().strip() or "600")
            except ValueError:
                messagebox.showerror("设置", "超时必须是整数秒。", parent=win)
                return
            try:
                ptimeout = int(p_timeout_entry.get().strip() or "600")
            except ValueError:
                messagebox.showerror("设置", "精校超时必须是整数秒。", parent=win)
                return
            self.config_data["output_root"] = str(Path(out_root).expanduser())
            self.config_data["ffmpeg_path"] = ff_entry.get().strip()
            self.config_data["cloud"] = {
                "base_url": url_entry.get().strip() or "https://api.openai.com/v1",
                "api_key": key_entry.get().strip(),
                "model": model_entry.get().strip() or "whisper-1",
                "timeout": max(10, timeout),
            }
            self.config_data["download"] = {
                "cookies_file": cookies_entry.get().strip(),
                "cookies_from_browser": browser_entry.get().strip(),
            }
            self.config_data["polish"] = {
                "enabled": bool(polish_enabled_var.get()),
                "base_url": p_base_entry.get().strip() or "http://127.0.0.1:11434/v1",
                "api_key": p_key_entry.get().strip(),
                "model": p_model_entry.get().strip() or "qwen2.5:3b",
                "timeout": max(10, ptimeout),
            }
            self.config_data["appearance"] = APPEARANCE_LABELS.get(appear_var.get(), "dark")
            app_config.save_config(self.config_data)
            ctk.set_appearance_mode(self.config_data["appearance"])
            self.polish_var.set(bool(self.config_data["polish"]["enabled"]))
            self._update_theme_button()
            self._update_output_label()
            close()

        ctk.CTkButton(bottom, text="保存", width=110, height=38, font=self.font_body, command=save).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            bottom,
            text="取消",
            width=90,
            height=38,
            font=self.font_body,
            fg_color="transparent",
            border_width=1,
            border_color=self.BORDER,
            hover_color=("gray85", "gray24"),
            command=close,
        ).pack(side="right")

    def _browse_file(self, entry: ctk.CTkEntry, title: str, filetypes: list[tuple[str, str]]) -> None:
        path = filedialog.askopenfilename(parent=self._settings_win or self, title=title, filetypes=filetypes)
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    def _browse_dir(self, entry: ctk.CTkEntry) -> None:
        folder = filedialog.askdirectory(parent=self._settings_win or self, initialdir=entry.get().strip() or None)
        if folder:
            entry.delete(0, "end")
            entry.insert(0, folder)

    def _browse_ffmpeg(self, entry: ctk.CTkEntry) -> None:
        path = filedialog.askopenfilename(
            parent=self._settings_win or self,
            title="选择 ffmpeg.exe",
            filetypes=[("ffmpeg.exe", "ffmpeg.exe"), ("可执行文件", "*.exe"), ("所有文件", "*.*")],
        )
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    # ----------------------------------------------------------------- history
    def _show_history(self) -> None:
        if self._hist_win is not None and self._hist_win.winfo_exists():
            self._hist_win.lift()
            return
        win = ctk.CTkToplevel(self)
        self._hist_win = win
        win.title("历史稿件")
        win.geometry(self._centered_geometry(960, 640))
        win.transient(self)

        def close() -> None:
            win.destroy()
            self._hist_win = None

        win.protocol("WM_DELETE_WINDOW", close)

        top = ctk.CTkFrame(win, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(top, text="历史稿件", font=self.font_h2).pack(side="left")
        open_btn = ctk.CTkButton(top, text="打开文件夹", width=90, height=30, font=self.font_tiny, state="disabled")
        open_btn.pack(side="right")
        ctk.CTkButton(top, text="关闭", width=64, height=30, font=self.font_tiny, command=close).pack(side="right", padx=(0, 8))

        content = ctk.CTkFrame(win, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        content.grid_columnconfigure(1, weight=1)
        content.grid_rowconfigure(0, weight=1)
        list_frame = ctk.CTkScrollableFrame(content, width=300)
        list_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        preview = ctk.CTkTextbox(content, wrap="word", font=self.font_preview, state="disabled")
        preview.grid(row=0, column=1, sticky="nsew")

        def set_text(text: str) -> None:
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", text)
            preview.configure(state="disabled")

        def open_dir(d: Path) -> None:
            try:
                os.startfile(str(d))
            except Exception as exc:
                messagebox.showerror("打开失败", str(exc), parent=win)

        items = core.load_items(Path(self.config_data.get("output_root", "")))
        if not items:
            ctk.CTkLabel(list_frame, text="暂无历史稿件", font=self.font_small, text_color=self.MUTED).pack(pady=30)
            return

        def choose(item: dict) -> None:
            d = Path(self.config_data.get("output_root", "")) / item["_dir"]
            txt_name = (item.get("files") or {}).get("txt") or f"{item['id']}_语音稿.txt"
            try:
                text = (d / txt_name).read_text(encoding="utf-8")
            except Exception as exc:
                text = f"无法读取稿件：{exc}"
            set_text(shorten(text, 20000))
            open_btn.configure(state="normal", command=lambda d=d: open_dir(d))

        for item in items:
            title = item.get("title") or item.get("id")
            sub = f"{item['id']} · {core.mmss(item.get('duration', 0))} · {item.get('quality', '原始ASR')}"
            text = f"{title}\n{sub}"
            btn = ctk.CTkButton(
                list_frame,
                text=text,
                anchor="w",
                height=50,
                font=self.font_small,
                command=lambda it=item: choose(it),
            )
            btn.pack(fill="x", pady=4)

    # -------------------------------------------------------------------- close
    def _on_close(self) -> None:
        if self.running:
            if not messagebox.askyesno("确认退出", "正在转写，确定要退出吗？", parent=self):
                return
            self.stop_event.set()
        self.destroy()


def main() -> int:
    try:
        app = App()
        if "--smoke-test" in sys.argv:
            app.withdraw()
            app.after(800, app.destroy)
        app.mainloop()
        return 0
    except Exception:
        logging.exception("startup failed")
        try:
            messagebox.showerror("启动失败", f"程序启动失败，详情见：\n{LOG_PATH}")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
