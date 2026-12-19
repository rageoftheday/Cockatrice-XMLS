# Cockatrice Universal Importer

A free, standalone, cross-platform database importer and alternative to Cockatrice Oracle. Designed for users who have difficulty installing or running the original Oracle application.

Automatically download, extract, convert, validate and install Magic: The Gathering card databases, tokens and Scryfall Oracle tags.

## Features

- Four selectable database providers.
- Custom card, token and Oracle tag URLs.
- Automatic MTGJSON-to-Cockatrice XML conversion.
- Automatic extraction of compressed databases.
- Automatic renaming to `cards.xml` and `tokens.xml`.
- Scryfall Oracle tags integrated directly into the card database.
- Automatic Cockatrice data folder detection.
- Support for installed and portable Cockatrice installations.
- Automatic backups and backup restoration.
- Saved default provider and installation preferences.
- Quick Update functionality.
- Dark and light themes.
- Download progress, speed and estimated remaining time.
- Database validation and detailed audit reports.
- No Python or Oracle installation required when using compiled releases.

## Supported Database Providers

| Provider | Cards | Tokens | Oracle Tags |
|---|---|---|---|
| Official Cockatrice | MTGJSON | Official Cockatrice | Scryfall |
| RageOfTheDay | Enhanced XML | Enhanced Tokens | Scryfall |
| Ebbit | Prebuilt XML | Official Cockatrice | Scryfall |
| Custom | User-defined | User-defined | User-defined |

Ebbit uses the official Cockatrice token database because it does not provide a separate token database.

## How to Download and Use

### Windows

1. Download the Windows ZIP from the repository's Releases section.
2. Extract the entire ZIP into a folder of your choice.
3. Open the extracted folder.
4. Launch `Cockatrice-Universal-Importer.exe`.

Keep the executable and its accompanying files together.

### macOS and Linux

Download the appropriate release for your operating system when available, extract the archive and launch the application.

### Updating Your Cockatrice Database

1. Close Cockatrice before updating.
2. Launch Cockatrice Universal Importer.
3. Select your preferred database provider.
4. Select the components you want to update:
   - **Cards:** Magic: The Gathering card database.
   - **Tokens:** Token database and related information.
   - **Oracle Tags:** Scryfall card classification tags.
5. Verify your Cockatrice data folder.
6. Enable **Save as my default for next launch** if you want to remember your preferences.
7. Click **Download & Install**.
8. Wait for the import to complete.
9. Click **Open Cockatrice**.

The importer automatically handles downloading, decompression, conversion, validation and installation.

## Database Sources

### Official Cockatrice

Cards:

```text
https://www.mtgjson.com/api/v5/AllPrintings.json.xz
```

Tokens:

```text
https://raw.githubusercontent.com/Cockatrice/Magic-Token/master/tokens.xml
```

### RageOfTheDay

Cards:

```text
https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/mtg.xml
```

Tokens:

```text
https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/tokens.xml.xz
```

### Ebbit

Cards:

```text
https://github.com/ebbit1q/mtgxml/releases/latest/download/mtg.xml.xz
```

Tokens:

```text
https://raw.githubusercontent.com/Cockatrice/Magic-Token/master/tokens.xml
```

### Scryfall Oracle Tags

```text
https://api.scryfall.com/bulk-data/oracle-tags
```

The importer automatically resolves the latest Oracle tag download and integrates the tags into `cards.xml`.

### Custom Sources

Select **Custom** or edit the displayed source URLs to use your preferred databases.

The **Local File** buttons also allow you to import compatible database files stored on your computer.

## Cockatrice Data Folder

The importer supports automatic detection and manual folder selection.

| Button | Description |
|---|---|
| Browse | Manually select a data folder. |
| Auto Detect | Search common locations for Cockatrice installations. |
| Reset Default | Restore the operating system's standard data folder path. |

Common default locations:

**Windows**

```text
%LOCALAPPDATA%\Cockatrice\Cockatrice
```

**macOS**

```text
~/Library/Application Support/Cockatrice/Cockatrice
```

**Linux**

```text
~/.local/share/Cockatrice/Cockatrice
```

Portable and customized installations may use different locations.

Reset Default only changes the selected path. It does not delete your files.

## Additional Functions

### Quick Update

Updates your database using your saved preferences without requiring you to configure the sources again.

### Restore Backup

Allows you to restore a previous database if an update causes problems.

Backups are stored inside the selected data folder under:

```text
CUI-backups
```

### Export Audit Report

Exports detailed Oracle tag matching results, including unmatched cards and changes to tag assignments.

### Detailed Logging

Displays additional diagnostic information during imports. Enable this when troubleshooting or reporting an issue.

### Dark and Light Themes

Use the theme selector in the upper-right corner to switch between dark and light mode.

## Running From Python Source

Python is only required when running the source code or building your own executable.

### Requirements

