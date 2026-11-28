import configparser
import ctypes
import ctypes.wintypes
import io
import os
import platform
import re
import shutil
import sys
import tempfile
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

try:
    import pyodbc
except ImportError:
    pyodbc = None

try:
    from version import __version__ as APP_VERSION
except ImportError:
    APP_VERSION = "1.000001"


# ---------------------------------------------------------------------------
# Kodierungs-, Pfad- und sichere Datei-Helfer (aus sokoiur_zentrale.py)
# ---------------------------------------------------------------------------

def get_special_folder_26() -> Path:
    """
    Entspricht [cX.SpezialVerzeichnis 26] unter Windows (CSIDL_APPDATA = 26 -> %APPDATA%).
    """
    if platform.system() != "Windows":
        return Path.home() / ".config"
    buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
    res = ctypes.windll.shell32.SHGetFolderPathW(None, 26, None, 0, buf)
    if res == 0 and buf.value:
        return Path(buf.value)
    return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))


def get_bundled_resource(relative_path: str) -> Path | None:
    """
    Sucht eine eingebettete oder im Programmverzeichnis liegende Ressource
    (z. B. 'html/SokoIur_Adresse_Hilfe.html', 'changelog.html' oder 'SokoIur.ico').
    """
    rel = Path(relative_path)
    candidates: list[Path] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / rel)
        candidates.append(Path(meipass) / rel.name)

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / rel)
        candidates.append(exe_dir / "_internal" / rel)
        candidates.append(exe_dir / rel.name)
        candidates.append(exe_dir / "_internal" / rel.name)

    script_dir = Path(__file__).resolve().parent
    candidates.append(script_dir / rel)
    candidates.append(script_dir / rel.name)

    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def detect_and_decode(raw_bytes: bytes) -> tuple[str, str]:
    """Erkennt die Zeichenkodierung (bevorzugt cp1252) und dekodiert sicher."""
    for enc in ("cp1252", "utf-8-sig", "latin-1"):
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("cp1252", errors="replace"), "cp1252"


