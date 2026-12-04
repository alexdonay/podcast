from dataclasses import replace
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from .config import TTS_ENGINES, Settings
from .kokoro_engine import KOKORO_VOICES


class SettingsDialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Tk,
        settings: Settings,
        on_save: Callable[[Settings, str], None],
        on_test: Callable[[str, str], None],
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.on_save = on_save
        self.on_test = on_test
        self.title("Configurações")
        self.transient(parent)
        self.resizable(False, False)
        self.geometry("620x660")

        frame = ttk.Frame(self, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Configurações do gerador", font=("TkDefaultFont", 16, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 12)
        )

        self.api_key_var = tk.StringVar()
        self.model_var = tk.StringVar(value=settings.nvidia_model)
        self.base_url_var = tk.StringVar(value=settings.nvidia_base_url)
        self.timeout_var = tk.StringVar(value=str(settings.nvidia_read_timeout))
        self.female_voice_var = tk.StringVar(value=settings.tts_female_voice)
        self.male_voice_var = tk.StringVar(value=settings.tts_male_voice)
        self.output_dir_var = tk.StringVar(value=str(settings.output_dir))
        self.engine_var = tk.StringVar(value=settings.tts_engine)
        self.kokoro_female_var = tk.StringVar(value=settings.kokoro_female_voice)
        self.kokoro_male_var = tk.StringVar(value=settings.kokoro_male_voice)
        self.kokoro_speed_var = tk.StringVar(value=str(settings.kokoro_speed))

        row = 1
        ttk.Label(frame, text="Chave API NVIDIA").grid(row=row, column=0, sticky="w", pady=5)
        key_entry = ttk.Entry(frame, textvariable=self.api_key_var, show="*", width=48)
        key_entry.grid(row=row, column=1, columnspan=2, sticky="ew", pady=5)
        row += 1
        ttk.Label(
            frame,
            text="A chave fica no cofre seguro do sistema, não no SQLite. Deixe vazio para manter a chave atual.",
            wraplength=560,
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 8))
        row += 1

        self._add_field(frame, row, "Modelo NVIDIA", self.model_var)
        row += 1
        self._add_field(frame, row, "URL base NVIDIA", self.base_url_var)
        row += 1
        self._add_field(frame, row, "Tempo limite (s)", self.timeout_var)
        row += 1
        ttk.Label(frame, text="Motor de voz").grid(row=row, column=0, sticky="w", pady=5)
        ttk.Combobox(
            frame, textvariable=self.engine_var, values=TTS_ENGINES, state="readonly", width=46
        ).grid(row=row, column=1, columnspan=2, sticky="ew", pady=5)
        row += 1
        ttk.Label(
            frame,
            text="kokoro: local, roda na CPU sem internet. edge: online, serviço da Microsoft.",
            wraplength=560,
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 8))
        row += 1
        kokoro_voices = tuple(KOKORO_VOICES)
        for label, variable in (
            ("Voz feminina Kokoro", self.kokoro_female_var),
            ("Voz masculina Kokoro", self.kokoro_male_var),
        ):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Combobox(frame, textvariable=variable, values=kokoro_voices, width=46).grid(
                row=row, column=1, columnspan=2, sticky="ew", pady=5
            )
            row += 1
        self._add_field(frame, row, "Velocidade Kokoro", self.kokoro_speed_var)
        row += 1
        self._add_field(frame, row, "Voz feminina Edge TTS", self.female_voice_var)
        row += 1
        self._add_field(frame, row, "Voz masculina Edge TTS", self.male_voice_var)
        row += 1

        ttk.Label(frame, text="Pasta dos podcasts").grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=self.output_dir_var, width=48).grid(row=row, column=1, sticky="ew", pady=5)
        ttk.Button(frame, text="Escolher…", command=self._browse_output_dir).grid(row=row, column=2, padx=(6, 0))
        row += 1

        ttk.Label(
            frame,
            text="As demais preferências são salvas em um banco SQLite local.",
            wraplength=560,
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(8, 12))
        row += 1

        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=3, sticky="e")
        ttk.Button(buttons, text="Testar conexão", command=self._test_connection).pack(side="left", padx=4)
        ttk.Button(buttons, text="Salvar", command=self._save).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancelar", command=self.destroy).pack(side="left", padx=4)

        frame.columnconfigure(1, weight=1)
        key_entry.focus_set()
        self.grab_set()

    @staticmethod
    def _add_field(frame: ttk.Frame, row: int, label: str, variable: tk.StringVar) -> None:
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=variable, width=48).grid(
            row=row, column=1, columnspan=2, sticky="ew", pady=5
        )

    def _browse_output_dir(self) -> None:
        selected = filedialog.askdirectory(
            title="Selecionar pasta para salvar podcasts",
            initialdir=self.output_dir_var.get() or str(Path.home()),
        )
        if selected:
            self.output_dir_var.set(selected)

    def _settings_from_form(self) -> Settings:
        model = self.model_var.get().strip()
        base_url = self.base_url_var.get().strip().rstrip("/")
        output_value = self.output_dir_var.get().strip()
        if not model:
            raise ValueError("Informe o identificador do modelo NVIDIA.")
        if not base_url.startswith("https://"):
            raise ValueError("A URL base da API deve começar com https://.")
        if not output_value:
            raise ValueError("Escolha uma pasta para salvar os podcasts.")
        try:
            timeout = int(self.timeout_var.get().strip())
        except ValueError as exc:
            raise ValueError("O tempo limite deve ser um número inteiro entre 120 e 1800.") from exc
        if not 120 <= timeout <= 1800:
            raise ValueError("O tempo limite deve ficar entre 120 e 1800 segundos.")

        try:
            kokoro_speed = float(self.kokoro_speed_var.get().strip().replace(",", "."))
        except ValueError as exc:
            raise ValueError("A velocidade do Kokoro deve ser um número entre 0.5 e 2.0.") from exc
        if not 0.5 <= kokoro_speed <= 2.0:
            raise ValueError("A velocidade do Kokoro deve ficar entre 0.5 e 2.0.")

        output_dir = Path(output_value).expanduser()
        return replace(
            self.settings,
            nvidia_model=model,
            nvidia_base_url=base_url,
            nvidia_read_timeout=timeout,
            tts_female_voice=self.female_voice_var.get().strip() or "pt-BR-FranciscaNeural",
            tts_male_voice=self.male_voice_var.get().strip() or "pt-BR-AntonioNeural",
            tts_engine=self.engine_var.get().strip() or "kokoro",
            kokoro_female_voice=self.kokoro_female_var.get().strip() or "pf_dora",
            kokoro_male_voice=self.kokoro_male_var.get().strip() or "pm_alex",
            kokoro_speed=kokoro_speed,
            output_dir=output_dir,
        )

    def _save(self) -> None:
        try:
            new_settings = self._settings_from_form()
            self.on_save(new_settings, self.api_key_var.get().strip())
        except Exception as exc:
            messagebox.showerror("Não foi possível salvar", str(exc), parent=self)

    def _test_connection(self) -> None:
        try:
            settings = self._settings_from_form()
        except ValueError as exc:
            messagebox.showerror("Configuração inválida", str(exc), parent=self)
            return
        self.on_test(self.api_key_var.get().strip(), settings.nvidia_base_url)
