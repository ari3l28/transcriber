<<<<<<< HEAD
"""
Audio / Video Transcriber
-------------------------
Dependencies:
    pip install faster-whisper tkinterdnd2 moviepy google-genai pyinstaller

PyInstaller build command (see bottom of file).
"""
#testtttttttttttt

import os
import sys
import threading
import tempfile
import tkinter as tk
from tkinter import filedialog, scrolledtext, messagebox, ttk

# DPI fix for Windows
try:
    from ctypes import windll
    windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    import tkinter as tk
    tk.Tk().withdraw()
    messagebox.showerror("Missing Dependency", "Please install tkinterdnd2:\n  pip install tkinterdnd2")
    sys.exit(1)

try:
    from faster_whisper import WhisperModel
except ImportError:
    import tkinter as tk
    tk.Tk().withdraw()
    messagebox.showerror("Missing Dependency", "Please install faster-whisper:\n  pip install faster-whisper")
    sys.exit(1)

SUPPORTED_EXTENSIONS = {".mp4", ".mkv", ".mp3", ".wav", ".m4a", ".avi", ".mov", ".flac", ".ogg"}

# ---------------------------------------------------------------------------
# Audio extraction
# ---------------------------------------------------------------------------

def extract_audio_to_wav(input_path: str) -> str:
    tmp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp_wav.close()
    out_path = tmp_wav.name

    try:
        from moviepy.editor import AudioFileClip
        clip = AudioFileClip(input_path)
        clip.write_audiofile(out_path, fps=16000, nbytes=2, codec="pcm_s16le", logger=None)
        clip.close()
        return out_path
    except ImportError:
        pass

    try:
        import ffmpeg
        ffmpeg.input(input_path).output(out_path, ar=16000, ac=1, acodec="pcm_s16le").overwrite_output().run(quiet=True)
        return out_path
    except ImportError:
        pass

    import subprocess
    result = subprocess.run(
        ["ffmpeg", "-y", "-i", input_path, "-ar", "16000", "-ac", "1", "-acodec", "pcm_s16le", out_path],
        capture_output=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{result.stderr.decode(errors='replace')}")
    return out_path

# ---------------------------------------------------------------------------
# Gemini cleanup
# ---------------------------------------------------------------------------

def clean_with_gemini(raw_text: str, api_key: str, log_callback) -> str:
    try:
        from google import genai
    except ImportError:
        log_callback("⚠️  google-genai not installed. Skipping cleanup.")
        log_callback("    Run:  pip install google-genai")
        return raw_text

    log_callback("🤖 Sending transcript to Gemini for cleanup...")

    client = genai.Client(api_key=api_key)

    prompt = f"""You are a transcript editor.
Clean up this auto-generated transcript.
Fix obvious transcription errors, add punctuation, fix garbled or repeated words,
improve sentence structure and readability.
Do NOT translate, summarize, or remove content — keep the original language and all the content.
Only return the cleaned transcript, nothing else.

Transcript:
{raw_text}"""

    try:
        # Changed model from 2.0-flash-lite to 1.5-flash to avoid limit: 0 API blocks
        response = client.models.generate_content(
            model="gemini-1.5-flash",
            contents=prompt
        )
        log_callback("✅ Gemini cleanup done.")
        return response.text
    except Exception as e:
        log_callback(f"⚠️ Gemini cleanup failed (Quota/Network error). Saving raw text instead. Error: {e}")
        return raw_text

# ---------------------------------------------------------------------------
# Transcription worker
# ---------------------------------------------------------------------------

def transcribe_file(input_path: str, model_size: str, use_gemini: bool,
                    gemini_key: str, log_callback, done_callback, cancel_flag):
    try:
        log_callback(f"⏳ Loading Whisper model: {model_size} (CPU, int8)…")
        log_callback("   (First run will download the model — this can take a few minutes)")
        model = WhisperModel(model_size, device="cpu", compute_type="int8")

        if cancel_flag.is_set():
            done_callback(False, "⛔ Cancelled by user.")
            return

        log_callback(f"🔊 Extracting audio from:\n   {input_path}")
        tmp_wav = extract_audio_to_wav(input_path)

        if cancel_flag.is_set():
            try:
                os.unlink(tmp_wav)
            except Exception:
                pass
            done_callback(False, "⛔ Cancelled by user.")
            return

        log_callback("📝 Transcribing… (this may take a while for large files)")
        segments, info = model.transcribe(
            tmp_wav,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500)
        )

        log_callback(f"🌐 Detected language: {info.language}  ({info.language_probability:.0%} confidence)")

        lines = []
        for seg in segments:
            if cancel_flag.is_set():
                log_callback("⛔ Transcription cancelled.")
                try:
                    os.unlink(tmp_wav)
                except Exception:
                    pass
                done_callback(False, "⛔ Cancelled by user.")
                return
            line = f"[{seg.start:6.2f}s -> {seg.end:6.2f}s]  {seg.text.strip()}"
            lines.append(line)
            log_callback(line)

        try:
            os.unlink(tmp_wav)
        except Exception:
            pass

        raw_transcript = "\n".join(lines)

        # Gemini cleanup (optional)
        if use_gemini and gemini_key.strip():
            if cancel_flag.is_set():
                done_callback(False, "⛔ Cancelled by user.")
                return
            final_transcript = clean_with_gemini(raw_transcript, gemini_key.strip(), log_callback)
        else:
            final_transcript = raw_transcript

        # Save output
        base, _ = os.path.splitext(input_path)
        out_txt = base + "-transcript.txt"
        with open(out_txt, "w", encoding="utf-8") as f:
            f.write(f"Transcript of: {os.path.basename(input_path)}\n")
            f.write(f"Language: {info.language}\n")
            f.write(f"Model: {model_size}\n")
            f.write(f"Gemini cleanup: {'yes' if (use_gemini and gemini_key.strip()) else 'no'}\n")
            f.write("=" * 60 + "\n\n")
            f.write(final_transcript)

        done_callback(True, f"\n✅ Transcript saved to:\n   {out_txt}")

    except Exception as e:
        done_callback(False, f"\n❌ Error: {e}")

# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

class TranscriberApp:
    BG      = "#1e1e2e"
    BG2     = "#313244"
    BG3     = "#181825"
    ACCENT  = "#7c3aed"
    ACCENT2 = "#6d28d9"
    FG      = "#cdd6f4"
    FG2     = "#a6adc8"
    FG3     = "#6c7086"
    RED_BG  = "#5c1a1a"
    RED_BG2 = "#7c2a2a"
    GRN_BG  = "#1a3a1a"
    GRN_BG2 = "#2a5a2a"

    def __init__(self, root: TkinterDnD.Tk):
        self.root = root
        self.root.title("Audio / Video Transcriber")
        self.root.geometry("820x700")
        self.root.resizable(True, True)
        self.root.configure(bg=self.BG)
        self._busy = False
        self._key_hidden = True
        self._cancel_flag = threading.Event()
        self._build_ui()

    def _build_ui(self):
        PAD = 12

        # ── Title ──────────────────────────────────────────────────────
        tk.Label(
            self.root, text="🎙  Audio / Video Transcriber",
            font=("Segoe UI", 16, "bold"), bg=self.BG, fg=self.FG
        ).pack(pady=(PAD * 2, PAD // 2))

        # ── Drop zone ──────────────────────────────────────────────────
        self.drop_frame = tk.Label(
            self.root,
            text="⬇  Drag & Drop a file here\n\nor click  [ Browse ]  below",
            font=("Segoe UI", 11), bg=self.BG2, fg=self.FG2,
            relief="flat", padx=20, pady=22, cursor="hand2"
        )
        self.drop_frame.pack(fill="x", padx=PAD * 2, pady=(0, PAD))
        self.drop_frame.drop_target_register(DND_FILES)
        self.drop_frame.dnd_bind("<<Drop>>", self._on_drop)
        self.drop_frame.bind("<Button-1>", lambda e: self._browse())

        # ── Model selector row ─────────────────────────────────────────
        model_frame = tk.Frame(self.root, bg=self.BG2, padx=12, pady=10)
        model_frame.pack(fill="x", padx=PAD * 2, pady=(0, PAD))

        tk.Label(
            model_frame, text="Whisper Model:",
            font=("Segoe UI", 10, "bold"), bg=self.BG2, fg=self.FG
        ).pack(side="left")

        self.model_var = tk.StringVar(value="small")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox",
            fieldbackground=self.BG, background=self.BG,
            foreground=self.FG, selectbackground=self.ACCENT,
            bordercolor=self.BG2, arrowcolor=self.FG2
        )

        model_menu = ttk.Combobox(
            model_frame, textvariable=self.model_var,
            values=["small", "medium"],
            state="readonly", width=9,
            font=("Segoe UI", 10)
        )
        model_menu.pack(side="left", padx=(8, 16))

        tk.Label(
            model_frame,
            text="small (~500MB) = faster    |    medium (~1.5GB) = more accurate",
            font=("Segoe UI", 9), bg=self.BG2, fg=self.FG3
        ).pack(side="left")

        # ── Gemini section ─────────────────────────────────────────────
        gemini_outer = tk.Frame(self.root, bg=self.BG2, padx=12, pady=10)
        gemini_outer.pack(fill="x", padx=PAD * 2, pady=(0, PAD))

        # Checkbox row
        check_row = tk.Frame(gemini_outer, bg=self.BG2)
        check_row.pack(fill="x")

        self.use_gemini_var = tk.BooleanVar(value=False)
        self.gemini_check = tk.Checkbutton(
            check_row,
            text="✨  Use Gemini AI to fix & clean the transcript after transcription (optional)",
            variable=self.use_gemini_var,
            font=("Segoe UI", 10, "bold"),
            bg=self.BG2, fg=self.FG,
            activebackground=self.BG2, activeforeground=self.FG,
            selectcolor=self.BG,
            command=self._toggle_gemini
        )
        self.gemini_check.pack(side="left")

        # Key row — hidden until checkbox ticked
        self.key_frame = tk.Frame(gemini_outer, bg=self.BG2)

        # Row 1 of key_frame: label + entry + show button
        key_row1 = tk.Frame(self.key_frame, bg=self.BG2)
        key_row1.pack(fill="x", pady=(8, 0))

        tk.Label(
            key_row1, text="Gemini API key:",
            font=("Segoe UI", 9), bg=self.BG2, fg=self.FG2
        ).pack(side="left")

        self.gemini_key_var = tk.StringVar()
        self.key_entry = tk.Entry(
            key_row1, textvariable=self.gemini_key_var,
            font=("Consolas", 9), bg=self.BG, fg=self.FG,
            insertbackground=self.FG, relief="flat",
            show="•", width=50
        )
        self.key_entry.pack(side="left", padx=(8, 6))

        self.show_key_btn = tk.Button(
            key_row1, text="👁",
            font=("Segoe UI", 9), bg=self.BG, fg=self.FG2,
            activebackground=self.BG2, relief="flat", cursor="hand2",
            command=self._toggle_key_visibility
        )
        self.show_key_btn.pack(side="left", padx=(0, 6))

        self.test_key_btn = tk.Button(
            key_row1, text="🔑  Test Key",
            font=("Segoe UI", 9), bg=self.BG, fg=self.FG2,
            activebackground=self.BG2, relief="flat", cursor="hand2",
            command=self._test_gemini_key
        )
        self.test_key_btn.pack(side="left", padx=(0, 6))

        # Row 2 of key_frame: hint text
        key_row2 = tk.Frame(self.key_frame, bg=self.BG2)
        key_row2.pack(fill="x", pady=(4, 0))

        tk.Label(
            key_row2,
            text="Get a free key at aistudio.google.com",
            font=("Segoe UI", 8), bg=self.BG2, fg=self.FG3
        ).pack(side="left")

        # ── Button row ─────────────────────────────────────────────────
        btn_frame = tk.Frame(self.root, bg=self.BG)
        btn_frame.pack(pady=(0, PAD))

        self.browse_btn = tk.Button(
            btn_frame, text="📂  Browse File",
            font=("Segoe UI", 10, "bold"),
            bg=self.ACCENT, fg="white", activebackground=self.ACCENT2,
            relief="flat", padx=16, pady=6, cursor="hand2",
            command=self._browse
        )
        self.browse_btn.pack(side="left", padx=6)

        self.cancel_btn = tk.Button(
            btn_frame, text="⛔  Cancel",
            font=("Segoe UI", 10),
            bg=self.RED_BG, fg=self.FG, activebackground=self.RED_BG2,
            relief="flat", padx=16, pady=6, cursor="hand2",
            state="disabled",
            command=self._cancel
        )
        self.cancel_btn.pack(side="left", padx=6)

        tk.Button(
            btn_frame, text="🗑  Clear Log",
            font=("Segoe UI", 10),
            bg=self.BG2, fg=self.FG, activebackground="#45475a",
            relief="flat", padx=16, pady=6, cursor="hand2",
            command=self._clear_log
        ).pack(side="left", padx=6)

        # ── Log box ────────────────────────────────────────────────────
        tk.Label(
            self.root, text="Log:", font=("Segoe UI", 9, "bold"),
            bg=self.BG, fg=self.FG3
        ).pack(anchor="w", padx=PAD * 2)

        self.log_box = scrolledtext.ScrolledText(
            self.root, font=("Consolas", 9),
            bg=self.BG3, fg=self.FG,
            insertbackground=self.FG, relief="flat",
            state="disabled", wrap="word", height=12
        )
        self.log_box.pack(fill="both", expand=True, padx=PAD * 2, pady=(0, PAD * 2))

        # ── Status bar ─────────────────────────────────────────────────
        self.status_var = tk.StringVar(value="Ready — drop a file or click Browse.")
        tk.Label(
            self.root, textvariable=self.status_var,
            font=("Segoe UI", 8), bg=self.BG3, fg=self.FG3, anchor="w"
        ).pack(fill="x")

    # ------------------------------------------------------------------
    def _toggle_gemini(self):
        if self.use_gemini_var.get():
            self.key_frame.pack(fill="x")
        else:
            self.key_frame.pack_forget()

    def _toggle_key_visibility(self):
        self._key_hidden = not self._key_hidden
        self.key_entry.config(show="•" if self._key_hidden else "")

    def _test_gemini_key(self):
        gemini_key = self.gemini_key_var.get().strip()
        if not gemini_key:
            messagebox.showwarning("No Key", "Please paste a Gemini API key first.")
            return
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            # Updated to 1.5-flash
            client.models.generate_content(
                model="gemini-1.5-flash",
                contents="hi"
            )
            messagebox.showinfo("✅ Success", "Gemini API key is valid and working!")
        except Exception as e:
            messagebox.showerror("❌ Invalid Key", f"Could not connect to Gemini:\n\n{e}")

    def _cancel(self):
        self._cancel_flag.set()
        self._log("⛔ Cancelling… please wait for the current segment to finish.")
        self.cancel_btn.configure(state="disabled")

    def _log(self, msg: str):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _append)

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _set_busy(self, busy: bool):
        self._busy = busy
        self._cancel_flag.clear()
        self.browse_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.gemini_check.configure(state="disabled" if busy else "normal")
        self.test_key_btn.configure(state="disabled" if busy else "normal")
        self.drop_frame.configure(cursor="watch" if busy else "hand2")
        self.root.configure(cursor="watch" if busy else "")

    # ------------------------------------------------------------------
    def _browse(self):
        if self._busy:
            return
        path = filedialog.askopenfilename(
            title="Select audio/video file",
            filetypes=[
                ("Media files", "*.mp4 *.mkv *.mp3 *.wav *.m4a *.avi *.mov *.flac *.ogg"),
                ("All files", "*.*"),
            ]
        )
        if path:
            self._start_transcription(path)

    def _on_drop(self, event):
        if self._busy:
            return
        raw = event.data.strip()
        if raw.startswith("{") and raw.endswith("}"):
            raw = raw[1:-1]
        self._start_transcription(raw)

    def _start_transcription(self, path: str):
        if not os.path.isfile(path):
            messagebox.showerror("File Not Found", f"Cannot find:\n{path}")
            return

        use_gemini = self.use_gemini_var.get()
        gemini_key = self.gemini_key_var.get().strip()

        # Check key is provided
        if use_gemini and not gemini_key:
            messagebox.showwarning(
                "API Key Missing",
                "You enabled Gemini cleanup but didn't enter an API key.\n"
                "Please paste your Gemini API key, or uncheck the Gemini option."
            )
            return

        # Validate the key with a live test call before starting
        if use_gemini and gemini_key:
            try:
                from google import genai
                client = genai.Client(api_key=gemini_key)
                # Updated to 1.5-flash
                client.models.generate_content(
                    model="gemini-1.5-flash",
                    contents="hi"
                )
            except Exception as e:
                messagebox.showerror(
                    "Gemini API Key Error",
                    f"Could not connect to Gemini with the provided key:\n\n{e}\n\n"
                    "Please check your key and try again."
                )
                return

        model_size = self.model_var.get()
        self._set_busy(True)
        self.status_var.set(f"Transcribing: {os.path.basename(path)} …")
        self._log(f"\n{'─' * 60}")
        self._log(f"📄 File  : {path}")
        self._log(f"🔧 Model : {model_size}")
        self._log(f"✨ Gemini: {'enabled' if use_gemini else 'disabled'}")

        def _done(success: bool, msg: str):
            self._log(msg)
            if self._cancel_flag.is_set():
                self.status_var.set("Stopped ⛔")
            else:
                self.status_var.set("Done ✅" if success else "Error ❌")
            self._set_busy(False)

        t = threading.Thread(
            target=transcribe_file,
            args=(path, model_size, use_gemini, gemini_key,
                  self._log, _done, self._cancel_flag),
            daemon=True
        )
        t.start()

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    root = TkinterDnD.Tk()
    app = TranscriberApp(root)
    root.mainloop()