- Python 3.13 recommended.
- Tkinter.
- pip.
- ijson.
- certifi.
- PyInstaller for standalone builds.

Download Python from:

https://www.python.org/downloads/

Open PowerShell inside the extracted source directory and install the dependencies:

```powershell
py -3.13 -m pip install -r requirements.txt
```

Launch the application:

```powershell
pyw -3.13 importer.pyw
```

You can also double-click `importer.pyw` if Python file associations are configured correctly.

## Building a Standalone Windows Executable

### Method 1 — Automatic Build (Recommended)

1. Download and extract the build source package.
2. Open PowerShell inside the extracted directory.
3. Run:

```powershell
.\build-windows.ps1
```

The build script automatically:

- Installs required dependencies.
- Compiles the application using PyInstaller.
- Configures the executable to run without a console window.
- Packages the application into a ZIP archive.
- Generates a SHA-256 checksum.

The completed release archive will be named:

```text
Cockatrice-Universal-Importer-Windows.zip
```

### Method 2 — Manual Build

Install the dependencies:

```powershell
py -3.13 -m pip install --upgrade pip
py -3.13 -m pip install pyinstaller ijson certifi
```

Build the application:

```powershell
py -3.13 -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name "Cockatrice-Universal-Importer" --collect-all ijson --collect-all certifi importer.pyw
```

The executable will be located at:

```text
dist\Cockatrice-Universal-Importer\Cockatrice-Universal-Importer.exe
```

Distribute the entire `Cockatrice-Universal-Importer` folder, not just the executable.

To create a release ZIP:

```powershell
Compress-Archive -Path "dist\Cockatrice-Universal-Importer" -DestinationPath "Cockatrice-Universal-Importer-Windows.zip" -Force
```

### Optional — Single-File Executable

If you prefer a single executable:

```powershell
py -3.13 -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --name "Cockatrice-Universal-Importer" --collect-all ijson --collect-all certifi importer.pyw
```

The executable will be located at:

```text
dist\Cockatrice-Universal-Importer.exe
```

Folder-based builds are recommended because self-extracting single-file applications can trigger additional antivirus false positives.

## Automated GitHub Actions Builds

The build source package includes a GitHub Actions workflow under:

```text
.github/workflows/build.yml
```

The workflow is intended to build releases for:

- Windows x64.
- macOS Intel.
- macOS Apple Silicon.
- Linux x64.

Upload the complete source package to your GitHub repository, including the hidden `.github` directory.

Open the repository's **Actions** tab, select the build workflow and run it.

Download the completed build artifacts after the workflow finishes successfully.

Native builds must be tested on their respective operating systems before distribution.

## Safety and Privacy

- Existing databases are backed up before replacement.
- Downloaded databases are validated before installation.
- Unchanged files are preserved.
- The importer is designed to leave decks, custom sets, custom artwork, themes and unrelated settings untouched.
- Administrator privileges are not normally required.
- No account or subscription is required.

The importer downloads data from the selected providers and Scryfall. Internet access is required for online imports.

## Troubleshooting

### Python Is Not Recognized

Try using the Python Launcher:

```powershell
py --version
```

If Python 3.13 is installed, use:

```powershell
py -3.13
```

### Incorrect Cockatrice Data Folder

Use **Auto Detect**, **Reset Default** or **Browse** to select the correct installation.

### Database Download Failed

Check your internet connection and source URLs. Enable Detailed Logging for additional information.

### Antivirus or Windows SmartScreen Warning

Unsigned applications and PyInstaller-generated executables may trigger security warnings.

Only download releases from trusted sources, verify their published checksums and scan the files before running them. Report suspicious detections for investigation.

### Reporting Issues

When submitting an issue, please include:

- Importer version.
- Operating system.
- Cockatrice version.
- Selected database provider.
- Relevant activity log.
- Audit report, if applicable.
- Screenshot of the problem.

Do not include passwords, credentials or other sensitive information.

## Current Release Status

**Version: 1.0.0 RC5**

The Official Cockatrice, RageOfTheDay and Ebbit database providers have successfully completed live import testing in earlier builds.

The official MTGJSON converter may produce some differences compared with the original Oracle converter. Native application compatibility, cross-platform executables and final release testing remain in progress.

## Credits

- [Cockatrice](https://github.com/Cockatrice/Cockatrice)
- [MTGJSON](https://mtgjson.com/)
- [Scryfall](https://scryfall.com/)
- [Scryfall Tagger](https://tagger.scryfall.com/)
- [Ebbit / mtgxml](https://github.com/ebbit1q/mtgxml)
- [RageOfTheDay / Cockatrice-XMLS](https://github.com/rageoftheday/Cockatrice-XMLS)

## Disclaimer

Cockatrice Universal Importer is an unofficial community-developed utility and is not affiliated with or endorsed by Wizards of the Coast.

Magic: The Gathering and its associated intellectual property belong to their respective owners.

This application is intended to be distributed free of charge.
