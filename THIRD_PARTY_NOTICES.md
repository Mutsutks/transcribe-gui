# Third-Party Notices

This project uses the following third-party components. The portable release
package includes the corresponding runtime files and license texts; the source
repository does not redistribute the model or Python runtime.

| Component | Used for | Upstream |
|---|---|---|
| Python 3.12 | embedded runtime in the portable release | https://www.python.org/ |
| FFmpeg | audio extraction and format conversion | https://ffmpeg.org/ |
| SenseVoiceSmall (sherpa-onnx export) | local speech recognition model | https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17 |
| sherpa-onnx | local speech recognition runtime | https://github.com/k2-fsa/sherpa-onnx |
| CustomTkinter | desktop GUI widgets | https://github.com/TomSchimansky/CustomTkinter |
| tkinterdnd2 | drag-and-drop support | https://github.com/petronny/tkinterdnd2 |
| yt-dlp | Bilibili / YouTube URL download | https://github.com/yt-dlp/yt-dlp |
| numpy | numerical arrays | https://numpy.org/ |
| Pillow | image handling for CustomTkinter | https://python-pillow.org/ |

The FunASR/SenseVoice model repository points to the FunASR license
(MIT); see `models/LICENSE` and `models/FUNASR_LICENSE` in the portable
package. FFmpeg is distributed under its own license; see `ffmpeg/LICENSE`
and `ffmpeg/README.txt` in the portable package. Other bundled Python packages
keep their distribution metadata and license files under `vendor/` and
`runtime/Lib/site-packages/`.

The app's own source code is licensed under the MIT License in `LICENSE`.