=======
"""
Audio / Video Transcriber
-------------------------
Dependencies:
    pip install faster-whisper tkinterdnd2 moviepy google-genai pyinstaller

PyInstaller build command (see bottom of file).
"""

import os
import sys
import threading
import tempfile
import tkinter as tk
from tkinter import filedialog, scrolledtext, messagebox, ttk

# DPI fix for Windows
try:
    from ctypes import windll
    windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    import tkinter as tk
    tk.Tk().withdraw()
    messagebox.showerror("Missing Dependency", "Please install tkinterdnd2:\n  pip install tkinterdnd2")
    sys.exit(1)

try:
    from faster_whisper import WhisperModel
except ImportError:
    import tkinter as tk
    tk.Tk().withdraw()
    messagebox.showerror("Missing Dependency", "Please install faster-whisper:\n  pip install faster-whisper")
    sys.exit(1)

SUPPORTED_EXTENSIONS = {".mp4", ".mkv", ".mp3", ".wav", ".m4a", ".avi", ".mov", ".flac", ".ogg"}

# ---------------------------------------------------------------------------
# Audio extraction
# ---------------------------------------------------------------------------

def extract_audio_to_wav(input_path: str) -> str:
    tmp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp_wav.close()
    out_path = tmp_wav.name

    try:
        from moviepy.editor import AudioFileClip
        clip = AudioFileClip(input_path)
        clip.write_audiofile(out_path, fps=16000, nbytes=2, codec="pcm_s16le", logger=None)
        clip.close()
        return out_path
    except ImportError:
        pass

    try:
        import ffmpeg
        ffmpeg.input(input_path).output(out_path, ar=16000, ac=1, acodec="pcm_s16le").overwrite_output().run(quiet=True)
        return out_path
    except ImportError:
        pass

    import subprocess
    result = subprocess.run(
        ["ffmpeg", "-y", "-i", input_path, "-ar", "16000", "-ac", "1", "-acodec", "pcm_s16le", out_path],
        capture_output=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{result.stderr.decode(errors='replace')}")
    return out_path

# ---------------------------------------------------------------------------
# Gemini cleanup
# ---------------------------------------------------------------------------

def clean_with_gemini(raw_text: str, api_key: str, log_callback) -> str:
    try:
        from google import genai
    except ImportError:
        log_callback("⚠️  google-genai not installed. Skipping cleanup.")
        log_callback("    Run:  pip install google-genai")
        return raw_text

    log_callback("🤖 Sending transcript to Gemini for cleanup...")

    client = genai.Client(api_key=api_key)

    prompt = f"""You are a transcript editor.
Clean up this auto-generated transcript.
Fix obvious transcription errors, add punctuation, fix garbled or repeated words,
improve sentence structure and readability.
Do NOT translate, summarize, or remove content — keep the original language and all the content.
Only return the cleaned transcript, nothing else.

Transcript:
{raw_text}"""

    try:
        # Changed model from 2.0-flash-lite to 1.5-flash to avoid limit: 0 API blocks
        response = client.models.generate_content(
            model="gemini-1.5-flash",
            contents=prompt
        )
        log_callback("✅ Gemini cleanup done.")
        return response.text
    except Exception as e:
        log_callback(f"⚠️ Gemini cleanup failed (Quota/Network error). Saving raw text instead. Error: {e}")
        return raw_text

# ---------------------------------------------------------------------------
# Transcription worker
# ---------------------------------------------------------------------------

def transcribe_file(input_path: str, model_size: str, use_gemini: bool,
                    gemini_key: str, log_callback, done_callback, cancel_flag):
    try:
        log_callback(f"⏳ Loading Whisper model: {model_size} (CPU, int8)…")
        log_callback("   (First run will download the model — this can take a few minutes)")
        model = WhisperModel(model_size, device="cpu", compute_type="int8")

        if cancel_flag.is_set():
            done_callback(False, "⛔ Cancelled by user.")
            return

        log_callback(f"🔊 Extracting audio from:\n   {input_path}")
        tmp_wav = extract_audio_to_wav(input_path)

        if cancel_flag.is_set():
            try:
                os.unlink(tmp_wav)
            except Exception:
                pass
            done_callback(False, "⛔ Cancelled by user.")
            return

        log_callback("📝 Transcribing… (this may take a while for large files)")
        segments, info = model.transcribe(
            tmp_wav,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500)
        )

        log_callback(f"🌐 Detected language: {info.language}  ({info.language_probability:.0%} confidence)")

        lines = []
        for seg in segments:
            if cancel_flag.is_set():
                log_callback("⛔ Transcription cancelled.")
                try:
                    os.unlink(tmp_wav)
                except Exception:
                    pass
                done_callback(False, "⛔ Cancelled by user.")
                return
            line = f"[{seg.start:6.2f}s -> {seg.end:6.2f}s]  {seg.text.strip()}"
            lines.append(line)
            log_callback(line)

        try:
            os.unlink(tmp_wav)
        except Exception:
            pass

        raw_transcript = "\n".join(lines)

        # Gemini cleanup (optional)
        if use_gemini and gemini_key.strip():
            if cancel_flag.is_set():
                done_callback(False, "⛔ Cancelled by user.")
                return
            final_transcript = clean_with_gemini(raw_transcript, gemini_key.strip(), log_callback)
        else:
            final_transcript = raw_transcript

        # Save output
        base, _ = os.path.splitext(input_path)
        out_txt = base + "-transcript.txt"
        with open(out_txt, "w", encoding="utf-8") as f:
            f.write(f"Transcript of: {os.path.basename(input_path)}\n")
            f.write(f"Language: {info.language}\n")
            f.write(f"Model: {model_size}\n")
            f.write(f"Gemini cleanup: {'yes' if (use_gemini and gemini_key.strip()) else 'no'}\n")
            f.write("=" * 60 + "\n\n")
            f.write(final_transcript)

        done_callback(True, f"\n✅ Transcript saved to:\n   {out_txt}")

    except Exception as e:
        done_callback(False, f"\n❌ Error: {e}")

# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

class TranscriberApp:
    BG      = "#1e1e2e"
    BG2     = "#313244"
    BG3     = "#181825"
    ACCENT  = "#7c3aed"
    ACCENT2 = "#6d28d9"
    FG      = "#cdd6f4"
    FG2     = "#a6adc8"
    FG3     = "#6c7086"
    RED_BG  = "#5c1a1a"
    RED_BG2 = "#7c2a2a"
    GRN_BG  = "#1a3a1a"
    GRN_BG2 = "#2a5a2a"

    def __init__(self, root: TkinterDnD.Tk):
        self.root = root
        self.root.title("Audio / Video Transcriber")
        self.root.geometry("820x700")
        self.root.resizable(True, True)
        self.root.configure(bg=self.BG)
        self._busy = False
        self._key_hidden = True
        self._cancel_flag = threading.Event()
        self._build_ui()

    def _build_ui(self):
        PAD = 12

        # ── Title ──────────────────────────────────────────────────────
        tk.Label(
            self.root, text="🎙  Audio / Video Transcriber",
            font=("Segoe UI", 16, "bold"), bg=self.BG, fg=self.FG
        ).pack(pady=(PAD * 2, PAD // 2))

        # ── Drop zone ──────────────────────────────────────────────────
        self.drop_frame = tk.Label(
            self.root,
            text="⬇  Drag & Drop a file here\n\nor click  [ Browse ]  below",
            font=("Segoe UI", 11), bg=self.BG2, fg=self.FG2,
            relief="flat", padx=20, pady=22, cursor="hand2"
        )
        self.drop_frame.pack(fill="x", padx=PAD * 2, pady=(0, PAD))
        self.drop_frame.drop_target_register(DND_FILES)
        self.drop_frame.dnd_bind("<<Drop>>", self._on_drop)
        self.drop_frame.bind("<Button-1>", lambda e: self._browse())

        # ── Model selector row ─────────────────────────────────────────
        model_frame = tk.Frame(self.root, bg=self.BG2, padx=12, pady=10)
        model_frame.pack(fill="x", padx=PAD * 2, pady=(0, PAD))

        tk.Label(
            model_frame, text="Whisper Model:",
            font=("Segoe UI", 10, "bold"), bg=self.BG2, fg=self.FG
        ).pack(side="left")

        self.model_var = tk.StringVar(value="small")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox",
            fieldbackground=self.BG, background=self.BG,
            foreground=self.FG, selectbackground=self.ACCENT,
            bordercolor=self.BG2, arrowcolor=self.FG2
        )

        model_menu = ttk.Combobox(
            model_frame, textvariable=self.model_var,
            values=["small", "medium"],
            state="readonly", width=9,
            font=("Segoe UI", 10)
        )
        model_menu.pack(side="left", padx=(8, 16))

        tk.Label(
            model_frame,
            text="small (~500MB) = faster    |    medium (~1.5GB) = more accurate",
            font=("Segoe UI", 9), bg=self.BG2, fg=self.FG3
        ).pack(side="left")

        # ── Gemini section ─────────────────────────────────────────────
        gemini_outer = tk.Frame(self.root, bg=self.BG2, padx=12, pady=10)
        gemini_outer.pack(fill="x", padx=PAD * 2, pady=(0, PAD))

        # Checkbox row
        check_row = tk.Frame(gemini_outer, bg=self.BG2)
        check_row.pack(fill="x")

        self.use_gemini_var = tk.BooleanVar(value=False)
        self.gemini_check = tk.Checkbutton(
            check_row,
            text="✨  Use Gemini AI to fix & clean the transcript after transcription (optional)",
            variable=self.use_gemini_var,
            font=("Segoe UI", 10, "bold"),
            bg=self.BG2, fg=self.FG,
            activebackground=self.BG2, activeforeground=self.FG,
            selectcolor=self.BG,
            command=self._toggle_gemini
        )
        self.gemini_check.pack(side="left")

        # Key row — hidden until checkbox ticked
        self.key_frame = tk.Frame(gemini_outer, bg=self.BG2)

        # Row 1 of key_frame: label + entry + show button
        key_row1 = tk.Frame(self.key_frame, bg=self.BG2)
        key_row1.pack(fill="x", pady=(8, 0))

        tk.Label(
            key_row1, text="Gemini API key:",
            font=("Segoe UI", 9), bg=self.BG2, fg=self.FG2
        ).pack(side="left")

        self.gemini_key_var = tk.StringVar()
        self.key_entry = tk.Entry(
            key_row1, textvariable=self.gemini_key_var,
            font=("Consolas", 9), bg=self.BG, fg=self.FG,
            insertbackground=self.FG, relief="flat",
            show="•", width=50
        )
        self.key_entry.pack(side="left", padx=(8, 6))

        self.show_key_btn = tk.Button(
            key_row1, text="👁",
            font=("Segoe UI", 9), bg=self.BG, fg=self.FG2,
            activebackground=self.BG2, relief="flat", cursor="hand2",
            command=self._toggle_key_visibility
        )
        self.show_key_btn.pack(side="left", padx=(0, 6))

        self.test_key_btn = tk.Button(
            key_row1, text="🔑  Test Key",
            font=("Segoe UI", 9), bg=self.BG, fg=self.FG2,
            activebackground=self.BG2, relief="flat", cursor="hand2",
            command=self._test_gemini_key
        )
        self.test_key_btn.pack(side="left", padx=(0, 6))

        # Row 2 of key_frame: hint text
        key_row2 = tk.Frame(self.key_frame, bg=self.BG2)
        key_row2.pack(fill="x", pady=(4, 0))

        tk.Label(
            key_row2,
            text="Get a free key at aistudio.google.com",
            font=("Segoe UI", 8), bg=self.BG2, fg=self.FG3
        ).pack(side="left")

        # ── Button row ─────────────────────────────────────────────────
        btn_frame = tk.Frame(self.root, bg=self.BG)
        btn_frame.pack(pady=(0, PAD))

        self.browse_btn = tk.Button(
            btn_frame, text="📂  Browse File",
            font=("Segoe UI", 10, "bold"),
            bg=self.ACCENT, fg="white", activebackground=self.ACCENT2,
            relief="flat", padx=16, pady=6, cursor="hand2",
            command=self._browse
        )
        self.browse_btn.pack(side="left", padx=6)

        self.cancel_btn = tk.Button(
            btn_frame, text="⛔  Cancel",
            font=("Segoe UI", 10),
            bg=self.RED_BG, fg=self.FG, activebackground=self.RED_BG2,
            relief="flat", padx=16, pady=6, cursor="hand2",
            state="disabled",
            command=self._cancel
        )
        self.cancel_btn.pack(side="left", padx=6)

        tk.Button(
            btn_frame, text="🗑  Clear Log",
            font=("Segoe UI", 10),
            bg=self.BG2, fg=self.FG, activebackground="#45475a",
            relief="flat", padx=16, pady=6, cursor="hand2",
            command=self._clear_log
        ).pack(side="left", padx=6)

        # ── Log box ────────────────────────────────────────────────────
        tk.Label(
            self.root, text="Log:", font=("Segoe UI", 9, "bold"),
            bg=self.BG, fg=self.FG3
        ).pack(anchor="w", padx=PAD * 2)

        self.log_box = scrolledtext.ScrolledText(
            self.root, font=("Consolas", 9),
            bg=self.BG3, fg=self.FG,
            insertbackground=self.FG, relief="flat",
            state="disabled", wrap="word", height=12
        )
        self.log_box.pack(fill="both", expand=True, padx=PAD * 2, pady=(0, PAD * 2))

        # ── Status bar ─────────────────────────────────────────────────
        self.status_var = tk.StringVar(value="Ready — drop a file or click Browse.")
        tk.Label(
            self.root, textvariable=self.status_var,
            font=("Segoe UI", 8), bg=self.BG3, fg=self.FG3, anchor="w"
        ).pack(fill="x")

    # ------------------------------------------------------------------
    def _toggle_gemini(self):
        if self.use_gemini_var.get():
            self.key_frame.pack(fill="x")
        else:
            self.key_frame.pack_forget()

    def _toggle_key_visibility(self):
        self._key_hidden = not self._key_hidden
        self.key_entry.config(show="•" if self._key_hidden else "")

    def _test_gemini_key(self):
        gemini_key = self.gemini_key_var.get().strip()
        if not gemini_key:
            messagebox.showwarning("No Key", "Please paste a Gemini API key first.")
            return
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            # Updated to 1.5-flash
            client.models.generate_content(
                model="gemini-1.5-flash",
                contents="hi"
            )
            messagebox.showinfo("✅ Success", "Gemini API key is valid and working!")
        except Exception as e:
            messagebox.showerror("❌ Invalid Key", f"Could not connect to Gemini:\n\n{e}")

    def _cancel(self):
        self._cancel_flag.set()
        self._log("⛔ Cancelling… please wait for the current segment to finish.")
        self.cancel_btn.configure(state="disabled")

    def _log(self, msg: str):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _append)

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _set_busy(self, busy: bool):
        self._busy = busy
        self._cancel_flag.clear()
        self.browse_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.gemini_check.configure(state="disabled" if busy else "normal")
        self.test_key_btn.configure(state="disabled" if busy else "normal")
        self.drop_frame.configure(cursor="watch" if busy else "hand2")
        self.root.configure(cursor="watch" if busy else "")

    # ------------------------------------------------------------------
    def _browse(self):
        if self._busy:
            return
        path = filedialog.askopenfilename(
            title="Select audio/video file",
            filetypes=[
                ("Media files", "*.mp4 *.mkv *.mp3 *.wav *.m4a *.avi *.mov *.flac *.ogg"),
                ("All files", "*.*"),
            ]
        )
        if path:
            self._start_transcription(path)

    def _on_drop(self, event):
        if self._busy:
            return
        raw = event.data.strip()
        if raw.startswith("{") and raw.endswith("}"):
            raw = raw[1:-1]
        self._start_transcription(raw)

    def _start_transcription(self, path: str):
        if not os.path.isfile(path):
            messagebox.showerror("File Not Found", f"Cannot find:\n{path}")
            return

        use_gemini = self.use_gemini_var.get()
        gemini_key = self.gemini_key_var.get().strip()

        # Check key is provided
        if use_gemini and not gemini_key:
            messagebox.showwarning(
                "API Key Missing",
                "You enabled Gemini cleanup but didn't enter an API key.\n"
                "Please paste your Gemini API key, or uncheck the Gemini option."
            )
            return

        # Validate the key with a live test call before starting
        if use_gemini and gemini_key:
            try:
                from google import genai
                client = genai.Client(api_key=gemini_key)
                # Updated to 1.5-flash
                client.models.generate_content(
                    model="gemini-1.5-flash",
                    contents="hi"
                )
            except Exception as e:
                messagebox.showerror(
                    "Gemini API Key Error",
                    f"Could not connect to Gemini with the provided key:\n\n{e}\n\n"
                    "Please check your key and try again."
                )
                return

        model_size = self.model_var.get()
        self._set_busy(True)
        self.status_var.set(f"Transcribing: {os.path.basename(path)} …")
        self._log(f"\n{'─' * 60}")
        self._log(f"📄 File  : {path}")
        self._log(f"🔧 Model : {model_size}")
        self._log(f"✨ Gemini: {'enabled' if use_gemini else 'disabled'}")

        def _done(success: bool, msg: str):
            self._log(msg)
            if self._cancel_flag.is_set():
                self.status_var.set("Stopped ⛔")
            else:
                self.status_var.set("Done ✅" if success else "Error ❌")
            self._set_busy(False)

        t = threading.Thread(
            target=transcribe_file,
            args=(path, model_size, use_gemini, gemini_key,
                  self._log, _done, self._cancel_flag),
            daemon=True
        )
        t.start()

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    root = TkinterDnD.Tk()
    app = TranscriberApp(root)
    root.mainloop()
>>>>>>> 1092784ba32503295fd2918dfd9c63fa1286b29e
