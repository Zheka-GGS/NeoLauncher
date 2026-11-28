"""NeoLauncher desktop interface."""

from __future__ import annotations

import io
import json
import queue
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

import instance_manager
import launcher_core
import mod_manager
import modpack_manager
import skin_manager


APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.json"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,16}$")
LOADERS = ("Vanilla", "Fabric", "Forge", "NeoForge", "Quilt")
MOD_LOADERS = ("Fabric", "Forge", "NeoForge", "Quilt")

COLORS = {
    "background": "#080b13",
    "surface": "#111725",
    "surface_raised": "#171f30",
    "surface_hover": "#222d42",
    "border": "#253148",
    "text": "#f2f5fb",
    "muted": "#8e9bb2",
    "accent": "#8b7bff",
    "accent_hover": "#7665f5",
    "mint": "#65e6bd",
    "danger": "#f27683",
}


def _game_version(profile: dict) -> str:
    return str(profile.get("game_version", profile.get("version", "")))


class MinecraftLauncherApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title("NeoLauncher")
        self.geometry("1320x860")
        self.minsize(700, 620)
        self.configure(fg_color=COLORS["background"])
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.events: queue.Queue[tuple] = queue.Queue()
        self.image_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="neo-image")
        self.image_widgets: dict[tuple[str, str], ctk.CTkLabel] = {}
        self.image_refs: dict[tuple[str, str], ctk.CTkImage] = {}
        self.card_images: dict[tuple[str, str], bytes] = {}
        self.busy = False
        self.profiles: list[dict] = []
        self.remote_versions: list[str] = []
        self.selected_profile_id = ""
        self.current_page = "home"
        self.settings_window = None
        self.skin_texture_image = None
        self.skin_head_image = None
        self._load_config()
        self._build_shell()
        self._build_pages()
        self._show_page("home")
        self.bind("<Configure>", self._on_resize)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._process_events)
        self._refresh_launcher_data()
        self._update_skin_preview()

    def _load_config(self) -> None:
        self.config_data = {
            "username": "Player",
            "ram_gb": 4,
            "game_dir": str(launcher_core.default_game_directory()),
            "selected_profile": "",
            "version": "",
            "loader": "Fabric",
            "skin_path": "",
            "skin_model": "Classic",
            "java_path": "",
        }
        try:
            if CONFIG_FILE.exists():
                junction_check = getattr(CONFIG_FILE, "is_junction", None)
                if CONFIG_FILE.is_symlink() or (callable(junction_check) and junction_check()):
                    raise OSError("config.json is a link")
                if CONFIG_FILE.stat().st_size > 1024 * 1024:
                    raise OSError("config.json exceeds the 1 MB limit")
                saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self.config_data.update(saved)
        except (OSError, json.JSONDecodeError):
            self.config_data["config_warning"] = "config.json пошкоджений. Буде створено нові налаштування."
        try:
            self.config_data["ram_gb"] = min(16, max(2, int(self.config_data["ram_gb"])))
        except (TypeError, ValueError):
            self.config_data["ram_gb"] = 4
        if self.config_data.get("loader") not in LOADERS:
            self.config_data["loader"] = "Fabric"
        if self.config_data.get("skin_model") not in {"Classic", "Slim"}:
            self.config_data["skin_model"] = "Classic"
        ctk.set_appearance_mode("dark")

    def _save_config(self) -> None:
        temporary = CONFIG_FILE.with_name(f".{CONFIG_FILE.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(self.config_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(CONFIG_FILE)
        except OSError as exc:
            self._log(f"Не вдалося зберегти налаштування: {exc}")
            temporary.unlink(missing_ok=True)

    def _build_shell(self) -> None:
        self.header = ctk.CTkFrame(self, height=78, corner_radius=0, fg_color=COLORS["background"])
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.grid_propagate(False)
        self.header.grid_columnconfigure(1, weight=1)
        brand = ctk.CTkFrame(self.header, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="w", padx=(24, 0), pady=13)
        mark = ctk.CTkLabel(
            brand, text="N", width=42, height=42, corner_radius=13,
            fg_color=COLORS["accent"], text_color="#ffffff", font=ctk.CTkFont("Segoe UI", 23, "bold"),
        )
        mark.pack(side="left", padx=(0, 12))
        brand_text = ctk.CTkFrame(brand, fg_color="transparent")
        brand_text.pack(side="left")
        ctk.CTkLabel(brand_text, text="NeoLauncher", font=ctk.CTkFont("Segoe UI", 20, "bold"), text_color=COLORS["text"]).pack(anchor="w")
        ctk.CTkLabel(brand_text, text="MINECRAFT, YOUR WAY", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).pack(anchor="w")

        self.compact_nav = ctk.CTkFrame(self.header, fg_color="transparent")
        self.compact_nav.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 8))
        self.compact_nav.grid_remove()

        self.status_pill = ctk.CTkLabel(
            self.header, text="●  ПІДКЛЮЧЕННЯ…", text_color=COLORS["mint"],
            fg_color=COLORS["surface"], corner_radius=16, padx=14, pady=8,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
        )
        self.status_pill.grid(row=0, column=2, padx=(8, 12), pady=17)
        ctk.CTkButton(
            self.header, text="⚙", width=42, height=42, corner_radius=13,
            fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"],
            font=ctk.CTkFont(size=18), command=self.open_settings,
        ).grid(row=0, column=3, padx=(0, 24), pady=17)

        self.body = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.body.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 8))
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, weight=0)
        self.body.grid_columnconfigure(1, weight=1)

        self.sidebar = ctk.CTkFrame(self.body, width=210, corner_radius=18, fg_color=COLORS["surface"])
        self.sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 12), pady=2)
        self.sidebar.grid_propagate(False)
        ctk.CTkLabel(self.sidebar, text="WORKSPACE", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).pack(
            anchor="w", padx=20, pady=(23, 10)
        )
        self.sidebar_nav = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.sidebar_nav.pack(fill="x", padx=10)
        ctk.CTkFrame(self.sidebar, height=1, fg_color=COLORS["border"]).pack(fill="x", padx=16, pady=18)
        ctk.CTkLabel(self.sidebar, text="ОФЛАЙН-ПРОФІЛЬ", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).pack(
            anchor="w", padx=20, pady=(0, 9)
        )
        self.sidebar_user = ctk.CTkLabel(self.sidebar, text="Player", font=ctk.CTkFont("Segoe UI", 14, "bold"), text_color=COLORS["text"])
        self.sidebar_user.pack(anchor="w", padx=20)
        self.sidebar_ram = ctk.CTkLabel(self.sidebar, text="4 GB RAM", font=ctk.CTkFont("Segoe UI", 11), text_color=COLORS["muted"])
        self.sidebar_ram.pack(anchor="w", padx=20, pady=(2, 0))
        ctk.CTkLabel(self.sidebar, text="NEOLAUNCHER  •  1.0", font=ctk.CTkFont("Segoe UI", 9), text_color="#65718a").pack(
            side="bottom", anchor="w", padx=20, pady=17
        )

        self.view_container = ctk.CTkFrame(self.body, fg_color="transparent", corner_radius=0)
        self.view_container.grid(row=0, column=1, sticky="nsew")
        self.view_container.grid_columnconfigure(0, weight=1)
        self.view_container.grid_rowconfigure(1, weight=1)
        self.mobile_nav = ctk.CTkFrame(self.view_container, corner_radius=13, fg_color=COLORS["surface"])
        self.mobile_nav.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.mobile_nav.grid_remove()
        self.page_stack = ctk.CTkFrame(self.view_container, fg_color="transparent", corner_radius=0)
        self.page_stack.grid(row=1, column=0, sticky="nsew")
        self.page_stack.grid_rowconfigure(0, weight=1)
        self.page_stack.grid_columnconfigure(0, weight=1)

        self.global_progress = ctk.CTkProgressBar(self, height=5, corner_radius=3, progress_color=COLORS["mint"], fg_color=COLORS["surface_raised"])
        self.global_progress.grid(row=2, column=0, sticky="ew", padx=15, pady=(0, 5))
        self.global_progress.set(0)

        self.console_frame = ctk.CTkFrame(self, corner_radius=14, fg_color=COLORS["surface"])
        self.console_frame.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 12))
        self.console_frame.grid_columnconfigure(0, weight=1)
        console_header = ctk.CTkFrame(self.console_frame, fg_color="transparent")
        console_header.grid(row=0, column=0, sticky="ew", padx=12, pady=(7, 3))
        console_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(console_header, text="LIVE CONSOLE", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).grid(row=0, column=0, sticky="w")
        self.console_toggle = ctk.CTkButton(
            console_header, text="Показати", width=76, height=24, corner_radius=8,
            fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"], command=self._toggle_console,
        )
        self.console_toggle.grid(row=0, column=1, sticky="e")
        self.log_box = ctk.CTkTextbox(self.console_frame, height=96, wrap="word", fg_color="#0b101a", text_color="#b8c4d9")
        self.log_box.configure(state="disabled")
        self.console_open = False
        self._log("NeoLauncher готовий до роботи.")
        if self.config_data.get("config_warning"):
            self._log(self.config_data["config_warning"])

        self.nav_buttons: dict[str, list[ctk.CTkButton]] = {key: [] for key in ("home", "versions", "mods", "packs")}
        self._create_nav(self.sidebar_nav, compact=False)
        self._create_nav(self.mobile_nav, compact=True)

    def _create_nav(self, parent, compact: bool) -> None:
        items = [
            ("home", "⌂", "Огляд"),
            ("versions", "◈", "Версії та профілі"),
            ("mods", "▦", "Моди"),
            ("packs", "▧", "Збірки Modrinth"),
        ]
        for key, icon, title in items:
            text = f"{icon}  {title}"
            button = ctk.CTkButton(
                parent,
                text=text,
                anchor="w" if not compact else "center",
                height=38 if compact else 44,
                corner_radius=11,
                fg_color="transparent",
                hover_color=COLORS["surface_hover"],
                text_color=COLORS["muted"],
                font=ctk.CTkFont("Segoe UI", 12 if compact else 13, "bold" if not compact else "normal"),
                command=lambda page=key: self._show_page(page),
            )
            if compact:
                button.pack(side="left", fill="x", expand=True, padx=3, pady=4)
            else:
                button.pack(fill="x", pady=3)
            self.nav_buttons[key].append(button)

    def _build_pages(self) -> None:
        self.pages = {}
        for key in ("home", "versions", "mods", "packs"):
            page = ctk.CTkScrollableFrame(self.page_stack, corner_radius=0, fg_color="transparent")
            page.grid(row=0, column=0, sticky="nsew")
            page.grid_columnconfigure(0, weight=1)
            self.pages[key] = page
        self._build_home(self.pages["home"])
        self._build_versions(self.pages["versions"])
        self._build_mods(self.pages["mods"])
        self._build_packs(self.pages["packs"])

    def _build_home(self, page) -> None:
        hero = ctk.CTkFrame(page, corner_radius=22, fg_color="#17172b", border_width=1, border_color="#39335d")
        hero.grid(row=0, column=0, sticky="ew", pady=(3, 13))
        hero.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hero, text="ТВІЙ СВІТ. ТВОЇ ПРАВИЛА.", font=ctk.CTkFont("Segoe UI", 10, "bold"), text_color=COLORS["mint"]).grid(
            row=0, column=0, sticky="w", padx=24, pady=(22, 5)
        )
        ctk.CTkLabel(hero, text="Minecraft,\nбез зайвих кроків.", justify="left", anchor="w", text_color=COLORS["text"],
                     font=ctk.CTkFont("Segoe UI", 27, "bold")).grid(row=1, column=0, sticky="w", padx=24)
        ctk.CTkLabel(hero, text="Версії, моди й збірки в одному охайному просторі.", text_color="#a7acc4",
                     font=ctk.CTkFont("Segoe UI", 12)).grid(row=2, column=0, sticky="w", padx=24, pady=(6, 14))
        profile_row = ctk.CTkFrame(hero, fg_color="transparent")
        profile_row.grid(row=3, column=0, sticky="ew", padx=20, pady=(0, 20))
        profile_row.grid_columnconfigure(0, weight=1)
        self.home_profile_menu = ctk.CTkOptionMenu(
            profile_row, values=["Завантаження профілів…"], command=self._select_profile_label,
            fg_color="#25233f", button_color=COLORS["accent"], button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["surface_raised"], text_color=COLORS["text"], height=38,
        )
        self.home_profile_menu.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.play_button = ctk.CTkButton(
            profile_row, text="▶  ГРАТИ", height=42, width=144, corner_radius=12,
            fg_color=COLORS["mint"], hover_color="#47d3a7", text_color="#07130f",
            font=ctk.CTkFont("Segoe UI", 13, "bold"), command=self._launch_game,
        )
        self.play_button.grid(row=0, column=1, sticky="e")

        self.home_cards = ctk.CTkFrame(page, fg_color="transparent")
        self.home_cards.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.home_cards.grid_columnconfigure(0, weight=6, uniform="homecards")
        self.home_cards.grid_columnconfigure(1, weight=5, uniform="homecards")
        self.selected_card = ctk.CTkFrame(self.home_cards, corner_radius=18, fg_color=COLORS["surface"])
        self.selected_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(self.selected_card, text="ПОТОЧНИЙ ПРОФІЛЬ", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).pack(
            anchor="w", padx=17, pady=(16, 7)
        )
        self.home_profile_name = ctk.CTkLabel(self.selected_card, text="Профіль не вибрано", font=ctk.CTkFont("Segoe UI", 18, "bold"), text_color=COLORS["text"])
        self.home_profile_name.pack(anchor="w", padx=17)
        self.home_profile_meta = ctk.CTkLabel(self.selected_card, text="Встановіть версію або збірку", font=ctk.CTkFont("Segoe UI", 11), text_color=COLORS["muted"])
        self.home_profile_meta.pack(anchor="w", padx=17, pady=(4, 14))
        self.home_profile_path = ctk.CTkLabel(self.selected_card, text="Інстанси ізольовані один від одного", font=ctk.CTkFont("Segoe UI", 10), text_color="#707e98")
        self.home_profile_path.pack(anchor="w", padx=17, pady=(0, 15))

        self.skin_card = ctk.CTkFrame(self.home_cards, corner_radius=18, fg_color=COLORS["surface"])
        self.skin_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(self.skin_card, text="ТВІЙ СКІН", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["muted"]).pack(
            anchor="w", padx=16, pady=(14, 5)
        )
        skin_row = ctk.CTkFrame(self.skin_card, fg_color="transparent")
        skin_row.pack(fill="x", padx=12, pady=(0, 5))
        skin_row.grid_columnconfigure(1, weight=1)
        self.skin_texture_label = ctk.CTkLabel(skin_row, text="", width=116, height=116, fg_color="#20283a", corner_radius=12)
        self.skin_texture_label.grid(row=0, column=0, rowspan=2, padx=(0, 12), pady=4)
        self.skin_head_label = ctk.CTkLabel(skin_row, text="N", width=38, height=38, corner_radius=12, fg_color=COLORS["surface_raised"], text_color=COLORS["mint"], font=ctk.CTkFont(size=17, weight="bold"))
        self.skin_head_label.grid(row=0, column=1, sticky="w", pady=(6, 0))
        self.skin_caption = ctk.CTkLabel(skin_row, text="Локальний скін", text_color=COLORS["text"], font=ctk.CTkFont("Segoe UI", 12, "bold"), anchor="w")
        self.skin_caption.grid(row=1, column=1, sticky="nw", pady=(5, 0))
        skin_actions = ctk.CTkFrame(self.skin_card, fg_color="transparent")
        skin_actions.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkButton(skin_actions, text="Вибрати PNG", height=30, corner_radius=9, command=self._select_skin).pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.skin_model_menu = ctk.CTkOptionMenu(
            skin_actions, values=["Classic", "Slim"], width=92, height=30,
            command=self._skin_model_changed, fg_color=COLORS["surface_raised"], button_color=COLORS["accent"],
        )
        self.skin_model_menu.set(self.config_data["skin_model"])
        self.skin_model_menu.pack(side="left")
        ctk.CTkButton(self.skin_card, text="Налаштувати локальний скін у вибраному профілі", height=30,
                      fg_color="transparent", border_width=1, border_color=COLORS["border"],
                      hover_color=COLORS["surface_hover"], command=self._configure_skin).pack(fill="x", padx=12, pady=(0, 12))

        lower = ctk.CTkFrame(page, fg_color="transparent")
        lower.grid(row=2, column=0, sticky="ew")
        lower.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(lower, text="Швидкий доступ", font=ctk.CTkFont("Segoe UI", 17, "bold"), text_color=COLORS["text"]).grid(
            row=0, column=0, sticky="w", pady=(8, 8)
        )
        quick = ctk.CTkFrame(lower, fg_color="transparent")
        quick.grid(row=1, column=0, sticky="ew")
        for column in range(3):
            quick.grid_columnconfigure(column, weight=1, uniform="quick")
        self._quick_card(quick, 0, "◈", "Версії", "Додай Vanilla або модлоадер", lambda: self._show_page("versions"))
        self._quick_card(quick, 1, "▦", "Моди", "Знайди й увімкни моди", lambda: self._show_page("mods"))
        self._quick_card(quick, 2, "▧", "Збірки", "Імпортуй Modrinth .mrpack", lambda: self._show_page("packs"))

    def _quick_card(self, parent, column: int, icon: str, title: str, subtitle: str, command) -> None:
        card = ctk.CTkFrame(parent, corner_radius=15, fg_color=COLORS["surface"])
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 5, 0 if column == 2 else 5), pady=3)
        ctk.CTkLabel(card, text=icon, text_color=COLORS["mint"], font=ctk.CTkFont(size=20)).pack(anchor="w", padx=13, pady=(11, 1))
        ctk.CTkLabel(card, text=title, text_color=COLORS["text"], font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(anchor="w", padx=13)
        ctk.CTkLabel(card, text=subtitle, text_color=COLORS["muted"], font=ctk.CTkFont("Segoe UI", 10), wraplength=175, justify="left").pack(anchor="w", padx=13, pady=(2, 8))
        ctk.CTkButton(card, text="Відкрити →", height=26, anchor="w", fg_color="transparent", hover_color=COLORS["surface_hover"], command=command).pack(fill="x", padx=6, pady=(0, 5))

    def _build_versions(self, page) -> None:
        self._page_heading(page, "Версії та профілі", "Створи окремий інстанс Minecraft або керуй уже встановленим.")
        form = ctk.CTkFrame(page, corner_radius=18, fg_color=COLORS["surface"])
        form.grid(row=1, column=0, sticky="ew", pady=(0, 13))
        form.grid_columnconfigure(0, weight=1, uniform="versionform")
        form.grid_columnconfigure(1, weight=1, uniform="versionform")
        ctk.CTkLabel(form, text="НОВИЙ ПРОФІЛЬ", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["mint"]).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=17, pady=(15, 9)
        )
        self.remote_version_menu = ctk.CTkOptionMenu(
            form, values=["Завантаження версій…"], height=38,
            fg_color=COLORS["surface_raised"], button_color=COLORS["accent"], button_hover_color=COLORS["accent_hover"],
        )
        self.remote_version_menu.grid(row=1, column=0, sticky="ew", padx=(16, 6), pady=5)
        self.loader_menu = ctk.CTkOptionMenu(
            form, values=list(LOADERS), height=38, command=self._loader_changed,
            fg_color=COLORS["surface_raised"], button_color=COLORS["accent"],
        )
        self.loader_menu.set(self.config_data["loader"])
        self.loader_menu.grid(row=1, column=1, sticky="ew", padx=(6, 16), pady=5)
        self.install_profile_button = ctk.CTkButton(
            form, text="↓  Завантажити та встановити", height=40, corner_radius=11,
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"], command=self._install_profile,
        )
        self.install_profile_button.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(9, 9))
        self.install_progress = ctk.CTkProgressBar(form, progress_color=COLORS["mint"], fg_color=COLORS["surface_raised"])
        self.install_progress.grid(row=3, column=0, columnspan=2, sticky="ew", padx=17, pady=(0, 5))
        self.install_progress.set(0)
        ctk.CTkLabel(form, text="Модифіковані профілі мають власні теки mods, saves, logs і налаштувань.",
                     text_color=COLORS["muted"], font=ctk.CTkFont("Segoe UI", 10)).grid(row=4, column=0, columnspan=2, sticky="w", padx=17, pady=(3, 14))

        section = ctk.CTkFrame(page, fg_color="transparent")
        section.grid(row=2, column=0, sticky="ew")
        section.grid_columnconfigure(0, weight=1)
        title_row = ctk.CTkFrame(section, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="ew", pady=(3, 8))
        title_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(title_row, text="Твої інстанси", font=ctk.CTkFont("Segoe UI", 17, "bold"), text_color=COLORS["text"]).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(title_row, text="↻  Оновити", width=105, height=30, fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"], command=self._refresh_launcher_data).grid(row=0, column=1, sticky="e")
        self.profile_list = ctk.CTkFrame(section, fg_color="transparent")
        self.profile_list.grid(row=1, column=0, sticky="ew")
        self.profile_list.grid_columnconfigure(0, weight=1)

    def _build_mods(self, page) -> None:
        self._page_heading(page, "Модифікації", "Обкладинки з Modrinth. Моди встановлюються тільки у сумісний інстанс.")
        controls = ctk.CTkFrame(page, corner_radius=16, fg_color=COLORS["surface"])
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        controls.grid_columnconfigure(0, weight=1)
        self.mod_query = ctk.CTkEntry(controls, placeholder_text="Наприклад, Sodium, Iris, minimap…", height=38)
        self.mod_query.grid(row=0, column=0, sticky="ew", padx=(12, 7), pady=11)
        self.mod_version_menu = ctk.CTkOptionMenu(controls, values=["1.21.1"], height=38, width=116, fg_color=COLORS["surface_raised"], button_color=COLORS["accent"])
        self.mod_version_menu.grid(row=0, column=1, padx=5, pady=11)
        self.mod_loader_menu = ctk.CTkOptionMenu(controls, values=list(MOD_LOADERS), height=38, width=112, fg_color=COLORS["surface_raised"], button_color=COLORS["accent"])
        self.mod_loader_menu.set("Fabric")
        self.mod_loader_menu.grid(row=0, column=2, padx=5, pady=11)
        self.search_mod_button = ctk.CTkButton(controls, text="Пошук", width=98, height=38, command=self._search_mods)
        self.search_mod_button.grid(row=0, column=3, padx=(5, 12), pady=11)
        ctk.CTkLabel(page, text="Результати", font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=COLORS["text"]).grid(row=2, column=0, sticky="w", pady=(5, 5))
        self.mod_results = ctk.CTkFrame(page, fg_color="transparent")
        self.mod_results.grid(row=3, column=0, sticky="ew")
        self.mod_results.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(page, text="Встановлено у вибраному інстансі", font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=COLORS["text"]).grid(row=4, column=0, sticky="w", pady=(16, 5))
        self.installed_mods = ctk.CTkFrame(page, fg_color="transparent")
        self.installed_mods.grid(row=5, column=0, sticky="ew")
        self.installed_mods.grid_columnconfigure(0, weight=1)

    def _build_packs(self, page) -> None:
        self._page_heading(page, "Збірки Modrinth", "Встановлюй готові .mrpack інстанси з окремими модами й налаштуваннями.")
        controls = ctk.CTkFrame(page, corner_radius=16, fg_color=COLORS["surface"])
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        controls.grid_columnconfigure(0, weight=1)
        self.pack_query = ctk.CTkEntry(controls, placeholder_text="Назва збірки або жанр…", height=38)
        self.pack_query.grid(row=0, column=0, sticky="ew", padx=(12, 7), pady=11)
        self.search_pack_button = ctk.CTkButton(controls, text="Знайти збірки", width=125, height=38, command=self._search_packs)
        self.search_pack_button.grid(row=0, column=1, padx=5, pady=11)
        ctk.CTkButton(controls, text="Імпортувати .mrpack", width=150, height=38,
                      fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"],
                      command=self._import_local_pack).grid(row=0, column=2, padx=(5, 12), pady=11)
        note = ctk.CTkFrame(page, corner_radius=12, fg_color="#17172b", border_width=1, border_color="#39335d")
        note.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(note, text="БЕЗПЕКА ЗБІРОК", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=COLORS["mint"]).pack(anchor="w", padx=13, pady=(9, 2))
        ctk.CTkLabel(note, text="Файли перевіряються за SHA-1/SHA-512; шляхи ZIP перевіряються перед розпакуванням. Моди все одно є виконуваним кодом.",
                     text_color="#b2b9cf", font=ctk.CTkFont("Segoe UI", 10), wraplength=680, justify="left").pack(anchor="w", padx=13, pady=(0, 9))
        ctk.CTkLabel(page, text="Каталог збірок", font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=COLORS["text"]).grid(row=3, column=0, sticky="w", pady=(0, 5))
        self.pack_results = ctk.CTkFrame(page, fg_color="transparent")
        self.pack_results.grid(row=4, column=0, sticky="ew")
        self.pack_results.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(page, text="Встановлені збірки", font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=COLORS["text"]).grid(row=5, column=0, sticky="w", pady=(16, 5))
        self.installed_packs = ctk.CTkFrame(page, fg_color="transparent")
        self.installed_packs.grid(row=6, column=0, sticky="ew")
        self.installed_packs.grid_columnconfigure(0, weight=1)

    def _page_heading(self, parent, title: str, subtitle: str) -> None:
        heading = ctk.CTkFrame(parent, fg_color="transparent")
        heading.grid(row=0, column=0, sticky="ew", pady=(7, 13))
        heading.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(heading, text=title, font=ctk.CTkFont("Segoe UI", 24, "bold"), text_color=COLORS["text"]).grid(
            row=0, column=0, sticky="w", pady=(0, 2)
        )
        ctk.CTkLabel(heading, text=subtitle, font=ctk.CTkFont("Segoe UI", 11), text_color=COLORS["muted"], wraplength=760, justify="left").grid(
            row=1, column=0, sticky="w"
        )

    def _show_page(self, page: str) -> None:
        if page not in self.pages:
            return
        self.current_page = page
        for frame in self.pages.values():
            frame.grid_remove()
        self.pages[page].grid()
        for key, buttons in self.nav_buttons.items():
            for button in buttons:
                button.configure(
                    fg_color="#282445" if key == page else "transparent",
                    text_color=COLORS["text"] if key == page else COLORS["muted"],
                )
        if page == "mods":
            self._refresh_installed_mods()
        elif page == "packs":
            self._render_installed_packs()

    def _on_resize(self, event) -> None:
        if event.widget is not self:
            return
        width = event.width
        mobile = width < 1100
        if mobile and self.sidebar.winfo_manager():
            self.sidebar.grid_remove()
            self.body.grid_columnconfigure(0, weight=1)
            self.body.grid_columnconfigure(1, weight=0)
            self.view_container.grid(row=0, column=0, sticky="nsew")
            self.mobile_nav.grid(row=0, column=0, sticky="ew", pady=(0, 8))
            self.page_stack.grid(row=1, column=0, sticky="nsew")
            self.header.configure(height=78)
        elif not mobile and not self.sidebar.winfo_manager():
            self.mobile_nav.grid_remove()
            self.sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 12), pady=2)
            self.body.grid_columnconfigure(0, weight=0)
            self.body.grid_columnconfigure(1, weight=1)
            self.view_container.grid(row=0, column=1, sticky="nsew")
            self.page_stack.grid(row=1, column=0, sticky="nsew")
            self.header.configure(height=78)
        if hasattr(self, "home_cards"):
            self._layout_home(width)

    def _layout_home(self, width: int) -> None:
        if width < 1080:
            self.selected_card.grid_configure(row=0, column=0, columnspan=2, padx=0, pady=(0, 8))
            self.skin_card.grid_configure(row=1, column=0, columnspan=2, padx=0, pady=0)
        else:
            self.selected_card.grid_configure(row=0, column=0, columnspan=1, padx=(0, 6), pady=0)
            self.skin_card.grid_configure(row=0, column=1, columnspan=1, padx=(6, 0), pady=0)

    def _toggle_console(self) -> None:
        if self.console_open:
            self.log_box.grid_remove()
            self.console_toggle.configure(text="Показати")
        else:
            self.log_box.grid(row=1, column=0, sticky="ew", padx=9, pady=(0, 9))
            self.console_toggle.configure(text="Згорнути")
        self.console_open = not self.console_open

    def _log(self, message: str) -> None:
        if not hasattr(self, "log_box"):
            return
        self.log_box.configure(state="normal")
        self.log_box.insert("end", str(message) + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _status(self, text: str, good: bool = True) -> None:
        dot = "●"
        self.status_pill.configure(text=f"{dot}  {text.upper()}", text_color=COLORS["mint"] if good else COLORS["danger"])

    def _start_task(self, label: str, operation) -> None:
        if self.busy:
            self._log("Зачекай завершення поточної операції.")
            return
        self.busy = True
        self._status(label)
        self.global_progress.set(0.03)
        self.events.put(("busy", True))

        def worker() -> None:
            try:
                result = operation()
                self.events.put(("task_result", result))
            except Exception as exc:
                self.events.put(("task_error", str(exc)))
            finally:
                self.events.put(("busy", False))

        threading.Thread(target=worker, name="neolauncher-task", daemon=True).start()

    def _refresh_launcher_data(self) -> None:
        game_dir = self._game_dir()

        def operation():
            profiles = instance_manager.list_profiles(game_dir)
            try:
                versions = launcher_core.available_versions()
                warning = ""
            except Exception as exc:
                versions = []
                warning = f"Не вдалося отримати список релізів з мережі: {exc}"
            return {"kind": "launcher_data", "profiles": profiles, "versions": versions, "warning": warning}

        self._start_task("Оновлення", operation)

    def _game_dir(self) -> Path:
        return Path(str(self.config_data.get("game_dir") or launcher_core.default_game_directory())).expanduser()

    def _set_profiles(self, profiles: list[dict], preferred_id: str = "") -> None:
        self.profiles = profiles
        self.profile_by_label = {}
        for profile in profiles:
            label = f"{profile['name']}   ·   {profile['loader']} / {profile['game_version']}"
            if label in self.profile_by_label:
                label += f"  [{profile['id']}]"
            self.profile_by_label[label] = profile
        labels = list(self.profile_by_label)
        if not labels:
            labels = ["Немає встановлених інстансів"]
        self.home_profile_menu.configure(values=labels)
        wanted = (
            preferred_id
            or self.selected_profile_id
            or str(self.config_data.get("selected_profile", ""))
            or str(self.config_data.get("version", ""))
        )
        chosen = next((label for label, profile in self.profile_by_label.items() if profile["id"] == wanted), labels[0])
        self.home_profile_menu.set(chosen)
        self.selected_profile_id = self.profile_by_label[chosen]["id"] if chosen in self.profile_by_label else ""
        if self.selected_profile_id:
            self.config_data["selected_profile"] = self.selected_profile_id
            selected = self._active_profile()
            if selected:
                self.config_data["version"] = selected["version"]
        self._update_home_profile()
        self._render_profile_list()
        self._refresh_installed_mods()
        self._render_installed_packs()
        if self._active_profile():
            self._sync_mod_filters(self._active_profile())
        else:
            self.config_data["selected_profile"] = ""
            self.config_data["version"] = ""
        self._save_config()

    def _select_profile_label(self, label: str) -> None:
        profile = self.profile_by_label.get(label)
        if not profile:
            return
        self.selected_profile_id = profile["id"]
        self.config_data["selected_profile"] = profile["id"]
        self.config_data["version"] = profile["version"]
        self._save_config()
        self._update_home_profile()
        self._sync_mod_filters(profile)
        self._refresh_installed_mods()

    def _loader_changed(self, value: str) -> None:
        self.config_data["loader"] = value
        self._save_config()

    def _active_profile(self) -> dict | None:
        return next((profile for profile in self.profiles if profile["id"] == self.selected_profile_id), None)

    def _profile_dir(self, profile: dict | None = None) -> Path:
        selected = profile or self._active_profile()
        if not selected:
            raise ValueError("Спершу встанови або вибери інстанс.")
        return instance_manager.profile_directory(self._game_dir(), selected)

    def _update_home_profile(self) -> None:
        profile = self._active_profile()
        if profile:
            self.home_profile_name.configure(text=profile["name"])
            kind = "Modrinth збірка" if profile["kind"] == "modpack" else "Окремий профіль"
            self.home_profile_meta.configure(text=f"Minecraft {profile['game_version']}   ·   {profile['loader']}   ·   {kind}")
            missing = "  ·  runtime відсутній" if profile.get("runtime_missing") else ""
            self.home_profile_path.configure(text=f"Дані: profiles/{profile['instance_key']}{missing}")
            self.play_button.configure(state="disabled" if profile.get("runtime_missing") else "normal")
        else:
            self.home_profile_name.configure(text="Профіль не вибрано")
            self.home_profile_meta.configure(text="Встанови версію або збірку, щоб почати")
            self.home_profile_path.configure(text="Кожен інстанс має окремі моди й світи")
            self.play_button.configure(state="normal")
        username = str(self.config_data.get("username", "Player"))
        self.sidebar_user.configure(text=username)
        self.sidebar_ram.configure(text=f"{self.config_data.get('ram_gb', 4)} GB RAM")
        self.skin_head_label.configure(text="" if self.skin_head_image else (username[:1].upper() or "N"))

    def _sync_mod_filters(self, profile: dict) -> None:
        version = profile["game_version"]
        values = self.remote_versions or [version]
        self.mod_version_menu.configure(values=values)
        self.mod_version_menu.set(version)
        if profile["loader"] in MOD_LOADERS:
            self.mod_loader_menu.set(profile["loader"])

    def _install_profile(self) -> None:
        game_version = self.remote_version_menu.get()
        loader = self.loader_menu.get()
        if game_version in {"", "Завантаження версій…", "Версії недоступні"}:
            messagebox.showerror("NeoLauncher", "Список релізів недоступний. Перевір з’єднання й онови сторінку.", parent=self)
            return
        self.config_data["loader"] = loader
        self._save_config()
        root = self._game_dir()

        def operation():
            profile_id = launcher_core.install_profile(game_version, loader, root, self._progress_callback)
            return {"kind": "version_installed", "profile_id": profile_id}

        self._start_task(f"Встановлення {game_version}", operation)

    def _launch_game(self) -> None:
        profile = self._active_profile()
        if not profile or profile.get("runtime_missing"):
            messagebox.showinfo("NeoLauncher", "Спершу встанови або вибери профіль Minecraft.", parent=self)
            self._show_page("versions")
            return
        username = str(self.config_data.get("username", "")).strip()
        if not USERNAME_PATTERN.fullmatch(username):
            messagebox.showerror("Нікнейм", "Нік має містити 3–16 символів: A–Z, цифри або _. Вкажи його в налаштуваннях.", parent=self)
            self.open_settings()
            return
        root = self._game_dir()
        ram = int(self.config_data.get("ram_gb", 4))
        java_path = str(self.config_data.get("java_path", "")).strip() or None

        def operation():
            return_code = launcher_core.launch_game(
                profile["version"], root, username, ram,
                lambda line: self.events.put(("log", line)),
                instance_id=profile["instance_key"], java_path=java_path,
            )
            return {"kind": "game_exit", "return_code": return_code}

        self._start_task("Гра запущена", operation)

    def _select_skin(self) -> None:
        selected = filedialog.askopenfilename(
            title="Вибери PNG текстуру гравця", filetypes=[("PNG skin", "*.png")], parent=self,
        )
        if not selected:
            return
        try:
            size = skin_manager.validate_skin(selected)
            self.config_data["skin_path"] = selected
            self.config_data["skin_size"] = f"{size[0]}×{size[1]}"
            self._save_config()
            self._update_skin_preview()
        except (ValueError, OSError) as exc:
            messagebox.showerror("Некоректний скін", str(exc), parent=self)

    def _update_skin_preview(self) -> None:
        source = str(self.config_data.get("skin_path", ""))
        if not source or not Path(source).is_file():
            self.skin_texture_label.configure(image=None, text="PNG\n64 × 64", text_color=COLORS["muted"])
            self.skin_caption.configure(text="Вибери локальний скін", text_color=COLORS["muted"])
            return
        try:
            texture = skin_manager.make_texture_preview(source)
            self.skin_texture_image = ctk.CTkImage(light_image=texture, dark_image=texture, size=(116, 116))
            self.skin_texture_label.configure(image=self.skin_texture_image, text="")
            self.skin_caption.configure(text=Path(source).name, text_color=COLORS["text"])
            head = skin_manager.make_preview(source, 38)
            self.skin_head_image = ctk.CTkImage(light_image=head, dark_image=head, size=(38, 38))
            self.skin_head_label.configure(image=self.skin_head_image, text="")
        except (ValueError, OSError) as exc:
            self.skin_caption.configure(text=f"Скін недоступний: {exc}", text_color=COLORS["danger"])

    def _skin_model_changed(self, value: str) -> None:
        self.config_data["skin_model"] = value
        self._save_config()

    def _configure_skin(self) -> None:
        source = str(self.config_data.get("skin_path", ""))
        profile = self._active_profile()
        if not profile:
            messagebox.showerror("Скін", "Спершу встанови та вибери Fabric або Forge профіль.", parent=self)
            return
        if profile["loader"] not in {"Fabric", "Forge"}:
            messagebox.showerror("Скін", "CustomSkinLoader сумісний із вибраним профілем лише на Fabric або Forge.", parent=self)
            return
        if not source or not Path(source).is_file():
            messagebox.showerror("Скін", "Вибери PNG файл скіна.", parent=self)
            return
        root = self._profile_dir(profile)
        username = str(self.config_data.get("username", "Player"))
        model = str(self.config_data.get("skin_model", "Classic"))

        def operation():
            output = skin_manager.configure_skin(
                source, username, model, root, profile["game_version"], profile["loader"],
            )
            return {"kind": "skin_configured", "path": str(output)}

        self._start_task("Налаштування скіна", operation)

    def _refresh_installed_mods(self) -> None:
        if not hasattr(self, "installed_mods"):
            return
        for child in self.installed_mods.winfo_children():
            child.destroy()
        profile = self._active_profile()
        if not profile:
            self._empty_state(self.installed_mods, "Вибери інстанс, щоб переглянути його моди.")
            return
        try:
            installed = mod_manager.list_mods(self._profile_dir(profile))
        except (OSError, ValueError):
            installed = []
        if not installed:
            self._empty_state(self.installed_mods, "У цьому інстансі ще немає модів.")
            return
        for path in installed:
            self._render_installed_mod(path)

    def _render_installed_mod(self, path: Path) -> None:
        row = ctk.CTkFrame(self.installed_mods, corner_radius=12, fg_color=COLORS["surface"])
        row.pack(fill="x", pady=3)
        row.grid_columnconfigure(0, weight=1)
        enabled = path.suffix.lower() == ".jar"
        ctk.CTkLabel(row, text=path.name, anchor="w", text_color=COLORS["text"], font=ctk.CTkFont("Segoe UI", 11, "bold")).grid(
            row=0, column=0, sticky="ew", padx=12, pady=10
        )
        ctk.CTkButton(row, text="Вимкнути" if enabled else "Увімкнути", width=92, height=30,
                      fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"],
                      command=lambda item=path: self._change_mod(item, False)).grid(row=0, column=1, padx=4, pady=6)
        ctk.CTkButton(row, text="Видалити", width=78, height=30, fg_color="#4a222d", hover_color="#71303c",
                      command=lambda item=path: self._change_mod(item, True)).grid(row=0, column=2, padx=(4, 9), pady=6)

    def _change_mod(self, path: Path, delete: bool) -> None:
        try:
            active_dir = self._profile_dir()
        except ValueError as exc:
            messagebox.showerror("NeoLauncher", str(exc), parent=self)
            return
        if delete and not messagebox.askyesno("Видалити мод?", f"Файл {path.name} буде видалено безповоротно.", parent=self):
            return

        def operation():
            if delete:
                mod_manager.delete_mod(path, active_dir)
                return {"kind": "mod_changed", "message": f"Видалено {path.name}."}
            changed = mod_manager.toggle_mod(path, active_dir)
            return {"kind": "mod_changed", "message": f"Статус мода змінено: {changed.name}."}

        self._start_task("Оновлення модів", operation)

    def _search_mods(self) -> None:
        query = self.mod_query.get().strip()
        version = self.mod_version_menu.get()
        loader = self.mod_loader_menu.get()

        def operation():
            hits = mod_manager.search_mods(query, version, loader, limit=12)
            return {"kind": "mods_found", "hits": hits, "version": version, "loader": loader}

        self._start_task("Пошук Modrinth", operation)

    def _install_mod(self, hit: dict, version: str, loader: str) -> None:
        profile = self._active_profile()
        if not profile:
            messagebox.showerror("Потрібен профіль", "Спершу встанови або вибери відповідний інстанс.", parent=self)
            self._show_page("versions")
            return
        if profile["loader"] != loader or profile["game_version"] != version:
            messagebox.showerror("Несумісний профіль", f"Вибраний мод сумісний із {loader} / Minecraft {version}. Перемкнись на відповідний інстанс.", parent=self)
            return
        if not messagebox.askyesno(
            "Встановити мод?",
            f"{hit.get('title', 'Цей мод')} буде додано в активний інстанс. Моди є стороннім виконуваним кодом. Продовжити?",
            parent=self,
        ):
            return
        target = self._profile_dir(profile)
        project_id = str(hit.get("project_id", ""))

        def operation():
            installed = mod_manager.install_mod(project_id, version, loader, target, self._progress_callback)
            return {"kind": "mod_installed", "title": hit.get("title", project_id), "path": str(installed)}

        self._start_task(f"Завантаження {hit.get('title', 'мода')}", operation)

    def _search_packs(self) -> None:
        query = self.pack_query.get().strip()

        def operation():
            hits = modpack_manager.search_modpacks(query, limit=12)
            return {"kind": "packs_found", "hits": hits}

        self._start_task("Пошук збірок", operation)

    def _install_pack(self, hit: dict) -> None:
        name = str(hit.get("title", hit.get("slug", "збірка")))
        if not messagebox.askyesno(
            "Встановити збірку?",
            f"NeoLauncher завантажить і розпакує «{name}» в ізольовану теку. Моди збірки є виконуваним кодом. Встановлювати лише збірки, яким довіряєш.",
            parent=self,
        ):
            return
        project_id = str(hit.get("project_id", ""))
        root = self._game_dir()

        def operation():
            pack = modpack_manager.install_modpack(project_id, root, self._progress_callback)
            return {"kind": "pack_installed", "profile": pack}

        self._start_task(f"Встановлення збірки {name}", operation)

    def _progress_callback(self, status: str, current: int, total: int) -> None:
        self.events.put(("progress", status, current, total))

    def _refresh_profiles(self, preferred_id: str = "") -> None:
        self._refresh_launcher_data()
        if preferred_id:
            self.selected_profile_id = preferred_id

    def _render_profile_list(self) -> None:
        if not hasattr(self, "profile_list"):
            return
        for child in self.profile_list.winfo_children():
            child.destroy()
        if not self.profiles:
            self._empty_state(self.profile_list, "Поки що немає інстансів. Вибери версію вище або встанови збірку Modrinth.")
            return
        for profile in self.profiles:
            self._profile_card(self.profile_list, profile, compact=False)

    def _profile_card(self, parent, profile: dict, compact: bool = False) -> None:
        card = ctk.CTkFrame(parent, corner_radius=15, fg_color=COLORS["surface"])
        card.pack(fill="x", pady=4)
        card.grid_columnconfigure(0, weight=1)
        badge = "ЗБІРКА" if profile["kind"] == "modpack" else "ВЕРСІЯ"
        ctk.CTkLabel(card, text=badge, font=ctk.CTkFont("Segoe UI", 8, "bold"), text_color=COLORS["mint"],
                     fg_color="#17352f", corner_radius=7, padx=8, pady=4).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(card, text=profile["name"], anchor="w", font=ctk.CTkFont("Segoe UI", 13, "bold"), text_color=COLORS["text"]).grid(
            row=1, column=0, sticky="ew", padx=12, pady=(1, 1)
        )
        ctk.CTkLabel(card, text=f"Minecraft {profile['game_version']}   ·   {profile['loader']}   ·   runtime {profile['version']}",
                     anchor="w", font=ctk.CTkFont("Segoe UI", 10), text_color=COLORS["muted"]).grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 9))
        if profile.get("runtime_missing"):
            ctk.CTkLabel(card, text="Не встановлений runtime. Видали інстанс або віднови версію.",
                         anchor="w", font=ctk.CTkFont("Segoe UI", 9), text_color=COLORS["danger"]).grid(
                row=3, column=0, sticky="w", padx=12, pady=(0, 7)
            )
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.grid(row=0, column=1, rowspan=4, sticky="e", padx=9, pady=7)
        ctk.CTkButton(actions, text="Вибрати", width=76, height=29, fg_color=COLORS["surface_raised"],
                      hover_color=COLORS["surface_hover"], command=lambda p=profile: self._choose_profile(p)).pack(side="left", padx=3)
        ctk.CTkButton(actions, text="Очистити", width=76, height=29, fg_color=COLORS["surface_raised"],
                      hover_color=COLORS["surface_hover"], command=lambda p=profile: self._clean_profile(p)).pack(side="left", padx=3)
        ctk.CTkButton(actions, text="Видалити", width=76, height=29, fg_color="#4a222d", hover_color="#71303c",
                      command=lambda p=profile: self._remove_profile(p)).pack(side="left", padx=3)

    def _choose_profile(self, profile: dict) -> None:
        self.selected_profile_id = profile["id"]
        self.config_data["selected_profile"] = profile["id"]
        self._save_config()
        label = next((key for key, item in self.profile_by_label.items() if item["id"] == profile["id"]), None)
        if label:
            self.home_profile_menu.set(label)
        self._update_home_profile()
        self._sync_mod_filters(profile)
        self._refresh_installed_mods()
        self._show_page("home")

    def _clean_profile(self, profile: dict) -> None:
        if not messagebox.askyesno(
            "Очистити тимчасові дані?",
            f"Для «{profile['name']}» буде видалено лише logs, crash-reports і screenshots. Світи й моди залишаться.",
            parent=self,
        ):
            return

        def operation():
            size = instance_manager.clean_instance_data(self._game_dir(), profile)
            return {"kind": "cleaned", "size": size}

        self._start_task("Очищення інстансу", operation)

    def _remove_profile(self, profile: dict) -> None:
        if not messagebox.askyesno(
            "Видалити інстанс?",
            f"Буде видалено інстанс «{profile['name']}», його моди, світи та налаштування. Спільні бібліотеки Minecraft не видаляються.",
            parent=self,
        ):
            return
        root = self._game_dir()

        def operation():
            size = instance_manager.remove_profile(root, profile["id"])
            return {"kind": "profile_removed", "profile_id": profile["id"], "size": size}

        self._start_task("Видалення інстансу", operation)

    def _render_project_cards(self, target, hits: list[dict], kind: str, version: str = "", loader: str = "") -> None:
        for child in target.winfo_children():
            child.destroy()
        self.image_widgets = {key: value for key, value in self.image_widgets.items() if key[0] != kind}
        self.image_refs = {key: value for key, value in self.image_refs.items() if key[0] != kind}
        if not hits:
            self._empty_state(target, "Нічого не знайдено. Спробуй інший запит.")
            return
        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))
            card = ctk.CTkFrame(target, corner_radius=15, fg_color=COLORS["surface"])
            card.pack(fill="x", pady=4)
            card.grid_columnconfigure(1, weight=1)
            initial = str(hit.get("title", "N"))[:1].upper()
            icon = ctk.CTkLabel(card, text=initial, width=62, height=62, corner_radius=14,
                                fg_color=COLORS["surface_raised"], text_color=COLORS["mint"],
                                font=ctk.CTkFont("Segoe UI", 20, "bold"))
            icon.grid(row=0, column=0, rowspan=3, padx=11, pady=10)
            self.image_widgets[(kind, project_id)] = icon
            ctk.CTkLabel(card, text=hit.get("title", hit.get("slug", "Невідомий проєкт")),
                         anchor="w", text_color=COLORS["text"], font=ctk.CTkFont("Segoe UI", 13, "bold")).grid(
                row=0, column=1, sticky="ew", padx=(0, 10), pady=(8, 0)
            )
            description = str(hit.get("description", "")).strip()
            ctk.CTkLabel(card, text=description, anchor="w", justify="left", wraplength=680,
                         text_color=COLORS["muted"], font=ctk.CTkFont("Segoe UI", 10)).grid(
                row=1, column=1, sticky="ew", padx=(0, 10), pady=(2, 2)
            )
            downloads = hit.get("downloads", 0)
            ctk.CTkLabel(card, text=f"↓ {downloads:,} завантажень" if isinstance(downloads, int) else "Modrinth",
                         anchor="w", text_color="#76839b", font=ctk.CTkFont("Segoe UI", 9)).grid(
                row=2, column=1, sticky="w", padx=(0, 10), pady=(0, 9)
            )
            if kind == "mod":
                command = lambda item=hit, ver=version, ld=loader: self._install_mod(item, ver, ld)
                button_text = "Встановити"
            else:
                command = lambda item=hit: self._install_pack(item)
                button_text = "Інсталювати збірку"
            ctk.CTkButton(card, text=button_text, width=132, height=34, corner_radius=10,
                          fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"], command=command).grid(
                row=0, column=2, rowspan=3, padx=12, pady=8
            )
            icon_url = hit.get("icon_url")
            if icon_url:
                self._queue_icon(kind, project_id, icon_url)

    def _queue_icon(self, kind: str, project_id: str, url: str) -> None:
        future = self.image_pool.submit(mod_manager.fetch_project_icon, url)

        def completed(job) -> None:
            try:
                self.events.put(("icon", kind, project_id, job.result()))
            except Exception:
                return

        future.add_done_callback(completed)

    def _apply_icon(self, kind: str, project_id: str, data: bytes) -> None:
        key = (kind, project_id)
        label = self.image_widgets.get(key)
        if not label or not label.winfo_exists():
            return
        try:
            with Image.open(io.BytesIO(data)) as source:
                image = source.convert("RGBA")
            reference = ctk.CTkImage(light_image=image, dark_image=image, size=(62, 62))
            label.configure(image=reference, text="")
            self.image_refs[key] = reference
        except (OSError, ValueError):
            return

    def _render_installed_packs(self) -> None:
        if not hasattr(self, "installed_packs"):
            return
        for child in self.installed_packs.winfo_children():
            child.destroy()
        packs = [profile for profile in self.profiles if profile["kind"] == "modpack"]
        if not packs:
            self._empty_state(self.installed_packs, "Встановлених збірок поки немає.")
            return
        for profile in packs:
            self._profile_card(self.installed_packs, profile)

    def _empty_state(self, parent, text: str) -> None:
        ctk.CTkLabel(parent, text=text, text_color=COLORS["muted"], font=ctk.CTkFont("Segoe UI", 11),
                     anchor="w", justify="left", wraplength=680).pack(fill="x", padx=12, pady=13)

    def open_settings(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.deiconify()
            self.settings_window.focus_force()
            return
        window = ctk.CTkToplevel(self)
        self.settings_window = window
        window.title("Налаштування · NeoLauncher")
        window.geometry("600x680")
        window.minsize(520, 580)
        window.configure(fg_color=COLORS["background"])
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(0, weight=1)
        page = ctk.CTkScrollableFrame(window, fg_color="transparent", corner_radius=0)
        page.grid(row=0, column=0, sticky="nsew", padx=15, pady=12)
        page.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(page, text="Налаштування", font=ctk.CTkFont("Segoe UI", 24, "bold"), text_color=COLORS["text"]).grid(row=0, column=0, sticky="w", pady=(5, 1))
        ctk.CTkLabel(page, text="Профіль, пам’ять і шляхи зберігаються локально.", text_color=COLORS["muted"], font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", pady=(0, 15))

        ctk.CTkLabel(page, text="Нікнейм офлайн-профілю", text_color=COLORS["muted"]).grid(row=2, column=0, sticky="w", pady=(3, 4))
        self.settings_username = ctk.CTkEntry(page, height=38)
        self.settings_username.grid(row=3, column=0, sticky="ew")
        self.settings_username.insert(0, str(self.config_data.get("username", "Player")))
        ctk.CTkLabel(page, text="3–16 символів: латиниця, цифри, нижнє підкреслення.", text_color="#707e98", font=ctk.CTkFont(size=10)).grid(row=4, column=0, sticky="w", pady=(3, 10))

        ram_title = ctk.CTkFrame(page, fg_color="transparent")
        ram_title.grid(row=5, column=0, sticky="ew", pady=(5, 3))
        ram_title.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(ram_title, text="Оперативна пам’ять JVM", text_color=COLORS["muted"]).grid(row=0, column=0, sticky="w")
        self.settings_ram_value = ctk.CTkLabel(ram_title, text=f"{self.config_data['ram_gb']} GB", text_color=COLORS["mint"])
        self.settings_ram_value.grid(row=0, column=1, sticky="e")
        self.settings_ram_slider = ctk.CTkSlider(page, from_=2, to=16, number_of_steps=14, command=self._settings_ram_changed, progress_color=COLORS["accent"])
        self.settings_ram_slider.grid(row=6, column=0, sticky="ew", pady=(3, 10))
        self.settings_ram_slider.set(self.config_data["ram_gb"])

        self.settings_game_dir = self._settings_path_row(page, 7, "Тека гри (спільні assets і versions)", str(self.config_data.get("game_dir", "")), self._browse_settings_game_dir)
        self.settings_java_path = self._settings_path_row(page, 9, "Java executable (порожньо = Java з PATH)", str(self.config_data.get("java_path", "")), self._browse_java)

        storage = ctk.CTkFrame(page, corner_radius=13, fg_color=COLORS["surface"])
        storage.grid(row=11, column=0, sticky="ew", pady=(17, 8))
        storage.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(storage, text="Очищення кешу завантажень", text_color=COLORS["text"], font=ctk.CTkFont("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(storage, text="Видаляє лише кеш NeoLauncher, не assets, моди чи світи.", text_color=COLORS["muted"], font=ctk.CTkFont(size=10)).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 9))
        ctk.CTkButton(storage, text="Очистити кеш", width=118, height=30, fg_color="#4a222d", hover_color="#71303c", command=self._clean_cache).grid(row=0, column=1, rowspan=2, padx=12, pady=8)

        actions = ctk.CTkFrame(window, fg_color=COLORS["surface"], corner_radius=0)
        actions.grid(row=1, column=0, sticky="ew")
        actions.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(actions, text="Скасувати", fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"], command=window.destroy).grid(row=0, column=0, sticky="e", padx=(12, 7), pady=12)
        ctk.CTkButton(actions, text="Зберегти", fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"], command=self._save_settings).grid(row=0, column=1, sticky="e", padx=(0, 14), pady=12)
        window.protocol("WM_DELETE_WINDOW", window.destroy)

    def _settings_path_row(self, parent, row: int, title: str, initial: str, browse_command):
        ctk.CTkLabel(parent, text=title, text_color=COLORS["muted"]).grid(row=row, column=0, sticky="w", pady=(8, 4))
        holder = ctk.CTkFrame(parent, fg_color="transparent")
        holder.grid(row=row + 1, column=0, sticky="ew")
        holder.grid_columnconfigure(0, weight=1)
        entry = ctk.CTkEntry(holder, height=36)
        entry.grid(row=0, column=0, sticky="ew")
        if initial:
            entry.insert(0, initial)
        ctk.CTkButton(holder, text="Огляд", width=74, height=36, fg_color=COLORS["surface_raised"], hover_color=COLORS["surface_hover"], command=browse_command).grid(row=0, column=1, padx=(7, 0))
        return entry

    def _settings_ram_changed(self, value: float) -> None:
        if hasattr(self, "settings_ram_value"):
            self.settings_ram_value.configure(text=f"{round(value)} GB")

    def _browse_settings_game_dir(self) -> None:
        current = self.settings_game_dir.get() or str(launcher_core.default_game_directory())
        path = filedialog.askdirectory(parent=self.settings_window, initialdir=current)
        if path:
            self.settings_game_dir.delete(0, "end")
            self.settings_game_dir.insert(0, path)

    def _browse_java(self) -> None:
        path = filedialog.askopenfilename(parent=self.settings_window, title="Вибери javaw.exe або java.exe", filetypes=[("Java executable", "*.exe"), ("All files", "*.*")])
        if path:
            self.settings_java_path.delete(0, "end")
            self.settings_java_path.insert(0, path)

    def _import_local_pack(self) -> None:
        archive = filedialog.askopenfilename(
            parent=self,
            title="Імпорт Modrinth збірки",
            filetypes=[("Modrinth pack", "*.mrpack")],
        )
        if not archive:
            return
        if not messagebox.askyesno(
            "Імпортувати збірку?",
            "NeoLauncher перевірить .mrpack, завантажить необхідні файли та створить ізольований інстанс. Моди є виконуваним кодом.",
            parent=self,
        ):
            return
        root = self._game_dir()

        def operation():
            profile = modpack_manager.install_local_modpack(archive, root, self._progress_callback)
            return {"kind": "pack_installed", "profile": profile}

        self._start_task("Імпорт Modrinth збірки", operation)

    def _save_settings(self) -> None:
        username = self.settings_username.get().strip()
        if not USERNAME_PATTERN.fullmatch(username):
            messagebox.showerror("Невірний нікнейм", "Використай 3–16 символів: латиницю, цифри або _.", parent=self.settings_window)
            return
        game_dir_value = self.settings_game_dir.get().strip()
        if not game_dir_value:
            messagebox.showerror("Тека гри", "Вкажи теку гри.", parent=self.settings_window)
            return
        game_dir = Path(game_dir_value).expanduser()
        java_path = self.settings_java_path.get().strip()
        if java_path and not Path(java_path).expanduser().is_file():
            messagebox.showerror("Java", "Вибраний файл Java не існує.", parent=self.settings_window)
            return
        self.config_data.update({
            "username": username,
            "ram_gb": round(self.settings_ram_slider.get()),
            "game_dir": str(game_dir),
            "java_path": str(Path(java_path).expanduser()) if java_path else "",
        })
        self._save_config()
        self.sidebar_user.configure(text=username)
        self.sidebar_ram.configure(text=f"{self.config_data['ram_gb']} GB RAM")
        self._status("Налаштування збережено")
        window = self.settings_window
        self.settings_window = None
        window.destroy()
        self._refresh_launcher_data()

    def _clean_cache(self) -> None:
        if not messagebox.askyesno("Очистити кеш?", "Буде видалено лише тимчасові завантаження NeoLauncher.", parent=self.settings_window):
            return

        def operation():
            size = instance_manager.clean_download_cache(self._game_dir())
            return {"kind": "cache_cleaned", "size": size}

        self._start_task("Очищення кешу", operation)

    def _process_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "log":
                    self._log(event[1])
                elif kind == "progress":
                    _, label, current, total = event
                    self._status(label)
                    if total > 0:
                        self.install_progress.set(min(1.0, max(0.0, current / total)))
                        self.global_progress.set(min(1.0, max(0.0, current / total)))
                    else:
                        self.global_progress.set(max(0.03, self.global_progress.get()))
                elif kind == "busy":
                    self.busy = event[1]
                    state = "disabled" if self.busy else "normal"
                    for button_name in ("play_button", "install_profile_button", "search_mod_button", "search_pack_button"):
                        button = getattr(self, button_name, None)
                        if button:
                            button.configure(state=state)
                    if not self.busy:
                        self.install_progress.set(0)
                        self.global_progress.set(0)
                        self._status("Готово")
                elif kind == "task_error":
                    self._status("Помилка", good=False)
                    self._log(f"ПОМИЛКА: {event[1]}")
                    messagebox.showerror("NeoLauncher", event[1], parent=self)
                elif kind == "task_result":
                    self._handle_result(event[1])
                elif kind == "icon":
                    self._apply_icon(event[1], event[2], event[3])
        except queue.Empty:
            pass
        self.after(100, self._process_events)

    def _handle_result(self, result: dict) -> None:
        kind = result.get("kind")
        if kind == "launcher_data":
            self.profiles = result["profiles"]
            self.remote_versions = result["versions"]
            self._set_profiles(self.profiles)
            self.remote_version_menu.configure(values=self.remote_versions or ["Версії недоступні"])
            if self.remote_versions:
                self.remote_version_menu.set(self.remote_versions[0])
            self.mod_version_menu.configure(values=self.remote_versions or ["1.21.1"])
            if result.get("warning"):
                self._log(result["warning"])
            else:
                self._log(f"Оновлено: {len(self.profiles)} інстансів, {len(self.remote_versions)} доступних релізів.")
        elif kind == "version_installed":
            self.selected_profile_id = result["profile_id"]
            self.config_data["selected_profile"] = result["profile_id"]
            self._refresh_launcher_data()
            self._log(f"Профіль {result['profile_id']} встановлено.")
        elif kind == "mods_found":
            self._render_project_cards(self.mod_results, result["hits"], "mod", result["version"], result["loader"])
            self._log(f"Modrinth: знайдено {len(result['hits'])} модів.")
        elif kind == "packs_found":
            self._render_project_cards(self.pack_results, result["hits"], "pack")
            self._log(f"Modrinth: знайдено {len(result['hits'])} збірок.")
        elif kind == "pack_installed":
            profile = result["profile"]
            self.selected_profile_id = profile["id"]
            self.config_data["selected_profile"] = profile["id"]
            self._save_config()
            self._refresh_launcher_data()
            self._show_page("home")
            self._log(f"Збірку «{profile['name']}» встановлено окремим інстансом.")
        elif kind == "mod_installed":
            self._log(f"Мод {result['title']} встановлено в активний інстанс.")
            self._refresh_installed_mods()
        elif kind == "mod_changed":
            self._log(result["message"])
            self._refresh_installed_mods()
        elif kind == "skin_configured":
            self._log(f"Локальний скін налаштовано: {result['path']}")
            self._refresh_installed_mods()
        elif kind == "game_exit":
            self._log(f"Minecraft завершив роботу (код {result['return_code']}).")
        elif kind in {"cleaned", "cache_cleaned"}:
            self._log(f"Очищення завершено. Звільнено {result['size'] / (1024 * 1024):.1f} MB.")
            if kind == "cleaned":
                self._refresh_launcher_data()
        elif kind == "profile_removed":
            self._log(f"Інстанс видалено. Звільнено {result['size'] / (1024 * 1024):.1f} MB.")
            if result["profile_id"] == self.selected_profile_id:
                self.selected_profile_id = ""
                self.config_data["selected_profile"] = ""
            self._refresh_launcher_data()

    def _close(self) -> None:
        self.image_pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()


NeoLauncherApp = MinecraftLauncherApp


if __name__ == "__main__":
    NeoLauncherApp().mainloop()
