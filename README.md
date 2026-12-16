<p align="center">
  <img src="icon.png" width="112" alt="RPGMLocalizer logo">
</p>

<h1 align="center">RPGMLocalizer</h1>

<p align="center">
  <b>Play any RPG Maker or WOLF RPG game in your own language.</b><br>
  Pick the game, pick a language, press Start.<br>
  Free, open source, and the game keeps working.
</p>

<p align="center">
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/releases/latest/download/RPGMLocalizer-Windows.exe"><img alt="Download for Windows" src="https://img.shields.io/badge/Windows-Download-7C6CF8?style=for-the-badge&logo=windows&logoColor=white"></a>
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/releases/latest/download/RPGMLocalizer-Linux.AppImage"><img alt="Download for Linux" src="https://img.shields.io/badge/Linux-Download-7C6CF8?style=for-the-badge&logo=linux&logoColor=white"></a>
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/releases/latest/download/RPGMLocalizer-MacOS.zip"><img alt="Download for macOS" src="https://img.shields.io/badge/macOS-Download-7C6CF8?style=for-the-badge&logo=apple&logoColor=white"></a>
</p>

<p align="center">
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/Lord0fTurk/RPGMLocalizer?style=flat-square&label=latest&color=111827"></a>
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/Lord0fTurk/RPGMLocalizer/total?style=flat-square&color=111827"></a>
  <a href="#which-games-work"><img alt="Engines" src="https://img.shields.io/badge/Engines-XP%20%7C%20VX%20%7C%20VXA%20%7C%20MV%20%7C%20MZ%20%7C%20WOLF-111827?style=flat-square"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-111827?style=flat-square&logo=python&logoColor=white">
</p>

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#which-games-work">Games</a> ·
  <a href="#which-engine-should-i-use">Engines</a> ·
  <a href="#why-your-game-keeps-working">Why it's safe</a> ·
  <a href="#questions">Questions</a> ·
  <a href="https://github.com/Lord0fTurk/RPGMLocalizer/wiki">Wiki</a> ·
  <a href="CHANGELOG.md">What's new</a>
</p>

<p align="center">
  <img src=".github/assets/translating.png" width="860" alt="RPGMLocalizer translating a game: engine detected, language pair, Stop button, live progress with speed and time remaining">
</p>

---

## How it works

No programming needed. Download, run, translate.

<table>
  <tr>
    <td width="34%" valign="top">
      <h3>1. Pick your game</h3>
      Drag the game folder (or <code>Game.exe</code>, <code>index.html</code>) onto the window, or press <b>Browse</b>. The detected engine is shown right away.
    </td>
    <td valign="top">
      RPGMLocalizer recognizes RPG Maker XP, VX, VX Ace, MV, MZ and WOLF RPG Editor on its own. You do not choose the engine.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>2. Pick a language</h3>
      Choose the game's original language (or Auto Detect), your target language and a translation engine.
    </td>
    <td valign="top">
      Google Translate is selected by default and needs no account. AI engines are optional and give more natural dialogue.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>3. Translate and play</h3>
      Press <b>Start Translation</b>. A backup is made, the text is translated, the game files are rebuilt, and a summary shows what happened.
    </td>
    <td valign="top">
      Stop at any time. Lines that are already translated are remembered, so you can resume later without paying twice.
    </td>
  </tr>
</table>

> [!TIP]
> Game got an update? Run it again. Lines that were already translated are loaded from the cache, and only the new ones are sent for translation.

---

## Which games work?

| Engine | Data | What gets localized | Status |
| :--- | :--- | :--- | :---: |
| **WOLF RPG Editor** (ウディタ) | Binary `.mps`, `CommonEvent.dat`, `*.project` + `*.dat`, `Evtext/*.txt` | Maps, events, choices, common events, database records, scenario scripts | ✅ |
| **RPG Maker MZ** | `.json` + `js/plugins.js` | Dialogue, choices, system terms, database, plugin text | ✅ |
| **RPG Maker MV** | `.json` + `js/plugins.js` | Dialogue, choices, system terms, database, common events, plugin text | ✅ |
| **RPG Maker VX Ace** | `.rvdata2` | Dialogue, system terms, descriptions, scripts, choices | ✅ |
| **RPG Maker VX** | `.rvdata` | Dialogue, database, terms (Shift-JIS handled) | ✅ |
| **RPG Maker XP** | `.rxdata` | Maps, events, scripts, database | ✅ |

