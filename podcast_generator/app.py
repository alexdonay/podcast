import logging
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from .config import Settings
from .logging_config import configure_logging
from .pipeline import generate_podcast

logger = logging.getLogger(__name__)


class PodcastApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Gerador de Podcast a partir de PDF")
        self.root.geometry("900x760")
        self.root.minsize(720, 600)
        self.settings = Settings.from_env()
        self.pdf_path: Path | None = None
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.audio_files: list[Path] = []
        self._build_ui()
        self.log_view.configure(state="normal")
        self.log_view.insert(tk.END, "Logs da geração aparecerão aqui.\n")
        self.log_view.configure(state="disabled")
        configure_logging(self.settings.output_dir / "podcast-generator.log", self.events)
        logger.info("Aplicativo iniciado; arquivo de log: %s", self.settings.output_dir / "podcast-generator.log")
        self._load_history()
        self.root.after(100, self._process_events)

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=20)
        container.pack(fill="both", expand=True)
        ttk.Label(container, text="PDF para Podcast", font=("TkDefaultFont", 20, "bold")).pack(anchor="w")
        ttk.Label(
            container,
            text="Extraia o conteúdo, crie o roteiro com NVIDIA e acompanhe a narração em lotes.",
            wraplength=700,
        ).pack(anchor="w", pady=(4, 18))

        file_row = ttk.Frame(container)
        file_row.pack(fill="x")
        self.select_button = ttk.Button(file_row, text="Selecionar PDF", command=self._select_pdf)
        self.select_button.pack(side="left")
        self.file_label = ttk.Label(file_row, text="Nenhum arquivo selecionado", anchor="w")
        self.file_label.pack(side="left", fill="x", expand=True, padx=12)

        actions = ttk.Frame(container)
        actions.pack(fill="x", pady=14)
        self.generate_button = ttk.Button(actions, text="Gerar podcast", command=self._start_generation)
        self.generate_button.pack(side="left")
        self.play_button = ttk.Button(actions, text="▶ Play selecionado", command=self._play_selected, state="disabled")
        self.play_button.pack(side="left", padx=8)
        self.open_folder_button = ttk.Button(actions, text="Abrir pasta", command=self._open_output_folder)
        self.open_folder_button.pack(side="left")

        self.status_var = tk.StringVar(value="Pronto. Configure as APIs no arquivo .env.")
        ttk.Label(container, textvariable=self.status_var, wraplength=700).pack(anchor="w", pady=(0, 6))
        self.progress = ttk.Progressbar(container, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 14))

        ttk.Label(container, text="Podcasts gerados", font=("TkDefaultFont", 12, "bold")).pack(anchor="w")

        history_frame = ttk.Frame(container)
        history_frame.pack(fill="both", expand=True, pady=(6, 0))
        self.history = tk.Listbox(history_frame, height=10, activestyle="dotbox")
        scrollbar = ttk.Scrollbar(history_frame, orient="vertical", command=self.history.yview)
        self.history.configure(yscrollcommand=scrollbar.set)
        self.history.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.history.bind("<<ListboxSelect>>", self._on_history_select)

        logs_header = ttk.Frame(container)
        logs_header.pack(fill="x", pady=(12, 4))
        ttk.Label(logs_header, text="Logs do processo", font=("TkDefaultFont", 12, "bold")).pack(side="left")
        ttk.Button(logs_header, text="Abrir arquivo de log", command=self._open_log_file).pack(side="right")
        logs_frame = ttk.Frame(container)
        logs_frame.pack(fill="both", expand=True)
        self.log_view = tk.Text(logs_frame, height=12, wrap="word", state="disabled")
        log_scrollbar = ttk.Scrollbar(logs_frame, orient="vertical", command=self.log_view.yview)
        self.log_view.configure(yscrollcommand=log_scrollbar.set)
        self.log_view.pack(side="left", fill="both", expand=True)
        log_scrollbar.pack(side="right", fill="y")

    def _select_pdf(self) -> None:
        selected = filedialog.askopenfilename(
            title="Selecionar arquivo PDF",
            filetypes=[("Arquivos PDF", "*.pdf"), ("Todos os arquivos", "*.*")],
        )
        if selected:
            self.pdf_path = Path(selected)
            self.file_label.configure(text=self.pdf_path.name)

    def _start_generation(self) -> None:
        if self.pdf_path is None:
            messagebox.showwarning("PDF necessário", "Selecione um arquivo PDF primeiro.")
            return
        self.generate_button.configure(state="disabled")
        self.select_button.configure(state="disabled")
        self.progress.start(12)
        self.status_var.set("Iniciando geração...")
        logger.info("Solicitada geração para o PDF: %s", self.pdf_path.name)
        threading.Thread(target=self._generation_worker, args=(self.pdf_path,), daemon=True).start()

    def _generation_worker(self, pdf_path: Path) -> None:
        try:
            result = generate_podcast(
                pdf_path,
                self.settings,
                progress=lambda text: self.events.put(("status", text)),
                playback_error=lambda text: self.events.put(("playback_error", text)),
                playback_started=lambda: self.events.put(("playback_started", None)),
            )
            self.events.put(("success", result))
        except Exception as exc:
            logger.exception("Falha na geração do podcast para %s", pdf_path.name)
            self.events.put(("error", str(exc)))

    def _process_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status_var.set(str(value))
                elif kind == "log":
                    self.log_view.configure(state="normal")
                    self.log_view.insert(tk.END, f"{value}\n")
                    self.log_view.see(tk.END)
                    self.log_view.configure(state="disabled")
                elif kind == "playback_error":
                    self.status_var.set(str(value))
                    logger.error("Falha na reprodução automática: %s", value)
                elif kind == "playback_started":
                    self.status_var.set("Pré-buffer pronto. Reprodução automática iniciada enquanto os lotes restantes são gerados.")
                    logger.info("Pré-buffer pronto; reprodução automática iniciada.")
                elif kind == "success":
                    self.progress.stop()
                    self.generate_button.configure(state="normal")
                    self.select_button.configure(state="normal")
                    self.status_var.set(f"Podcast salvo em: {value}")
                    logger.info("Podcast finalizado e salvo em: %s", value)
                    self._load_history()
                    messagebox.showinfo("Podcast pronto", f"Arquivo gerado:\n{value}")
                elif kind == "error":
                    self.progress.stop()
                    self.generate_button.configure(state="normal")
                    self.select_button.configure(state="normal")
                    self.status_var.set("Não foi possível concluir a geração.")
                    messagebox.showerror("Erro ao gerar podcast", str(value))
        except queue.Empty:
            pass
        self.root.after(100, self._process_events)

    def _load_history(self) -> None:
        self.settings.output_dir.mkdir(parents=True, exist_ok=True)
        self.audio_files = sorted(
            self.settings.output_dir.glob("*.mp3"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        self.history.delete(0, tk.END)
        for path in self.audio_files:
            self.history.insert(tk.END, path.stem)
        if self.audio_files:
            self.history.selection_set(0)
        self._on_history_select()

    def _selected_audio(self) -> Path | None:
        selection = self.history.curselection()
        if selection and selection[0] < len(self.audio_files):
            return self.audio_files[selection[0]]
        return None

    def _on_history_select(self, _event=None) -> None:
        self.play_button.configure(state="normal" if self._selected_audio() else "disabled")

    def _play_selected(self) -> None:
        audio_path = self._selected_audio()
        if audio_path is None:
            return
        try:
            if sys.platform.startswith("linux"):
                subprocess.Popen(["xdg-open", str(audio_path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(audio_path)])
            else:
                subprocess.Popen(["cmd", "/c", "start", "", str(audio_path)], shell=False)
        except OSError as exc:
            messagebox.showerror("Erro ao abrir áudio", str(exc))

    def _open_output_folder(self) -> None:
        self.settings.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("linux"):
                subprocess.Popen(["xdg-open", str(self.settings.output_dir)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self.settings.output_dir)])
            else:
                subprocess.Popen(["explorer", str(self.settings.output_dir)])
        except OSError as exc:
            messagebox.showerror("Erro ao abrir pasta", str(exc))

    def _open_log_file(self) -> None:
        log_path = self.settings.output_dir / "podcast-generator.log"
        try:
            if sys.platform.startswith("linux"):
                subprocess.Popen(["xdg-open", str(log_path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(log_path)])
            else:
                subprocess.Popen(["notepad", str(log_path)])
        except OSError as exc:
            messagebox.showerror("Erro ao abrir logs", str(exc))


def main() -> None:
    root = tk.Tk()
    PodcastApp(root)
    root.mainloop()
