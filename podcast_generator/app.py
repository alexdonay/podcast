import logging
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from dataclasses import replace

import requests

from .config import Settings
from .logging_config import configure_logging
from .pipeline import generate_podcast
from .settings_dialog import SettingsDialog
from .settings_store import SettingsStore

logger = logging.getLogger(__name__)


class PodcastApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Gerador de Podcast a partir de PDF")
        self.root.geometry("900x760")
        self.root.minsize(720, 600)
        self.settings_store = SettingsStore()
        self.settings = Settings.from_env()
        self.settings_dialog: SettingsDialog | None = None
        self.pdf_path: Path | None = None
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.audio_files: list[Path] = []
        self._build_ui()
        self.log_view.configure(state="normal")
        self.log_view.insert(tk.END, "Logs da geração aparecerão aqui.\n")
        self.log_view.configure(state="disabled")
        log_path = self.settings.output_dir / "podcast-generator.log"
        configure_logging(log_path, self.events)
        storage_error: str | None = None
        try:
            self.settings = self.settings_store.load(self.settings)
        except Exception as exc:
            logger.exception("Não foi possível carregar as configurações seguras do sistema")
            storage_error = str(exc)
        if self.settings.output_dir / "podcast-generator.log" != log_path:
            configure_logging(self.settings.output_dir / "podcast-generator.log", self.events)
        logger.info("Aplicativo iniciado; arquivo de log: %s", self.settings.output_dir / "podcast-generator.log")
        if storage_error:
            self.status_var.set(f"Falha ao carregar o cofre de credenciais: {storage_error}")
        elif not self.settings.nvidia_api_key:
            self.status_var.set("Configure a chave NVIDIA no menu Configurações.")
        else:
            self.status_var.set("Pronto para gerar podcast.")
        self._load_history()
        self.root.after(100, self._process_events)

    def _build_ui(self) -> None:
        menubar = tk.Menu(self.root)
        settings_menu = tk.Menu(menubar, tearoff=False)
        settings_menu.add_command(label="API e preferências…", command=self._open_settings)
        menubar.add_cascade(label="Configurações", menu=settings_menu)
        self.root.configure(menu=menubar)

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
                elif kind == "settings_test":
                    succeeded, message = value
                    self.status_var.set(str(message))
                    if succeeded:
                        messagebox.showinfo("Teste da API NVIDIA", str(message), parent=self.root)
                    else:
                        messagebox.showerror("Teste da API NVIDIA", str(message), parent=self.root)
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

    def _open_settings(self) -> None:
        if self.settings_dialog and self.settings_dialog.winfo_exists():
            self.settings_dialog.lift()
            return
        self.settings_dialog = SettingsDialog(
            self.root,
            self.settings,
            on_save=self._save_settings,
            on_test=self._test_api_connection,
        )

    def _save_settings(self, new_settings: Settings, api_key: str) -> None:
        self.settings_store.save(new_settings, api_key)
        self.settings = self.settings_store.load(replace(new_settings, nvidia_api_key=""))
        configure_logging(self.settings.output_dir / "podcast-generator.log", self.events)
        logger.info("Configurações atualizadas pela janela do aplicativo")
        self.status_var.set("Configurações salvas. Pronto para gerar podcast.")
        self._load_history()
        if self.settings_dialog and self.settings_dialog.winfo_exists():
            self.settings_dialog.destroy()
        self.settings_dialog = None

    def _test_api_connection(self, api_key: str, base_url: str) -> None:
        credential = api_key or self.settings.nvidia_api_key
        if not credential:
            messagebox.showwarning(
                "Chave necessária",
                "Digite a chave da API NVIDIA antes de testar a conexão.",
                parent=self.settings_dialog or self.root,
            )
            return
        self.status_var.set("Testando conexão com a API NVIDIA…")
        threading.Thread(
            target=self._test_api_worker,
            args=(credential, base_url),
            name="nvidia-api-test",
            daemon=True,
        ).start()

    def _test_api_worker(self, api_key: str, base_url: str) -> None:
        try:
            response = requests.get(
                f"{base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=(10, 25),
            )
            if response.status_code == 401:
                raise RuntimeError("A NVIDIA recusou a chave. Confira se ela está correta e ativa.")
            if response.status_code == 403:
                raise RuntimeError("A chave foi reconhecida, mas não tem permissão para consultar a API.")
            response.raise_for_status()
            model_count = len(response.json().get("data", []))
            message = (
                f"Conexão OK. A NVIDIA aceitou a chave e listou {model_count} modelos. "
                "O acesso ao modelo selecionado pode depender das permissões da conta."
            )
            logger.info("Teste de conexão NVIDIA concluído com sucesso (%d modelos listados)", model_count)
            self.events.put(("settings_test", (True, message)))
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            message = f"Não foi possível validar a API NVIDIA: {exc}"
            logger.warning("Teste de conexão NVIDIA falhou: %s", exc)
            self.events.put(("settings_test", (False, message)))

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
