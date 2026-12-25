#!/usr/bin/env python3
"""Download the local SenseVoiceSmall int8 model into models/."""
from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from pathlib import Path

REPO = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
FILES = {
    "model.int8.onnx": 100_000_000,
    "tokens.txt": 100_000,
    "LICENSE": 50,
}
MIRRORS = (
    "https://huggingface.co",
    "https://hf-mirror.com",
)
UA = "TranscribeGui-ModelDownloader/1.0"


def download(mirror: str, name: str, dest: Path) -> None:
    url = f"{mirror}/{REPO}/resolve/main/{name}"
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"下载 {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        last_pct = -1
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            got += len(chunk)
            if total:
                pct = int(got * 100 / total)
                if pct != last_pct and pct % 5 == 0:
                    print(f"\r  {pct:3d}%  {got / 1048576:.1f}/{total / 1048576:.1f} MB", end="", flush=True)
                    last_pct = pct
    if total and got != total:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"下载不完整：{got}/{total} 字节")
    os.replace(tmp, dest)
    print(f"\n完成：{dest}（{dest.stat().st_size / 1048576:.1f} MB）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent.parent / "models"))
    args = ap.parse_args()
    target_dir = Path(args.dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    for name, min_size in FILES.items():
        dest = target_dir / name
        if dest.is_file() and dest.stat().st_size >= min_size:
            print(f"已存在，跳过：{dest}（{dest.stat().st_size / 1048576:.1f} MB）")
            continue
        last_exc: Exception | None = None
        for mirror in MIRRORS:
            try:
                download(mirror, name, dest)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                print(f"镜像失败：{mirror}：{exc}", file=sys.stderr)
        if last_exc is not None:
            raise last_exc
    print("模型就绪。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
