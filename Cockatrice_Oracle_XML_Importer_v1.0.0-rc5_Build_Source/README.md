# Cockatrice Universal Importer 1.0.0 RC5
Standalone Oracle alternative. Official MTGJSON, RageOfTheDay, Ebbit and custom sources; Scryfall Oracle tags. Ebbit defaults to official Cockatrice tokens. Close Cockatrice before importing. Existing database files are backed up. The experimental confirmation was removed after successful live conversion tests; native Oracle printing parity is not guaranteed.

## Build Windows
Extract this source package. Open PowerShell in the extracted folder and run `powershell -ExecutionPolicy RemoteSigned -File .\build-windows.ps1` (or run the commands in that script individually). Requires Python 3.13 for building only. Distribute the entire generated Windows ZIP; users extract it and launch the EXE. No Python needed by end users. Do not distribute the EXE alone.

## GitHub builds
Commit all files including .github/workflows/build.yml to the repository root. Run Build standalone importer from Actions, or push tag v1.0.0-rc5. Download the four workflow artifacts and attach the archives and checksums to a prerelease manually. macOS builds are unsigned/not notarized. Linux archive is not an AppImage. Test each platform and scan binaries before publishing. No binary builds have been executed in this source package.

Data folder: Browse, Auto Detect, or Reset Default. Reset changes only the path. Choose among detected installations using the dropdown.

RC4: Cards, Tokens and Oracle source fields are always visible.

RC5: Removed redundant Direct Oracle tags label; renamed Oracle checkbox to Oracle Tags.