> [!NOTE]
> **Encrypted games** (`.wolf` archives, `.rgss3a`, encrypted MV/MZ assets) must be unpacked first, for example with [UberWolf](https://github.com/Sinflower/UberWolf) for WOLF games. RPGMLocalizer detects these packages and tells you what to do.

---

## Which engine should I use?

| If you want… | Use | What you need |
| :--- | :--- | :--- |
| **Free and instant** | Google Translate (or Lingva) | Nothing. No account, no key. |
| **The best quality** | DeepSeek, Gemini or OpenAI | An API key from that service. |
| **Offline and private** | Ollama / LM Studio, or Hy-MT2 | A model running on your own computer. Nothing leaves your PC. |

<details>
<summary><b>All engines compared</b></summary>
<br>

| Engine | Needs | Notes |
| :--- | :--- | :--- |
| Google Translate | Nothing | The default. Switches between alternate endpoints and backs off automatically when rate-limited. |
| Lingva | Nothing | Free Google front-end, a useful second option. |
| DeepL | API key | Official API, formality control. |
| OpenAI | API key | Also works with any OpenAI-compatible service through a custom base URL. |
| DeepSeek | API key | Strong quality for a low price. |
| Google Gemini | API key | Large context. Falls back to Google Translate if a request fails. |
| Local LLM | Ollama or LM Studio running | Uses the model you already have loaded. 100% offline. |
| Hy-MT2 (local) | A local Hy-MT2 model server | Dedicated profile for Tencent's translation model, with a connection check before the run. |
| LibreTranslate | Your own server | Self-hosted, open source. |

</details>

---

## Why your game keeps working

Generic tools treat game files as plain text and break them on the first control code. RPGMLocalizer is built around not breaking anything.

<table>
  <tr>
    <td width="50%" valign="top">
      <b>Codes stay codes</b><br>
      Control codes like <code>\C[2]</code>, <code>\V[10]</code>, <code>\N[1]</code>, icons and note tags are separated from the text <b>before</b> it is sent to a translator, and put back afterwards. A line that comes back damaged is retried; if it still fails, it is kept for review instead of being written into your game.
    </td>
    <td width="50%" valign="top">
      <b>Checked before saving</b><br>
      Every file is verified in memory before it is written, and saved atomically. A file that takes too long to save is skipped and reported instead of freezing the app, and <b>Stop</b> always responds.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <b>Names, scripts and files stay intact</b><br>
      Audio and image filenames, script calls, formulas, plugin bindings and internal symbols are never translated.
    </td>
    <td valign="top">
      <b>Non-destructive MV/MZ patch & automatic backups</b><br>
      For RPG Maker MV and MZ, <b>Runtime Patch Mode</b> (on by default) writes translations to an overlay folder without touching original game files, with one-click <b>Uninstall Patch</b>. For direct-write engines (XP/VX/VXA/WOLF), originals are backed up to <code>.rpgm_backup</code> with a session manifest.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <b>Fits the message box</b><br>
      Auto word-wrap keeps translated dialogue inside the window, with optional VisuStella <code>&lt;WordWrap&gt;</code> tags for compatible MZ games.
    </td>
    <td valign="top">
      <b>You have the last word</b><br>
      The built-in editor lists every line with its original. Search every line instantly, fix a translation, check its codes, and batch-replace safely.
    </td>
  </tr>
</table>

<p align="center">
  <img src=".github/assets/editor.png" width="860" alt="The translation editor showing original and translated dialogue side by side">
</p>

---

## Make it yours

Dark or light, with four accent colors (cyan, emerald, indigo, amber). Open **Settings › Appearance**; the choice is remembered.

<table>
  <tr>
    <td width="50%"><img src=".github/assets/light-theme.png" alt="The light theme"></td>
    <td width="50%"><img src=".github/assets/appearance.png" alt="Settings: theme and accent color picker"></td>
  </tr>
</table>

The interface is available in English, Türkçe, Deutsch, Español, Français, Português (Brasil), Русский and فارسی. It follows your system language on first launch and can be changed in **Settings**.

---

## Questions

<details>
<summary><b>Does it change my game files or saves?</b></summary>
<br>

Your saves are not touched. For RPG Maker MV and MZ, **Runtime Patch Mode** is enabled by default: translations live in `rpgmlocalizer_patch/overlay/` and are loaded at runtime via a lightweight plugin without overwriting original game files (click **Uninstall Patch** on the Home tab to remove it cleanly). For other engines or when Patch Mode is turned off, originals are copied into a `.rpgm_backup` folder before each file is changed.

> [!IMPORTANT]
> Keep a copy of the whole game folder before your first translation. It is the simplest way to start over.
</details>

<details>
<summary><b>Some lines are still in the original language.</b></summary>
<br>

Technical text, file names and codes are intentionally left alone. If a translated line would have broken a control code, it is held back and listed in the **quality review** card on the home page, where you can open the report or press **Retry issues**. You can also fix any line by hand in the editor.
</details>

<details>
<summary><b>Plugin text is not translated.</b></summary>
<br>

Translating `js/plugins.js` is off by default, because on complex plugin setups it can stall saving or crash the game. Turn on **Translate plugins.js** on the home page if you want it, and keep a backup.
</details>

<details>
<summary><b>It stopped or crashed halfway. Did I lose everything?</b></summary>
<br>

No. Translated lines are cached per game, so starting again continues where you left off. If saving ever hangs on one file, it is skipped after 60 seconds and listed in the log.
</details>

<details>
<summary><b>Where are settings and the cache stored?</b></summary>
<br>

On Windows in `%APPDATA%\RPGMLocalizer\`. If a file named `.portable` sits next to the program, everything is kept in the program folder instead.
</details>

<details>
<summary><b>Windows warns me, or my antivirus flags the app.</b></summary>
<br>

The app is not code-signed, so Windows SmartScreen may show a warning: click **More info › Run anyway**. Some antivirus programs flag apps packaged with PyInstaller by mistake. The source code is open, and you can [run it from source](#for-power-users) instead.
</details>

<details>
<summary><b>macOS says the app can't be opened.</b></summary>
<br>

The app is not notarized. Unzip it, move it to Applications, then open **System Settings › Privacy & Security** and click **Open Anyway**. If it still does not open, run this once in Terminal and try again:

```bash
xattr -cr /Applications/RPGMLocalizer.app
```

If that fails, [report it](https://github.com/Lord0fTurk/RPGMLocalizer/issues) with your macOS version and the exact message.
</details>

More help is in the [Wiki](https://github.com/Lord0fTurk/RPGMLocalizer/wiki). Found a bug? [Open an issue](https://github.com/Lord0fTurk/RPGMLocalizer/issues).

<details>
<summary>🇹🇷 <strong>Türkçe hızlı başlangıç (genişletmek için tıklayın)</strong></summary>

<br>

RPGMLocalizer, RPG Maker ve WOLF RPG oyunlarını bozmadan, tek tıkla yerelleştirmeniz için geliştirilmiş bir masaüstü aracıdır.

1. **Oyunu seçin:** Oyun klasörünü (veya `Game.exe` / `index.html`) pencereye sürükleyin ya da **Gözat**'a basın. Oyun motoru otomatik tanınır.
2. **Dilleri ve motoru seçin:** Kaynak dili, hedef dili ve çeviri motorunu belirleyin. Google ücretsizdir ve hesap gerektirmez; OpenAI, DeepSeek, Gemini veya yerel modeller daha doğal diyaloglar üretir.
3. **Başlatın:** **Çeviriyi Başlat**'a basın. Program yedek alır, oyun kodlarını koruyarak metni çevirir ve dosyaları yeniden oluşturur. İstediğiniz an durdurabilirsiniz.

**Sık sorulanlar**
- **Oyunum bozulur mu?** Hayır. Oyun kodları (`\C[1]`, `\V[2]` vb.) çeviriden önce ayrılır, sonra geri yerleştirilir. Dosyalar yazılmadan önce doğrulanır ve her dosyanın yedeği `.rpgm_backup` klasörüne alınır.
- **Yarım kalan çeviriye devam edebilir miyim?** Evet. Çevrilen satırlar oyun bazında önbellekte tutulur.
- **Şifreli oyunlar?** `.wolf`, `.rgss3a` gibi şifreli arşivler önce açılmalıdır.

</details>

---

## For power users

<details>
<summary><b>Run from source</b></summary>
<br>

Requires Python 3.12 or newer.

```bash
git clone https://github.com/Lord0fTurk/RPGMLocalizer.git
cd RPGMLocalizer
python -m venv .venv
```

Activate the environment: `.venv\Scripts\activate` on Windows, `source .venv/bin/activate` on Linux and macOS. Then:

```bash
pip install -r requirements.txt
python main.py
```

On Windows, `baslat.bat` starts the app with the local `.venv` when it exists.
</details>

<details>
<summary><b>Run the tests</b></summary>
<br>

```bash
python -m pytest -q
```
</details>

<details>
<summary><b>How the protection works</b></summary>
<br>

- **Token shield:** for Google, DeepL and LibreTranslate, control codes are replaced by placeholders the engine leaves alone (Unicode bracket tokens, XML tags or `translate="no"` spans), then restored in several passes that repair tokens an engine changed or moved. If a critical code is lost, the original line is kept.
- **Segment split:** for OpenAI-compatible, DeepSeek, Local LLM and Hy-MT2 engines, each line is split into text and code segments. Only the text goes to the model, and the code segments are re-inserted afterwards.
- **Integrity checks:** dropped or altered codes, broken `{name}` / `%s` placeholders and line-break mismatches are detected, retried one line at a time, and otherwise written to a review list instead of the game.
- **Pre-write validation:** JSON, JavaScript, Ruby Marshal and WOLF files are verified in memory before they are saved.

See [AGENTS.md](AGENTS.md) for the architecture and development rules.
</details>

---

## Support the project

RPGMLocalizer is free and built in spare time. If it saved you an evening, you can help:

- Star the repository, so others can find it.
- [Support the developer on Patreon](https://www.patreon.com/cw/LordOfTurk).
- Report bugs and ideas in [Issues](https://github.com/Lord0fTurk/RPGMLocalizer/issues), or read [CONTRIBUTING.md](CONTRIBUTING.md) to send a change.

---

## License and credits

RPGMLocalizer is released under the [GNU General Public License v3.0](LICENSE).

It builds on these open-source projects:

| Project | License | Used for |
| :--- | :---: | :--- |
| [PyQt6 / Qt](https://www.qt.io) | GPL-3.0 / LGPL-3.0 | Desktop interface (QML) |
| [tree-sitter](https://tree-sitter.github.io) | MIT | JavaScript analysis for plugin and script text |
| [lz4](https://github.com/python-lz4/python-lz4) | BSD-3-Clause | WOLF RPG compressed data |
| [Lark](https://github.com/lark-parser/lark) | MIT | RPG Maker control code grammar |
| [Lucide](https://lucide.dev) | ISC | Interface icons. A subset of the Lucide icon font ships in `src/gui/qml/fonts/` with its license (`LUCIDE_LICENSE.txt`). |

Translation engines are used through their public endpoints or official SDKs (Google Translate, Lingva, DeepL, LibreTranslate, OpenAI, Google Gemini, DeepSeek, and local OpenAI-compatible servers such as Ollama and LM Studio). The Hy-MT2 profile follows Tencent's published prompt and sampling recommendations. Hy-MT2 support and the translation quality checks were contributed by [@peresew3734](https://github.com/peresew3734).