def atomic_write_bytes(target_path: Path, data: bytes) -> None:
    """
    Schreibt Daten atomar über eine temporäre Datei im selben Verzeichnis,
    damit bestehende Dateien bei Fehlern nicht abgeschnitten oder zerstört werden.
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".siu", dir=str(target_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def write_text_cp1252(file_path: Path, text: str) -> None:
    """Schreibt Text atomar und verlustarm im Windows-Zeichensatz cp1252."""
    encoded = text.encode("cp1252", errors="replace")
    atomic_write_bytes(file_path, encoded)


def read_ini_safe(ini_path: Path) -> configparser.ConfigParser:
    """Liest eine INI/*.siu-Datei tolerant und zeichensatzsicher ein."""
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    if not ini_path.exists():
        return cp

    text, _ = detect_and_decode(ini_path.read_bytes())
    try:
        cp.read_string(text, source=str(ini_path))
    except configparser.ParsingError:
        clean_lines = []
        has_section = False
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#")):
                clean_lines.append(line)
            elif stripped.startswith("[") and stripped.endswith("]"):
                has_section = True
                clean_lines.append(line)
            elif "=" in line and has_section:
                clean_lines.append(line)
        cp.read_string("\n".join(clean_lines), source=str(ini_path))
    return cp


def write_ini_cp1252(ini_path: Path, cp: configparser.ConfigParser) -> None:
    """Schreibt ein ConfigParser-Objekt atomar in cp1252."""
    buf = io.StringIO()
    cp.write(buf)
    write_text_cp1252(ini_path, buf.getvalue())


def get_ini_ci(cp: configparser.ConfigParser, section: str, option: str, fallback: str = "") -> str:
    """Liest einen INI-Wert case-insensitiv bei Sektion und Schlüssel."""
    for sec in cp.sections():
        if sec.lower() == section.lower():
            for k, v in cp.items(sec):
                if k.lower() == option.lower():
                    return str(v).strip()
    return fallback


def get_int_flexible(cp: configparser.ConfigParser, section: str, option: str, fallback: int) -> int:
    raw = get_ini_ci(cp, section, option, "")
    if not raw:
        return fallback
    cleaned = raw.replace(",", ".").strip()
    try:
        return int(round(float(cleaned)))
    except ValueError:
        return fallback


def cx_jetzt_timestamp() -> str:
    """Erzeugt einen Zeitstempel analog zu [cX.Jetzt]."""
    now = datetime.now()
    ticks = now.microsecond * 10
    return f"{now.strftime('%d.%m.%Y %H:%M:%S')}.{ticks:07d}"


def cx_datum_zeit() -> str:
    """Erzeugt [cX.Datum];[cX.Zeit] für das Feld 'Stand'."""
    now = datetime.now()
    return f"{now.strftime('%d.%m.%Y')};{now.strftime('%H:%M:%S')}"


# ---------------------------------------------------------------------------
# Hauptanwendung: SokoIur Adressauswahl
# ---------------------------------------------------------------------------

class SokoIurAdressApp:
    ZEILEN_DEFINITION: list[list[tuple[str, list[str]]]] = [
        [("ID", ["ID"]), ("Stand", ["Stand"])],
        [("Anrede", ["Anrede"]), ("Titel", ["Titel"]), ("Briefanrede", ["Briefanrede"])],
        [("Name", ["Name"])],
        [("Vorname", ["Vorname"])],
        [("Strasse", ["Strasse", "Straße"])],
        [("PLZ", ["PLZ"]), ("Ort", ["Ort"])],
        [
            ("Tel.gesch.", ["TelGeschäftl", "Telgeschäftl"]),
            ("Handy gesch.", ["HandyGeschäftl", "Handygeschäftl"]),
            ("Fax gesch.", ["FaxGeschäftl", "Faxgeschäftl"]),
            ("E-Mail gesch.", ["EMailGeschäftl", "Emailgeschäftl"]),
            ("WWW", ["Homepage"]),
        ],
        [
            ("Tel.priv.", ["TelPrivat"]),
            ("Handy priv.", ["HandyPrivat"]),
            ("Fax priv.", ["FaxPrivat"]),
            ("E-Mail priv.", ["EMailPrivat", "Emailprivat"]),
            ("WWW priv.", ["HomepagePrivat"]),
        ],
        [("Kto", ["Kto"]), ("BLZ", ["BLZ"]), ("Bank", ["Bank"])],
        [
            ("Nat.", ["Nationalität"]),
            ("Fam.stand", ["Familienstand"]),
            ("Beruf", ["Beruf"]),
            ("Funktion", ["Funktion"]),
        ],
        [
            ("Geb.datum", ["Geburtsdatum"]),
            ("Geb.name", ["Geburtsname"]),
            ("Geb.ort", ["Geburtsort"]),
        ],
        [("Bemerkung 1", ["Bemerkung1", "Bemerkungen1"])],
        [("Bemerkung 2", ["Bemerkung2", "Bemerkungen2"])],
        [
            ("Cloudlink", ["Cloudlink", "Cloudling"]),
            ("Cloud-PW", ["Cloudpw", "Cloudpasswort"]),
        ],
    ]

    NUMERIC_FIELDS = {"Honorar", "Fremdgeld", "Auslagen", "AuslagenB"}
    READONLY_FIELDS = {"ID", "Stand"}
    HELP_REL_PATH = "html/SokoIur_Adresse_Hilfe.html"
    HELP_FILENAME = "SokoIur_Adresse_Hilfe.html"
    CHANGELOG_REL_PATH = "html/changelog.html"
    CHANGELOG_FILENAME = "changelog.html"

    def __init__(self, root: tk.Tk, cmd_param_1: str = "", version: str = APP_VERSION):
        self.root = root
        self.cmd_param_1 = cmd_param_1.strip()
        self.version = version.lstrip("Vv")

        # %APPDATA%\SokoIur für .siu-Übergabe & Konfiguration
        # %APPDATA%\si_adresse für Programmressourcen (Hilfe, Changelog, Icon)
        appdata_root = get_special_folder_26()
        self.pfad_lokal: Path = appdata_root / "SokoIur"
        self.pfad_ressourcen: Path = appdata_root / "si_adresse"
        self.lokal_siu_path: Path = self.pfad_lokal / "lokal.siu"

        self.pfad_netz: Path = Path(".")
        self.pfad_prog: Path = Path(".")
        self.pfad_offline: Path = Path(".")
        self.offline_aktiv: bool = False

        self.akte_fenster_x: int = 10
        self.akte_fenster_y: int = 10
        self.adr_fenster_x: int | None = None
        self.adr_fenster_y: int | None = None
        self.adr_fenster_b: int = 920
        self.adr_fenster_h: int = 620

        self.adresse_aktiv: str = ""
        self.suchverknuepfung: str = "AND"
        self.suche_where: str = ""

        # Datensätze im Speicher
        self.records: list[dict[str, object]] = []
        self.current_idx: int = -1
        self.field_vars: dict[str, tk.StringVar] = {}
        self.field_widgets: dict[str, tk.Entry] = {}
        self.field_to_canonical: dict[str, str] = {}
        self.canonical_aliases: dict[str, list[str]] = {}

        # Ablauf wie im cX.exe-Skript
        self.lokal_siu_einlesen()
        self.ressourcen_bereitstellen()
        self.felder_konfiguration_laden()
        self.adressen_laden(order_by="Name", where_sql="", params=())

        if self.cmd_param_1.lower() == "suche":
            self.fenster_aufbauen()
            self.adresse_anzeigen(0 if self.records else -1)
            self.root.after(50, self.suche_dialog_oeffnen)
        else:
            self.adresse_aktiv = self.cmd_param_1
            self.fenster_aufbauen()
            start_idx = self._finde_index_fuer_id(self.adresse_aktiv)
            self.adresse_anzeigen(start_idx)

    # -----------------------------------------------------------------------
    # Programmressourcen (%APPDATA%\si_adresse), Hilfe & Changelog
    # -----------------------------------------------------------------------

    def ressourcen_bereitstellen(self) -> None:
        """
        Stellt sicher, dass Hilfedatei, Changelog und Icon im Benutzerprofil unter
        %APPDATA%\\si_adresse bereitliegen (aus Programmordner/_internal kopiert).
        """
        try:
            self.pfad_ressourcen.mkdir(parents=True, exist_ok=True)
            html_dir = self.pfad_ressourcen / "html"
            html_dir.mkdir(parents=True, exist_ok=True)

            bundled_help = get_bundled_resource(self.HELP_REL_PATH)
            if bundled_help is not None:
                ziel_help = html_dir / self.HELP_FILENAME
                if not ziel_help.exists() or bundled_help.stat().st_size != ziel_help.stat().st_size:
                    shutil.copy2(bundled_help, ziel_help)

            bundled_changelog = get_bundled_resource(self.CHANGELOG_REL_PATH)
            if bundled_changelog is not None:
                ziel_changelog = html_dir / self.CHANGELOG_FILENAME
                if not ziel_changelog.exists() or bundled_changelog.stat().st_size != ziel_changelog.stat().st_size:
                    shutil.copy2(bundled_changelog, ziel_changelog)

            bundled_ico = get_bundled_resource("SokoIur.ico")
            if bundled_ico is not None:
                ziel_ico = self.pfad_ressourcen / "SokoIur.ico"
                if not ziel_ico.exists():
                    shutil.copy2(bundled_ico, ziel_ico)
        except OSError:
            pass
    def hilfe_oeffnen(self, _event=None) -> None:
        """
        Öffnet SokoIur_Adresse_Hilfe.html bevorzugt aus %APPDATA%\\si_adresse\\html\\
        (alternativ aus dem Programmordner) im Standardbrowser.
        """
        kandidaten = [
            self.pfad_ressourcen / "html" / self.HELP_FILENAME,
            get_bundled_resource(self.HELP_REL_PATH),
            self.pfad_prog / "html" / self.HELP_FILENAME,
            self.pfad_netz / "html" / self.HELP_FILENAME,
            self.pfad_lokal / "html" / self.HELP_FILENAME,
        ]
        quelle: Path | None = None
        for kand in kandidaten:
            if kand is not None and kand.exists() and kand.is_file():
                quelle = kand
                break

        if quelle is None:
            messagebox.showwarning(
                "Hilfe nicht gefunden",
                f"Die Hilfedatei '{self.HELP_REL_PATH}' wurde weder unter "
                f"'{self.pfad_ressourcen}' noch im Programmverzeichnis gefunden.",
            )
            return

        try:
            webbrowser.open(quelle.resolve().as_uri())
        except Exception as exc:
            messagebox.showerror("Fehler", f"Die Hilfedatei konnte nicht geöffnet werden:\n{exc}")

    def changelog_oeffnen(self, _event=None) -> None:
        """
        Öffnet changelog.html bevorzugt aus %APPDATA%\\si_adresse\\
        (alternativ aus Programm-/Netz-/Lokalordner) im Standardbrowser.
        """
        kandidaten = [
            self.pfad_ressourcen / self.CHANGELOG_FILENAME,
            get_bundled_resource(self.CHANGELOG_REL_PATH),
            self.pfad_prog / self.CHANGELOG_FILENAME,
            self.pfad_netz / self.CHANGELOG_FILENAME,
            self.pfad_lokal / self.CHANGELOG_FILENAME,
        ]
        quelle: Path | None = None
        for kand in kandidaten:
            if kand is not None and kand.exists() and kand.is_file():
                quelle = kand
                break

        if quelle is None:
            messagebox.showwarning(
                "Changelog nicht gefunden",
                f"Die Datei '{self.CHANGELOG_FILENAME}' wurde weder unter "
                f"'{self.pfad_ressourcen}' noch im Programmverzeichnis gefunden.",
            )
            return

        try:
            webbrowser.open(quelle.resolve().as_uri())
        except Exception as exc:
            messagebox.showerror("Fehler", f"Das Changelog konnte nicht geöffnet werden:\n{exc}")

    # -----------------------------------------------------------------------
    # Konfiguration & .siu-Dateien (%APPDATA%\SokoIur)
    # -----------------------------------------------------------------------

    def _find_lokal_siu(self) -> Path | None:
        for name in ("lokal.siu", "Lokal.siu"):
            p = self.pfad_lokal / name
            if p.exists():
                return p
        return None

    def lokal_siu_einlesen(self) -> None:
        base_dir = get_special_folder_26() / "SokoIur"
        self.pfad_lokal = base_dir

        siu_path = self._find_lokal_siu()
        if siu_path is None:
            missing_path = base_dir / "lokal.siu"
            messagebox.showerror(
                "Achtung!",
                f"Die Konfigurationsdatei {missing_path} fehlt!\nDas Programm wird nun abgebrochen!",
            )
            self.root.destroy()
            sys.exit(1)

        cp = read_ini_safe(siu_path)
        lokal_override = get_ini_ci(cp, "Pfade", "lokal", "")
        if lokal_override:
            override_path = Path(lokal_override)
            # Falls 'lokal' auf ein Verzeichnis zeigt, dieses verwenden
            if override_path.suffix.lower() != ".siu":
                self.pfad_lokal = override_path
                actual_siu = self._find_lokal_siu()
                if actual_siu is not None:
                    siu_path = actual_siu
                    cp = read_ini_safe(siu_path)

        self.lokal_siu_path = siu_path

        self.akte_fenster_x = get_int_flexible(cp, "AkteFenster", "X", 10)
        self.akte_fenster_y = get_int_flexible(cp, "AkteFenster", "Y", 10)

        fallback_h = get_int_flexible(cp, "Fenster", "Höhe", 620)
        if fallback_h < 200:
            fallback_h = 620

        x_raw = get_ini_ci(cp, "AdressFenster", "X", "")
        y_raw = get_ini_ci(cp, "AdressFenster", "Y", "")
        b_raw = get_ini_ci(cp, "AdressFenster", "Breite", "")
        h_raw = get_ini_ci(cp, "AdressFenster", "Höhe", "")

        if x_raw:
            self.adr_fenster_x = get_int_flexible(cp, "AdressFenster", "X", self.akte_fenster_x)
        if y_raw:
            self.adr_fenster_y = get_int_flexible(cp, "AdressFenster", "Y", self.akte_fenster_y)
        if b_raw:
            b_val = get_int_flexible(cp, "AdressFenster", "Breite", 920)
            if b_val >= 360:
                self.adr_fenster_b = b_val
        if h_raw:
            h_val = get_int_flexible(cp, "AdressFenster", "Höhe", fallback_h)
            if h_val >= 240:
                self.adr_fenster_h = h_val
        else:
            self.adr_fenster_h = fallback_h

        netz_raw = get_ini_ci(cp, "Pfade", "Netz", "")
        prog_raw = get_ini_ci(cp, "Pfade", "Prog", "")
        offline_pfad_raw = get_ini_ci(cp, "Pfade", "Offline", "")
        offline_flag_raw = get_ini_ci(cp, "Offline", "Offline", "0")

        self.pfad_netz = Path(netz_raw) if netz_raw else Path(".")
        self.pfad_prog = Path(prog_raw) if prog_raw else Path(".")
        self.pfad_offline = Path(offline_pfad_raw) if offline_pfad_raw else self.pfad_netz
        self.offline_aktiv = offline_flag_raw.strip() == "1"

        if self.offline_aktiv and offline_pfad_raw:
            self.pfad_netz = Path(offline_pfad_raw)

    def speichere_fenster_geometrie(self) -> None:
        """Speichert Position und Größe des Fensters sicher in %APPDATA%\\SokoIur\\lokal.siu."""
        try:
            if not self.root.winfo_exists():
                return
            if self.root.state() == "iconic":
                return

            self.root.update_idletasks()
            x = int(self.root.winfo_x())
            y = int(self.root.winfo_y())
            w = int(self.root.winfo_width())
            h = int(self.root.winfo_height())

            if w < 300 or h < 200 or x < -3000 or y < -3000:
                return

            target_ini = self._find_lokal_siu() or self.lokal_siu_path
            cp = read_ini_safe(target_ini)
            if not cp.has_section("AdressFenster"):
                cp.add_section("AdressFenster")
            cp.set("AdressFenster", "X", str(x))
            cp.set("AdressFenster", "Y", str(y))
            cp.set("AdressFenster", "Breite", str(w))
            cp.set("AdressFenster", "Höhe", str(h))
            write_ini_cp1252(target_ini, cp)
        except Exception:
            pass

    def _netz_file(self, filename: str) -> Path:
        return self.pfad_netz / filename

    def _lokal_file(self, filename: str) -> Path:
        return self.pfad_lokal / filename

    def aktualisiere_datenstand(self, mit_ticks: bool = False) -> None:
        """Schreibt [Pfad_Netz]datenstand.siu -> [geschrieben] adressen.mdb."""
        stand_file = self._netz_file("datenstand.siu")
        cp = read_ini_safe(stand_file)
        if not cp.has_section("geschrieben"):
            cp.add_section("geschrieben")
        wert = cx_jetzt_timestamp()
        if mit_ticks:
            wert = f"{wert}{datetime.now().microsecond * 10}"
        cp.set("geschrieben", "adressen.mdb", wert)
        try:
            write_ini_cp1252(stand_file, cp)
        except OSError as exc:
            messagebox.showwarning("Hinweis", f"datenstand.siu konnte nicht geschrieben werden:\n{exc}")

    def schreibe_adresswahl_siu(self, wert: str) -> None:
        """Schreibt [Pfad_lokal]Adresswahl.siu (%APPDATA%\\SokoIur\\Adresswahl.siu)."""
        wahl_file = self._lokal_file("Adresswahl.siu")
        try:
            write_text_cp1252(wahl_file, str(wert))
        except OSError as exc:
            messagebox.showerror("Fehler", f"Adresswahl.siu konnte nicht geschrieben werden:\n{exc}")

    def felder_konfiguration_laden(self) -> None:
        """
        Liest [Pfad_Netz]AdressenFelder.siu (falls vorhanden) und baut die Zuordnung
        zwischen UI-Feldnamen und möglichen DB-Spaltennamen auf.
        """
        self.field_to_canonical.clear()
        self.canonical_aliases.clear()

        for row in self.ZEILEN_DEFINITION:
            for label, aliases in row:
                canon = aliases[0]
                self.canonical_aliases[canon] = list(aliases)
                for al in aliases:
                    self.field_to_canonical[al.lower()] = canon
                self.field_to_canonical[label.lower()] = canon

        felder_file = self._netz_file("AdressenFelder.siu")
        if felder_file.exists():
            text, _ = detect_and_decode(felder_file.read_bytes())
            lines = [ln.rstrip("\r") for ln in text.splitlines()]
            if len(lines) >= 2:
                try:
                    anzahl = int(lines[1].strip())
                except ValueError:
                    anzahl = max(0, len(lines) - 2)
                ende = min(len(lines), 2 + anzahl)
                for idx in range(2, ende):
                    raw = lines[idx].strip()
                    if not raw:
                        continue
                    clean = raw[1:].strip() if raw[0] in ("#", "!") else raw
                    canon = self.field_to_canonical.get(clean.lower())
                    if canon and clean not in self.canonical_aliases[canon]:
                        self.canonical_aliases[canon].append(clean)
                        self.field_to_canonical[clean.lower()] = canon

    def _get_record_value(self, rec: dict[str, object], canon_name: str) -> object:
        aliases = self.canonical_aliases.get(canon_name, [canon_name])
        lower_map = {k.lower(): v for k, v in rec.items()}
        for al in aliases:
            if al.lower() in lower_map:
                return lower_map[al.lower()]
        return ""

    def _find_db_column(self, available_cols: list[str], canon_name: str) -> str | None:
        aliases = self.canonical_aliases.get(canon_name, [canon_name])
        lower_to_actual = {c.lower(): c for c in available_cols}
        for al in aliases:
            if al.lower() in lower_to_actual:
                return lower_to_actual[al.lower()]
        return None

    # -----------------------------------------------------------------------
    # Datenbankzugriffe (.mdb) mit Transaktionssicherheit
    # -----------------------------------------------------------------------

    def _connect_mdb(self, mdb_path: Path, autocommit: bool = False):
        if pyodbc is None:
            raise RuntimeError("Das Paket 'pyodbc' ist nicht installiert.")
        if not mdb_path.exists():
            raise FileNotFoundError(f"Datenbank nicht gefunden: {mdb_path}")
        conn_str = (
            r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
            f"DBQ={mdb_path};"
        )
        return pyodbc.connect(conn_str, autocommit=autocommit)

    def _row_to_dict(self, cursor, row) -> dict[str, object]:
        cols = [col[0] for col in cursor.description]
        data: dict[str, object] = {}
        for idx, col_name in enumerate(cols):
            val = row[idx]
            data[col_name] = "" if val is None else val
        return data

    def adressen_laden(self, order_by: str = "Name", where_sql: str = "", params: tuple = ()) -> None:
        mdb_path = self._netz_file("adressen.mdb")
        safe_order = "Name" if order_by not in ("Name", "ID") else order_by
        sql = f"SELECT * FROM Adressen ORDER BY {safe_order}"
        if where_sql.strip():
            sql = f"SELECT * FROM Adressen WHERE {where_sql} ORDER BY {safe_order}"

        if pyodbc is None or not mdb_path.exists():
            self.records = []
            self.current_idx = -1
            return

        conn = None
        try:
            conn = self._connect_mdb(mdb_path, autocommit=False)
            cur = conn.cursor()
            cur.execute(sql, params)
            rows = cur.fetchall()
            self.records = [self._row_to_dict(cur, r) for r in rows]
            self.current_idx = 0 if self.records else -1
        except Exception as exc:
            messagebox.showerror("Datenbankfehler", f"Fehler beim Lesen von adressen.mdb:\n{exc}")
            self.records = []
            self.current_idx = -1
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _finde_index_fuer_id(self, target_id: str) -> int:
        if not self.records or not target_id:
            return 0 if self.records else -1
        target_clean = target_id.strip()
        for idx, rec in enumerate(self.records):
            if str(rec.get("ID", "")).strip() == target_clean:
                return idx
        return 0

    def speichern_klick(self, silent: bool = False) -> bool:
        if not self.records or self.current_idx < 0 or self.current_idx >= len(self.records):
            return False

        mdb_path = self._netz_file("adressen.mdb")
        if pyodbc is None or not mdb_path.exists():
            if not silent:
                messagebox.showwarning("Hinweis", "adressen.mdb steht nicht zur Verfügung.")
            return False

        rec = self.records[self.current_idx]
        rec_id = rec.get("ID")
        if rec_id is None or str(rec_id).strip() == "":
            if not silent:
                messagebox.showwarning("Hinweis", "Datensatz hat keine gültige ID.")
            return False

        stand_wert = cx_datum_zeit()
        if "Stand" in self.field_vars:
            self.field_vars["Stand"].set(stand_wert)

        conn = None
        try:
            conn = self._connect_mdb(mdb_path, autocommit=False)
            cur = conn.cursor()
            cur.execute("SELECT TOP 1 * FROM Adressen")
            db_cols = [c[0] for c in cur.description]

            updates: dict[str, object] = {}
            for canon_name, var in self.field_vars.items():
                if canon_name.upper() == "ID":
                    continue
                actual_col = self._find_db_column(db_cols, canon_name)
                if not actual_col:
                    continue
                raw_val = stand_wert if canon_name == "Stand" else var.get()
                if canon_name in self.NUMERIC_FIELDS:
                    cleaned = raw_val.strip().replace(",", ".")
                    if cleaned == "":
                        updates[actual_col] = None
                    else:
                        try:
                            updates[actual_col] = float(cleaned) if "." in cleaned else int(cleaned)
                        except ValueError:
                            updates[actual_col] = raw_val
                else:
                    updates[actual_col] = raw_val

            stand_col = self._find_db_column(db_cols, "Stand")
            if stand_col and stand_col not in updates:
                updates[stand_col] = stand_wert

            if updates:
                set_clause = ", ".join(f"[{col}] = ?" for col in updates.keys())
                sql = f"UPDATE Adressen SET {set_clause} WHERE [ID] = ?"
                params = list(updates.values()) + [rec_id]
                cur.execute(sql, params)
                conn.commit()

                for col, val in updates.items():
                    rec[col] = "" if val is None else val

            self.aktualisiere_datenstand(mit_ticks=False)
            self._aktualisiere_ds_nummer()
            return True
        except Exception as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            if not silent:
                messagebox.showerror("Speicherfehler", f"Datensatz konnte nicht gespeichert werden:\n{exc}")
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def neu_klick(self) -> None:
        mdb_path = self._netz_file("adressen.mdb")
        if pyodbc is None or not mdb_path.exists():
            messagebox.showwarning("Hinweis", "adressen.mdb steht nicht zur Verfügung.")
            return

        adr_ini = self._netz_file("Adressen.siu")
        cp_ini = read_ini_safe(adr_ini)
        naechste_id = get_int_flexible(cp_ini, "ID", "nächste", 5)
        stand_wert = cx_datum_zeit()

        conn = None
        try:
            conn = self._connect_mdb(mdb_path, autocommit=False)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO Adressen ([ID], [Stand]) VALUES (?, ?)",
                (naechste_id, stand_wert),
            )
            conn.commit()

            if not cp_ini.has_section("ID"):
                cp_ini.add_section("ID")
            cp_ini.set("ID", "nächste", str(naechste_id + 1))
            write_ini_cp1252(adr_ini, cp_ini)

            self.aktualisiere_datenstand(mit_ticks=False)
            self.adressen_laden(order_by="Name", where_sql="", params=())
            neu_idx = self._finde_index_fuer_id(str(naechste_id))
            self.adresse_anzeigen(neu_idx)
        except Exception as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            messagebox.showerror("Fehler", f"Neuer Datensatz konnte nicht angelegt werden:\n{exc}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def loeschen_klick(self) -> None:
        if not self.records or self.current_idx < 0 or self.current_idx >= len(self.records):
            return

        frage = "Möchten Sie den aktuellen Datensatz wirklich löschen? Dies kann nicht rückgängig gemacht werden!"
        if not messagebox.askyesno("Löschen bestätigen", frage):
            return

        mdb_path = self._netz_file("adressen.mdb")
        if pyodbc is None or not mdb_path.exists():
            return

        rec = self.records[self.current_idx]
        rec_id = rec.get("ID")
        conn = None
        try:
            conn = self._connect_mdb(mdb_path, autocommit=False)
            cur = conn.cursor()
            cur.execute("DELETE FROM Adressen WHERE [ID] = ?", (rec_id,))
            conn.commit()

            self.aktualisiere_datenstand(mit_ticks=True)
            del self.records[self.current_idx]
            if not self.records:
                self.current_idx = -1
            else:
                self.current_idx = max(0, min(self.current_idx - 1, len(self.records) - 1))
            self.adresse_anzeigen(self.current_idx)
        except Exception as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            messagebox.showerror("Fehler", f"Datensatz konnte nicht gelöscht werden:\n{exc}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # -----------------------------------------------------------------------
    # Navigation, Auswahl, Abbruch & Feld-Logik (IBAN/BIC/PLZ)
    # -----------------------------------------------------------------------

    def zurueck_klick(self) -> None:
        if self.current_idx > 0:
            self.adresse_anzeigen(self.current_idx - 1)
        else:
            self.root.bell()

    def vor_klick(self) -> None:
        if 0 <= self.current_idx < len(self.records) - 1:
            self.adresse_anzeigen(self.current_idx + 1)
        else:
            self.root.bell()

    def _beenden_mit_geometrie(self) -> None:
        self.speichere_fenster_geometrie()
        self.root.destroy()

    def waehlen_klick(self) -> None:
        """Speichert, schreibt ID in Adresswahl.siu, aktualisiert datenstand.siu und beendet."""
        self.speichern_klick(silent=False)
        akt_id = ""
        if "ID" in self.field_vars:
            akt_id = self.field_vars["ID"].get().strip()
        elif self.records and 0 <= self.current_idx < len(self.records):
            akt_id = str(self.records[self.current_idx].get("ID", "")).strip()

        self.adresse_aktiv = akt_id
        self.schreibe_adresswahl_siu(self.adresse_aktiv)
        self.aktualisiere_datenstand(mit_ticks=False)
        self._beenden_mit_geometrie()

    def abbruch_klick(self) -> None:
        """Setzt AdresseAktiv='0', schreibt Adresswahl.siu, aktualisiert datenstand.siu und beendet."""
        self.adresse_aktiv = "0"
        self.schreibe_adresswahl_siu("0")
        self.aktualisiere_datenstand(mit_ticks=False)
        self._beenden_mit_geometrie()

    def _on_kto_blur(self, _event=None) -> None:
        var = self.field_vars.get("Kto")
        if var is None:
            return
        eingabe = var.get().strip()
        if not eingabe:
            return

        code = ord(eingabe[0])
        if code < 65 or code > 122:
            messagebox.showinfo(
                "IBAN",
                "Sie haben offensichtlich keine IBAN, sondern eine Kontonummer eingegeben.\n\n"
                "Bitte beachten Sie, dass ab dem 1. Februar 2014 die Verwendung der alten "
                "Kontonummern nicht mehr möglich ist!",
            )
            return

        links2 = eingabe[:2].upper()
        mitte5_8 = eingabe[4:8] if len(eingabe) >= 8 else ""
        if links2 == "DE" and mitte5_8 == "50652124":
            if "BLZ" in self.field_vars:
                self.field_vars["BLZ"].set("HELADEF1SLS")
            if "Bank" in self.field_vars:
                self.field_vars["Bank"].set("Sparkasse Langen-Seligenstadt")
        elif links2 == "DE" and mitte5_8 == "50592200":
            if "BLZ" in self.field_vars:
                self.field_vars["BLZ"].set("GENODE51DRE")
            if "Bank" in self.field_vars:
                self.field_vars["Bank"].set("Volksbank Dreieich")

    def _on_blz_blur(self, _event=None) -> None:
        var = self.field_vars.get("BLZ")
        if var is None:
            return
        eingabe = var.get().strip()
        if not eingabe:
            return

        code = ord(eingabe[0])
        if code < 65 or code > 122:
            messagebox.showinfo(
                "IBAN",
                "Sie haben offensichtlich keine BIC, sondern eine Bankleitzahl eingegeben.\n\n"
                "Bitte beachten Sie, dass ab dem 1. Februar 2014 die Verwendung der alten "
                "Bankleitzahl nicht mehr möglich ist!",
            )
            return

        links11 = eingabe[:11].upper()
        if links11 == "GENODE51DRE" and "Bank" in self.field_vars:
            self.field_vars["Bank"].set("Volksbank Dreieich")
        elif links11 == "HELADEF1SLS" and "Bank" in self.field_vars:
            self.field_vars["Bank"].set("Sparkasse Langen-Seligenstadt")

    def _on_plz_blur(self, _event=None) -> None:
        var = self.field_vars.get("PLZ")
        if var is None:
            return
        plz_val = var.get().strip()
        if not plz_val:
            return

        plz_mdb = self._netz_file("plz.mdb")
        if pyodbc is None or not plz_mdb.exists():
            return

        conn = None
        try:
            conn = self._connect_mdb(plz_mdb, autocommit=True)
            cur = conn.cursor()
            cur.execute("SELECT Ort FROM PLZ WHERE PLZ = ?", (plz_val,))
            row = cur.fetchone()
            if row and row[0]:
                ort = str(row[0]).strip()
                if ort and "Ort" in self.field_vars:
                    self.field_vars["Ort"].set(ort)
                    self.root.bell()
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # -----------------------------------------------------------------------
    # Suche über Dialog & Ergebnisliste (im Bereich des Hauptfensters)
    # -----------------------------------------------------------------------

    def _positioniere_im_hauptfenster(self, win: tk.Toplevel, width: int, height: int) -> None:
        """Platziert ein Unterfenster zentriert innerhalb des Hauptfensters."""
        self.root.update_idletasks()
        rx = int(self.root.winfo_rootx())
        ry = int(self.root.winfo_rooty())
        rw = int(self.root.winfo_width())
        rh = int(self.root.winfo_height())

        pos_x = rx + max(0, (rw - width) // 2)
        pos_y = ry + max(0, (rh - height) // 2)

        sw = int(self.root.winfo_screenwidth())
        sh = int(self.root.winfo_screenheight())
        if pos_x + width > sw:
            pos_x = max(0, sw - width)
        if pos_y + height > sh:
            pos_y = max(0, sh - height)

        win.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

    def suche_dialog_oeffnen(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Suchebegriffe eingeben")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(True, True)

        dlg_w = min(560, max(420, int(self.root.winfo_width() * 0.65)))
        dlg_h = min(460, max(360, int(self.root.winfo_height() * 0.72)))
        self._positioniere_im_hauptfenster(dlg, dlg_w, dlg_h)

        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(
            frame,
            text="Bitte geben Sie Suchbegriffe ein und wählen Sie,\n"
                 "ob die Suchbegriffe durch UND oder ODER verknüpft sein sollen (* als Platzhalter):",
            justify=tk.CENTER,
        ).grid(row=0, column=0, columnspan=2, pady=(0, 10))

        search_fields = [
            ("Name", "&Name:", "Name"),
            ("Vorname", "&Vorname:", "Vorname"),
            ("Strasse", "&Straße:", "Strasse"),
            ("PLZ", "&Plz:", "PLZ"),
            ("Ort", "&Ort:", "Ort"),
            ("Cloudlink", "&Cloudlink:", "Cloudlink"),
            ("Telefon-Mobil", "Telefon Mobil:", "HandyGeschäftl"),
            ("Bemerkung", "Bemerkung:", "Bemerkungen1"),
        ]

        entries: dict[str, tuple[str, ttk.Entry]] = {}
        for idx, (_label_id, lbl_text, db_col) in enumerate(search_fields, start=1):
            ttk.Label(frame, text=lbl_text.replace("&", "")).grid(
                row=idx, column=0, sticky="e", padx=(0, 8), pady=3
            )
            ent = ttk.Entry(frame, width=32)
            ent.grid(row=idx, column=1, sticky="ew", pady=3)
            entries[_label_id] = (db_col, ent)

        entries["Name"][1].focus_set()

        op_var = tk.StringVar(value="AND")
        op_frame = ttk.Frame(frame)
        op_frame.grid(row=len(search_fields) + 1, column=0, columnspan=2, pady=(8, 8))
        ttk.Radiobutton(op_frame, text="Und", variable=op_var, value="AND").pack(side=tk.LEFT, padx=10)
        ttk.Radiobutton(op_frame, text="Oder", variable=op_var, value="OR").pack(side=tk.LEFT, padx=10)

        def ausfuehren(_event=None):
            clauses: list[str] = []
            params: list[str] = []
            verkn = "OR" if op_var.get() == "OR" else "AND"

            for _lid, (db_col, ent) in entries.items():
                raw_term = ent.get().strip()
                if not raw_term:
                    continue
                like_term = raw_term.replace("*", "%")
                if not like_term.startswith("%"):
                    like_term = f"%{like_term}"
                if not like_term.endswith("%"):
                    like_term = f"{like_term}%"
                like_term = re.sub(r"%+", "%", like_term)
                clauses.append(f"[{db_col}] LIKE ?")
                params.append(like_term)

            dlg.destroy()

            if not clauses:
                self.adressen_laden(order_by="Name", where_sql="", params=())
                self.adresse_anzeigen(0 if self.records else -1)
                return

            where_sql = f" {verkn} ".join(clauses)
            self.suche_where = where_sql
            self._suche_durchfuehren(where_sql, tuple(params))

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=len(search_fields) + 2, column=0, columnspan=2, pady=(4, 0))
        ttk.Button(btn_row, text="Suchen", command=ausfuehren).pack(side=tk.LEFT, padx=6)
        ttk.Button(btn_row, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT, padx=6)
        dlg.bind("<Return>", ausfuehren)
        dlg.bind("<Escape>", lambda _e: dlg.destroy())

    def _suche_durchfuehren(self, where_sql: str, params: tuple) -> None:
        mdb_path = self._netz_file("adressen.mdb")
        if pyodbc is None or not mdb_path.exists():
            return

        conn = None
        treffer: list[tuple[str, int]] = []
        try:
            conn = self._connect_mdb(mdb_path, autocommit=False)
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM Adressen WHERE {where_sql} ORDER BY Name", params)
            rows = cur.fetchall()

            all_cur = conn.cursor()
            all_cur.execute("SELECT * FROM Adressen ORDER BY Name")
            all_rows = all_cur.fetchall()
            self.records = [self._row_to_dict(all_cur, r) for r in all_rows]

            id_to_all_idx = {
                str(rec.get("ID", "")).strip(): idx
                for idx, rec in enumerate(self.records)
            }

            for r in rows:
                d = self._row_to_dict(cur, r)
                rec_id_str = str(d.get("ID", "")).strip()
                target_idx = id_to_all_idx.get(rec_id_str, 0)
                zeile = (
                    f"{d.get('Name', '')}, {d.get('Vorname', '')}, "
                    f"{d.get('Ort', '')}, {d.get('Strasse', '')} :{target_idx}"
                )
                treffer.append((zeile, target_idx))
        except Exception as exc:
            messagebox.showerror("Suchfehler", f"Fehler bei der Suche:\n{exc}")
            return
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        if not treffer:
            messagebox.showinfo(
                "Nichts gefunden",
                f'"{where_sql}" wurde nicht gefunden...\n...bitte versuchen Sie es erneut',
            )
            self.suche_dialog_oeffnen()
            return

        res_win = tk.Toplevel(self.root)
        res_win.title(f"SokoIur Suchergebnis... ({len(treffer)} Treffer)")
        res_win.transient(self.root)
        res_win.grab_set()
        res_win.resizable(True, True)

        res_w = max(460, int(self.root.winfo_width() * 0.85))
        res_h = max(320, int(self.root.winfo_height() * 0.80))
        self._positioniere_im_hauptfenster(res_win, res_w, res_h)

        top_frame = ttk.Frame(res_win, padding=8)
        top_frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            top_frame,
            text='Bitte markieren Sie einen Eintrag und drücken Sie dann "Wählen"',
        ).pack(anchor="w", pady=(0, 6))

        listbox = tk.Listbox(top_frame, exportselection=False)
        listbox.pack(fill=tk.BOTH, expand=True)
        for text_item, _ in sorted(treffer, key=lambda x: x[0].lower()):
            listbox.insert(tk.END, text_item)
        listbox.selection_set(0)
        listbox.focus_set()

        def waehlen_treffer(_event=None):
            sel = listbox.curselection()
            if not sel:
                return
            chosen_text = listbox.get(sel[0])
            try:
                idx_val = int(chosen_text.rsplit(":", 1)[1].strip())
            except ValueError:
                idx_val = 0
            res_win.destroy()
            self.adresse_anzeigen(idx_val)
            if "ID" in self.field_vars:
                self.adresse_aktiv = self.field_vars["ID"].get().strip()

        def abbrechen_treffer(_event=None):
            res_win.destroy()
            self.adresse_anzeigen(0 if self.records else -1)

        btn_bar = ttk.Frame(top_frame)
        btn_bar.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(btn_bar, text="Wählen", command=waehlen_treffer).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_bar, text="Abbrechen", command=abbrechen_treffer).pack(side=tk.LEFT, padx=4)

        listbox.bind("<Double-Button-1>", waehlen_treffer)
        listbox.bind("<Return>", waehlen_treffer)
        res_win.bind("<Escape>", abbrechen_treffer)

    # -----------------------------------------------------------------------
    # UI-Aufbau & Anzeige
    # -----------------------------------------------------------------------

    def _aktualisiere_ds_nummer(self) -> None:
        if not hasattr(self, "ds_nummer_var"):
            return
        total = len(self.records)
        pos = (self.current_idx + 1) if (total > 0 and self.current_idx >= 0) else 0
        self.ds_nummer_var.set(f"Datensatz {pos} von {total}")

    def adresse_anzeigen(self, idx: int) -> None:
        if not self.records or idx < 0 or idx >= len(self.records):
            self.current_idx = -1
            for canon_name, var in self.field_vars.items():
                var.set("")
            self._aktualisiere_ds_nummer()
            return

        self.current_idx = idx
        rec = self.records[self.current_idx]

        for canon_name, var in self.field_vars.items():
            val = self._get_record_value(rec, canon_name)
            text_val = "" if val is None else str(val)
            if canon_name in self.NUMERIC_FIELDS and text_val.strip() == "":
                text_val = " "
            var.set(text_val)

        self._aktualisiere_ds_nummer()

    def _apply_initial_geometry(self) -> None:
        w = max(400, self.adr_fenster_b)
        h = max(300, self.adr_fenster_h)
        if self.adr_fenster_x is not None and self.adr_fenster_y is not None:
            self.root.geometry(f"{w}x{h}+{self.adr_fenster_x}+{self.adr_fenster_y}")
        else:
            self.root.update_idletasks()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            cx = max(0, (sw - w) // 2)
            cy = max(0, (sh - h) // 2)
            self.root.geometry(f"{w}x{h}+{cx}+{cy}")

    def fenster_aufbauen(self) -> None:
        title = f"SokoIur Adressauswahl V{self.version}"
        if self.offline_aktiv:
            title += " [OFFLINE]"
        self.root.title(title)
        self._apply_initial_geometry()

        icon_candidates = [
            self.pfad_ressourcen / "SokoIur.ico",
            get_bundled_resource("SokoIur.ico"),
            self._lokal_file("Icons/SokoIur.ico"),
        ]
        if platform.system() == "Windows":
            for ic in icon_candidates:
                if ic is not None and ic.exists():
                    try:
                        self.root.iconbitmap(default=str(ic))
                        break
                    except tk.TclError:
                        pass

        # Kopfzeile mit Datensatznummer
        top_bar = ttk.Frame(self.root, padding=(10, 6, 10, 4))
        top_bar.pack(fill=tk.X)
        self.ds_nummer_var = tk.StringVar(value="Datensatz 0 von 0")
        ttk.Label(top_bar, textvariable=self.ds_nummer_var, font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT)
        ttk.Label(top_bar, text=f"Netz: {self.pfad_netz}").pack(side=tk.RIGHT)

        # Scrollbarer Container mit dynamischer Breite
        outer_frame = ttk.Frame(self.root, padding=(10, 2, 10, 2))
        outer_frame.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(outer_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer_frame, orient=tk.VERTICAL, command=canvas.yview)
        form_frame = ttk.Frame(canvas)

        form_window_id = canvas.create_window((0, 0), window=form_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        def _on_canvas_configure(event):
            canvas.itemconfigure(form_window_id, width=event.width)
            canvas.configure(scrollregion=canvas.bbox("all"))

        form_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind("<Configure>", _on_canvas_configure)

        # Reihenweise Felder aufbauen
        for row_idx, row_items in enumerate(self.ZEILEN_DEFINITION):
            row_frame = ttk.Frame(form_frame)
            row_frame.grid(row=row_idx, column=0, sticky="ew", pady=2)
            form_frame.columnconfigure(0, weight=1)

            col_cursor = 0
            for label_text, aliases in row_items:
                canon_name = aliases[0]
                is_readonly = canon_name in self.READONLY_FIELDS
                is_numeric = canon_name in self.NUMERIC_FIELDS

                lbl = ttk.Label(row_frame, text=f"{label_text}:", anchor="e")
                lbl.grid(row=0, column=col_cursor, padx=(6, 4), pady=1, sticky="e")
                row_frame.columnconfigure(col_cursor, weight=0)
                col_cursor += 1

                var = tk.StringVar(value="")
                self.field_vars[canon_name] = var

                justify = tk.RIGHT if is_numeric else tk.LEFT
                state = "readonly" if is_readonly else "normal"
                width_hint = 10 if canon_name in ("ID", "PLZ", "BLZ", "Kto") else 18

                entry = ttk.Entry(
                    row_frame,
                    textvariable=var,
                    width=width_hint,
                    justify=justify,
                    state=state,
                )
                entry.grid(row=0, column=col_cursor, padx=(0, 8), pady=1, sticky="ew")
                row_frame.columnconfigure(col_cursor, weight=1)
                self.field_widgets[canon_name] = entry
                col_cursor += 1

                if canon_name == "Kto":
                    entry.bind("<FocusOut>", self._on_kto_blur)
                elif canon_name == "BLZ":
                    entry.bind("<FocusOut>", self._on_blz_blur)
                elif canon_name == "PLZ":
                    entry.bind("<FocusOut>", self._on_plz_blur)

        # Aktionsbuttons am unteren Rand
        btn_bar = ttk.Frame(self.root, padding=(10, 8))
        btn_bar.pack(fill=tk.X, side=tk.BOTTOM)

        ttk.Button(btn_bar, text="< Zurück", command=self.zurueck_klick).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_bar, text="Vor >", command=self.vor_klick).pack(side=tk.LEFT, padx=2)

        btn_speichern = tk.Button(
            btn_bar,
            text="Speichern",
            bg="#2e9e44",
            fg="white",
            activebackground="#237d34",
            activeforeground="white",
            relief=tk.RAISED,
            padx=8,
            pady=2,
            command=lambda: self.speichern_klick(False),
        )
        btn_speichern.pack(side=tk.LEFT, padx=(10, 2))

        btn_ok = tk.Button(
            btn_bar,
            text="OK",
            bg="#2e9e44",
            fg="white",
            activebackground="#237d34",
            activeforeground="white",
            relief=tk.RAISED,
            padx=10,
            pady=2,
            command=self.waehlen_klick,
        )
        btn_ok.pack(side=tk.LEFT, padx=2)

        btn_neu = tk.Button(
            btn_bar,
            text="Neu",
            bg="#f2c900",
            fg="black",
            activebackground="#d4b000",
            activeforeground="black",
            relief=tk.RAISED,
            padx=10,
            pady=2,
            command=self.neu_klick,
        )
        btn_neu.pack(side=tk.LEFT, padx=2)

        btn_loeschen = tk.Button(
            btn_bar,
            text="Löschen",
            bg="#d93829",
            fg="white",
            activebackground="#b0281b",
            activeforeground="white",
            relief=tk.RAISED,
            padx=8,
            pady=2,
            command=self.loeschen_klick,
        )
        btn_loeschen.pack(side=tk.LEFT, padx=2)

        ttk.Button(btn_bar, text="Suchen...", command=self.suche_dialog_oeffnen).pack(side=tk.LEFT, padx=(10, 2))
        ttk.Button(btn_bar, text="≡", width=3, command=self.changelog_oeffnen).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_bar, text="?", width=3, command=self.hilfe_oeffnen).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_bar, text="Abbrechen", command=self.abbruch_klick).pack(side=tk.RIGHT, padx=2)

        self.root.bind("<F1>", self.hilfe_oeffnen)
        self.root.protocol("WM_DELETE_WINDOW", self.abbruch_klick)
        self.root.bind("<Destroy>", self._on_root_destroy)

    def _on_root_destroy(self, event) -> None:
        if event.widget is self.root:
            self.speichere_fenster_geometrie()


def main() -> None:
    cmd_1 = sys.argv[1] if len(sys.argv) > 1 else ""
    root = tk.Tk()
    SokoIurAdressApp(root, cmd_param_1=cmd_1, version=APP_VERSION)
    root.mainloop()


if __name__ == "__main__":
    main()
