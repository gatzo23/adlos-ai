# adlos-ai

**Ende-zu-Ende-verschlüsselte (E2EE) Bridge zwischen dem [Adlos Messenger](https://adlos.de) und lokalen KI-Modellen — komplett ohne Port-Forwarding, ohne VPN und ohne Cloud.**

Chatte vom Smartphone aus privat mit **Ollama**, **LM Studio**, **vLLM**, **LocalAI** oder **OpenWebUI** auf deinem eigenen PC, Mac oder Homeserver. Unterstützt **Text-Chat**, **Bilder/Vision** und **optionale Sprachnachrichten (Whisper)**.

---

## Inhaltsverzeichnis
1. [Voraussetzungen](#1-voraussetzungen)
2. [Installation (Schritt für Schritt)](#2-installation-schritt-für-schritt)
   - [Option A: Fertige ausführbare Datei (Windows / macOS / Linux)](#option-a-fertige-ausführbare-datei-am-einfachsten)
   - [Option B: Installation mit Python (empfohlen für Entwickler)](#option-b-installation-mit-python-311)
   - [Option C: Docker / Docker Compose](#option-c-docker--docker-compose)
3. [Lokales KI-Backend einrichten (Ollama oder LM Studio)](#3-lokales-ki-backend-einrichten)
4. [Mit Adlos Messenger koppeln (QR-Code)](#4-mit-adlos-messenger-koppeln-qr-code)
5. [Chat-Befehle](#5-chat-befehle)
6. [Konfiguration (`.env`) & Sprachnachrichten (Whisper)](#6-konfiguration-env--sprachnachrichten-whisper)
7. [Autostart einrichten (Windows, macOS, Linux)](#7-autostart-einrichten)
8. [Sicherheit & Architektur](#8-sicherheit--architektur)
9. [Häufige Probleme (Troubleshooting)](#9-häufige-probleme-troubleshooting)

---

## 1. Voraussetzungen

Du brauchst lediglich:
1. **Adlos Messenger** auf deinem Smartphone.
2. Ein **lokales KI-Backend** auf deinem Rechner/Server:
   - **[Ollama](https://ollama.com)** *(Standard, am einfachsten)* **oder**
   - **[LM Studio](https://lmstudio.ai)** / **vLLM** / **LocalAI** / **OpenWebUI** (OpenAI-kompatible API).
3. **Kein offener Router-Port und kein VPN nötig** — `adlos-ai` baut ausschließlich ausgehende HTTPS-Verbindungen zum Adlos-Relay (deine PocketBase-Instanz) auf.

---

## 2. Installation (Schritt für Schritt)

### Option A: Fertige ausführbare Datei (am einfachsten)

Falls du kein Python installieren möchtest, lade einfach die passende Datei aus den [GitHub Releases](https://github.com/gatzo23/adlos-ai/releases) herunter:

- **Windows:** `adlos-ai-windows-amd64.exe` (optional in `adlos-ai.exe` umbenennen)
- **macOS (Apple Silicon):** `adlos-ai-macos-arm64`
- **Linux:** `adlos-ai-linux-amd64`

Unter macOS/Linux einmalig ausführbar machen:
```bash
chmod +x adlos-ai-*
```

Danach direkt starten:
```bash
# Windows (PowerShell / Eingabeaufforderung)
.\adlos-ai-windows-amd64.exe --pair --qr-web

# macOS / Linux
./adlos-ai-linux-amd64 --pair --qr-web
```

---

### Option B: Installation mit Python 3.11+

#### 1. Repository herunterladen
```bash
git clone https://github.com/gatzo23/adlos-ai.git
cd adlos-ai
```

#### 2. Virtuelle Umgebung erstellen und installieren

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[png]"
```

**Windows (PowerShell):**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[png]"
```

> **Optional für `uv`-Nutzer:** `uv sync --extra png` und danach `uv run adlos-ai --pair --qr-web`.
> **Optional für lokale Sprachnachrichten (`faster-whisper`):** `pip install -e ".[png,whisper]"`.

#### 3. Installation prüfen
```bash
adlos-ai --version
```

---

### Option C: Docker / Docker Compose

Ideal für Homeserver, NAS oder wenn Ollama/LM Studio bereits auf dem Host läuft (`host.docker.internal` ist vorkonfiguriert):

```bash
git clone https://github.com/gatzo23/adlos-ai.git
cd adlos-ai

# 1. Beim ersten Start im Pairing-Modus starten und QR-Code scannen:
docker compose run --rm adlos-ai --pair

# 2. Nach erfolgreicher Kopplung dauerhaft im Hintergrund laufen lassen:
docker compose up -d
```

Logs ansehen (enthalten niemals Klartext-Nachrichten):
```bash
docker compose logs -f adlos-ai
```

---

## 3. Lokales KI-Backend einrichten

### Mit Ollama (Standard)
1. [Ollama installieren](https://ollama.com) und starten.
2. Ein Modell laden (z. B. `llama3.2` für Text oder `gemma3` / `llama3.2-vision` für Fotos):
   ```bash
   ollama pull llama3.2
   ```
3. Fertig! `adlos-ai` verbindet sich standardmäßig mit `http://localhost:11434` und dem Modell `llama3.2`.

### Mit LM Studio (oder anderer OpenAI-kompatibler API)
1. In **LM Studio** ein Modell laden und den **Local Server** starten (Standard-Port `1234`).
2. `adlos-ai` mit OpenAI-Backend starten (oder in `.env` konfigurieren):
   ```bash
   adlos-ai --backend openai --model <dein-modellname> --pair
   ```
   Alternativ kannst du das Backend später jederzeit direkt im Chat mit `/backend openai` und `/models` wechseln.

---

## 4. Mit Adlos Messenger koppeln (QR-Code)

1. Starte `adlos-ai` im Pairing-Modus:
   ```bash
   adlos-ai --pair --qr-web
   ```
   - Der QR-Code erscheint **direkt im Terminal**.
   - Zusätzlich öffnet `--qr-web` eine lokale Vorschau unter **http://127.0.0.1:8765** (besonders praktisch unter Windows/Docker, falls Terminal-Blöcke schwer scanbar sind).
   - Mit `--qr-png qr.png` kannst du den QR-Code auch als PNG-Bild speichern.

2. Öffne **Adlos Messenger** auf deinem Smartphone → **Neuer Kontakt / QR-Code scannen** → scanne den QR-Code.

3. **Fertig!** Adlos führt automatisch den verschlüsselten Handshake durch:
   - `adlos-ai` speichert deinen Raum-Schlüssel lokal in `state.json` (Dateirechte `0600`).
   - Der Handshake wird sofort vom Relay gelöscht.
   - Du erhältst eine verschlüsselte Begrüßungsnachricht in Adlos.

> **Sicherheitshinweis:** Sobald mindestens ein Nutzer gekoppelt ist, lehnt `adlos-ai` beim normalen Start (`adlos-ai`) alle neuen fremden Handshakes ab. Um später ein weiteres Gerät/einen weiteren Nutzer zu koppeln, starte einmalig wieder mit `adlos-ai --pair`.

---

## 5. Chat-Befehle

Diese Befehle kannst du direkt im Adlos-Chat senden:

| Befehl | Funktion |
| :--- | :--- |
| `/help` | Übersicht aller Befehle anzeigen |
| `/models` | Verfügbare Modelle des aktiven Backends auflisten |
| `/model <name>` | Modell wechseln (z. B. `/model gemma3` oder `/model llama3.2-vision`) |
| `/backend <ollama\|openai>` | Zwischen Ollama und OpenAI-kompatibler API umschalten |
| `/reset` | Gesprächsverlauf (Kontext) für diesen Chat löschen |
| `/system <prompt>` | Eigenen System-Prompt setzen (`/system` zum Anzeigen, `/system reset` zum Zurücksetzen) |
| `/status` | Aktives Backend, Modell, Relay, Verlauf und Whisper-Status anzeigen |

---

## 6. Konfiguration (`.env`) & Sprachnachrichten (Whisper)

Kopiere [`.env.example`](.env.example) nach `.env` und passe bei Bedarf die Werte an:

```bash
cp .env.example .env
```

Wichtige Optionen:
```dotenv
# Relay (Standard: https://your-pocketbase.example.com, auch für eigene PocketBase-Instanzen)
ADLOS_AI_RELAY_URL=https://your-pocketbase.example.com
ADLOS_AI_BOT_NAME=Adlos AI

# Backend ("ollama" oder "openai")
ADLOS_AI_LLM_BACKEND=ollama
ADLOS_AI_LLM_MODEL=llama3.2
ADLOS_AI_OLLAMA_BASE_URL=http://localhost:11434
ADLOS_AI_OPENAI_BASE_URL=http://localhost:1234/v1

# Gesprächsverlauf pro Raum
ADLOS_AI_MAX_HISTORY_MESSAGES=20
```

### Sprachnachrichten aktivieren (optional)
- **Variante 1 — Lokaler Whisper-Server (z. B. `whisper.cpp`, Speaches, LocalAI):**
  ```dotenv
  ADLOS_AI_WHISPER_MODE=api
  ADLOS_AI_WHISPER_API_URL=http://localhost:8000/v1/audio/transcriptions
  ADLOS_AI_WHISPER_MODEL=whisper-1
  ```
- **Variante 2 — Integriertes `faster-whisper`:**
  ```bash
  pip install "adlos-ai[whisper]"
  ```
  ```dotenv
  ADLOS_AI_WHISPER_MODE=local
  ADLOS_AI_WHISPER_LOCAL_MODEL=base
  ```

### Speicherort der `state.json`
Die lokale Konfigurations-/State-Datei wird automatisch im OS-Standardordner gespeichert:
- **Linux:** `~/.config/adlos-ai/state.json`
- **macOS:** `~/Library/Application Support/adlos-ai/state.json`
- **Windows:** `%APPDATA%\adlos\adlos-ai\state.json`

---

## 7. Autostart einrichten

### Linux (`systemd` User-Service)
```bash
mkdir -p ~/.config/systemd/user ~/.config/adlos-ai
cp deploy/systemd/adlos-ai.service ~/.config/systemd/user/
cp .env.example ~/.config/adlos-ai/.env
systemctl --user daemon-reload
systemctl --user enable --now adlos-ai.service
```

### macOS (`launchd`)
```bash
cp deploy/launchd/de.adlos.adlos-ai.plist ~/Library/LaunchAgents/
launchctl load -w ~/Library/LaunchAgents/de.adlos.adlos-ai.plist
```

### Windows (Aufgabenplanung / Task Scheduler)
```powershell
.\deploy\windows\install-task.ps1 -BinaryPath "C:\Tools\adlos-ai.exe"
```

---

## 8. Sicherheit & Architektur

```text
Adlos Messenger (Smartphone)
        │  AES-256-CBC (PKCS7) — Text & Medien Ende-zu-Ende-verschlüsselt
        ▼
PocketBase Relay (https://your-pocketbase.example.com)
        │  Ausgehendes HTTPS / Realtime SSE + Polling-Fallback (kein Port-Forwarding)
        ▼
adlos-ai (lokal auf deinem Rechner)
  • Entschlüsselung von Text, Fotos & Audio ausschließlich im Arbeitsspeicher (RAM)
  • Sofortiges Löschen verarbeiteter Nachrichten vom Relay
  • Allowlist für gekoppelte sender_ids
  • Kein Klartext-Logging
        │
        ▼
Ollama / LM Studio / vLLM / LocalAI / OpenWebUI (localhost)
```

---

## 9. Häufige Probleme (Troubleshooting)

- **Bot antwortet mit `Ollama request failed`:** Prüfe, ob Ollama läuft (`ollama list`) und das eingestellte Modell heruntergeladen wurde (`ollama pull llama3.2`).
- **Bilder werden nicht erkannt:** Wechsle mit `/model llama3.2-vision` oder `/model gemma3` auf ein Vision-fähiges Modell.
- **Neuer Nutzer kann nicht koppeln:** Starte `adlos-ai` einmalig mit `--pair`, scanne den QR-Code und starte danach wieder normal.
- **Docker erreicht lokales Ollama nicht:** Unter Linux muss Ollama ggf. auf `0.0.0.0:11434` lauschen (`OLLAMA_HOST=0.0.0.0`).

---

## Lizenz

MIT-Lizenz — siehe [`LICENSE`](LICENSE).
