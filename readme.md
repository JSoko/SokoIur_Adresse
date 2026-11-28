# SokoIur Adresse

**SokoIur Adresse** ist das zentrale Adresserfassungs- und Verwaltungsmodul der **SokoIur Kanzleilösung** für Windows. Die Anwendung verwaltet Mandanten-, Gegner-, Gerichts- und Beteiligtendaten kanzleiweit in einer gemeinsamen Microsoft-Access-Datenbank (`adressen.mdb`) – lokal im eigenen Kanzleinetzwerk, ohne Cloud-Zwang und mit nahtloser Integration in bestehende SokoIur-Programmkomponenten.

---

## Inhaltsverzeichnis

- [Funktionsumfang](#-funktionsumfang)
- [Architektur & Verzeichnisstruktur](#-architektur--verzeichnisstruktur)
- [Systemvoraussetzungen](#-systemvoraussetzungen)
- [Installation & Rollout](#-installation--rollout)
- [Kommandozeilen-Parameter & Integration](#-kommandozeilen-parameter--integration)
- [Konfigurationsdateien & Datensicherheit](#-konfigurationsdateien--datensicherheit)
- [Selbst kompilieren (Build-Prozess)](#-selbst-kompilieren-build-prozess)
- [Lizenzen & Drittkomponenten](#-lizenzen--drittkomponenten)
- [Kontakt & Projektseite](#-kontakt--projektseite)

---

## ✨ Funktionsumfang

* **Zentrale Stammdatenpflege:** Übersichtliche, dynamisch skalierende 14-zeilige Eingabemaske für Personen-, Firmen- und Beteiligtenadressen inklusive geschäftlicher/privater Kontaktdaten, Bankverbindung, Geburtsdaten, Bemerkungen und Mandanten-Cloudzugängen.
* **Mehr-Feld-Suche mit Platzhaltern:** Gleichzeitige Suche über bis zu 8 Felder (`Name`, `Vorname`, `Straße`, `PLZ`, `Ort`, `Cloudlink`, `Telefon Mobil`, `Bemerkung`) mit `UND`- oder `ODER`-Verknüpfung sowie `*`-Platzhaltern.
* **Intelligente Eingabehilfen:**
  * Automatische Ortsergänzung beim Verlassen des `PLZ`-Feldes über `plz.mdb`.
  * SEPA-Plausibilitätsprüfung (IBAN in `Kto`, BIC in `BLZ`) sowie automatische Bankenerkennung.
* **Nahtlose Kanzlei-Integration:** Direkter Aufruf aus anderen SokoIur-Modulen (`suche` oder direkte Adress-ID) und definierte Rückgabe der gewählten ID über `%APPDATA%\SokoIur\Adresswahl.siu`.
* **Offlinemodus & Komfortfunktionen:** Unterstützung eines konfigurierbaren Offline-Datenpfads, automatisches Speichern von Fensterposition und -größe (`lokal.siu`), integriertes HTML-Handbuch (`?` / `F1`) sowie Änderungsprotokoll (`≡` / `changelog.html`).

---

## 🗂️ Architektur & Verzeichnisstruktur

Um Kompatibilität mit bestehenden SokoIur-Modulen zu gewährleisten und gleichzeitig Konflikte zwischen Python-Laufzeitumgebungen oder Wartezeiten durch Temp-Entpackvorgänge auszuschließen, nutzt **SokoIur Adresse** eine saubere Trennung zwischen Starter, Hauptprogramm und Benutzerdaten:

| Verzeichnis / Pfad | Inhalt | Aufgabe |
| :--- | :--- | :--- |
| `C:\Program Files\si_adresse\` | `Adresse.exe` (`--onedir`), `_internal\`, `html\`, `SokoIur.ico` | Isoliertes Hauptprogramm ohne Temp-Entpacken beim Start. |
| `C:\Program Files (x86)\SokoIur\` *(bzw. gewähltes Ziel)* | C#-Starter `Adresse.exe` | Nativ kompilierter Starter (`csc.exe`) an der gewohnten Stelle für aufrufende Module. |
| `%APPDATA%\si_adresse\` | `html\SokoIur_Adresse_Hilfe.html`, `html\changelog.html`, `SokoIur.ico` | Benutzerspezifische Ressourcen (werden beim Programmstart bereitgestellt/aktualisiert). |
| `%APPDATA%\SokoIur\` | `lokal.siu`, `Adresswahl.siu` | Arbeitsplatzkonfiguration und Übergabe-/Rückgabedatei im Zeichensatz `cp1252`. |
| `[Pfad_Netz]\` *(lt. `lokal.siu`)* | `adressen.mdb`, `plz.mdb`, `Adressen.siu`, `datenstand.siu` | Gemeinsame Netzwerkdatenbanken und ID-/Synchronisationsdateien der Kanzlei. |

---

## 💻 Systemvoraussetzungen

* **Betriebssystem:** Windows 10 oder Windows 11 (64-Bit / x64).
* **ODBC-Treiber:** Installierte *Microsoft Access Database Engine* (`Microsoft Access Driver (*.mdb, *.accdb)`).
* **SokoIur-Arbeitsplatz:** Eingerichtete `%APPDATA%\SokoIur\lokal.siu` mit gültigem `[Pfade] Netz=...`-Eintrag.

---

## 🚀 Installation & Rollout

1. Starten Sie das Setup-Programm **`sokoiur_adresse_update.exe`** mit Administratorrechten.
2. Wählen Sie im Assistenten das bestehende Programmverzeichnis Ihrer SokoIur-Installation für den Starter (Standard: `C:\Program Files (x86)\SokoIur`).
3. Das Setup installiert das Hauptprogramm isoliert unter `C:\Program Files\si_adresse` und platziert den Starter im gewählten Programmverzeichnis.
4. Beim ersten Start unter dem jeweiligen Windows-Benutzerkonto legt `Adresse.exe` automatisch `%APPDATA%\si_adresse` an und kopiert Hilfe und Changelog dorthin.

---

## ⚙️ Kommandozeilen-Parameter & Integration

Der C#-Starter reicht alle Startparameter 1:1 an `C:\Program Files\si_adresse\Adresse.exe` weiter:

| Aufruf | Verhalten |
| :--- | :--- |
| `Adresse.exe` | Öffnet die Adressverwaltung mit dem ersten Datensatz (alphabetisch nach `Name`). |
| `Adresse.exe suche` | Öffnet das Hauptfenster und startet unmittelbar den Suchdialog zur Adressauswahl. |
| `Adresse.exe <ID>` | Springt direkt zum Datensatz mit der angegebenen numerischen Adress-ID (z. B. `Adresse.exe 142`). |

**Rückgabe an aufrufende Programme (`%APPDATA%\SokoIur\Adresswahl.siu`):**
* **Klick auf `OK`:** Speichert den Datensatz, schreibt die numerische `ID` in `Adresswahl.siu`, aktualisiert `datenstand.siu` und beendet das Programm.
* **Klick auf `Abbrechen` (oder Schließen):** Schreibt `0` in `Adresswahl.siu`, aktualisiert `datenstand.siu` und beendet das Programm.

---

## 🛡️ Konfigurationsdateien & Datensicherheit

* **Zeichensatzkompatibilität (`cp1252`):** Alle `*.siu`-Dateien werden tolerant eingelesen (`cp1252`, `utf-8-sig`, `latin-1`) und verlustarm in `cp1252` (Windows-1252 / ANSI) geschrieben.
* **Atomares Schreiben (`os.fsync` / `os.replace`):** Änderungen an `lokal.siu`, `Adresswahl.siu`, `Adressen.siu` und `datenstand.siu` erfolgen über temporäre Dateien im Zielverzeichnis, sodass Netzwerkunterbrechungen keine beschädigten oder abgeschnittenen Dateien hinterlassen.
* **Transaktionssichere SQL-Zugriffe:** Alle Datenbankoperationen nutzen parametrisierte ODBC-Abfragen (`?`) sowie explizite Transaktionen mit automatischem `Rollback` im Fehlerfall.

---

## 🔨 Selbst kompilieren (Build-Prozess)

### Voraussetzungen für den Build
* Python 3 (inkl. `pyodbc` und `pyinstaller`)
* Microsoft .NET Framework 4.0+ (`csc.exe` im Windows-Systemverzeichnis)
* [Inno Setup 7](https://jrsoftware.org/isinfo.php) (`ISCC.exe`)

### Build ausführen
Führen Sie im Projektverzeichnis die Automatisierungsdatei **`compile.cmd`** aus:

```bat
compile.cmd
```

Das Skript führt vollautomatisch folgende Schritte aus:
1. Erhöht die Build-Nummer in `build_number.txt` (`V1.000001`, `V1.000002`, ...) und erzeugt `version.py` sowie `version.txt`.
2. Erstellt über `make_snapshot.ps1` einen vollständigen Quellcode-Snapshot unter `Gesamtcode\`.
3. Paketiert `Adresse.py` mit PyInstaller als `--onedir`-Anwendung (inkl. `SokoIur.ico`, `html\SokoIur_Adresse_Hilfe.html` und `html\changelog.html`).
4. Kompiliert den nativen C#-Starter (`adresse_launcher.cs`) mit `csc.exe`.
5. Erstellt über Inno Setup 7 (`installer_adresse.iss`) das fertige Setup-Paket **`sokoiur_adresse_update.exe`** im Projektverzeichnis.

---

## 📄 Lizenzen & Drittkomponenten

* **Python 3 & Standardbibliothek** (`tkinter`, `configparser`, `ctypes`, `pathlib`, `tempfile`, `shutil`, `webbrowser` u. a.): [Python Software Foundation License (PSF License Version 2)](https://docs.python.org/3/license.html)
* **pyodbc:** [MIT License](https://github.com/mkleehammer/pyodbc/blob/master/LICENSE.txt)
* **PyInstaller:** [GPL-2.0 License mit Bootloader-Ausnahme](https://pyinstaller.org/en/stable/license.html)
* **Inno Setup:** [Inno Setup License](https://jrsoftware.org/files/is/license.txt)

---

## 📬 Kontakt & Projektseite

* **Anbieterin:** Ursula Sokolowski, Offenbacher Str. 99, 63263 Neu-Isenburg
* **Webseite:** [https://6078.de](https://6078.de) &bull; [https://erech.6078.de](https://erech.6078.de)
* **E-Mail:** [SokoIur@6078.de](mailto:SokoIur@6078.de)