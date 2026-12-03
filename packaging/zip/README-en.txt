Sumikeshi Studio (墨消しスタジオ) distribution package

An app that creates PDFs in which the fields defined in forms are redacted, from scanned documents (PDF and image files).
Python and the required libraries are included in this folder, so you can use the app without an Internet connection.
This document describes the setup, updating, and uninstalling of the distribution package, and the locations of files.
How to use the screens is described in the user guide (USAGE-en.txt).
A Japanese version of this document is in README-ja.txt.

== Setup
1. If you downloaded the ZIP from the Internet (for example, from the Releases page of the public repository), unblock
   it before extracting it. If you extract it without unblocking it, Smart App Control may block the setup (install.bat).
   (1) Right-click the downloaded ZIP and open "Properties".
   (2) On the "General" tab, select the "Unblock" check box near the bottom, and click "OK".
   - If there is no "Unblock" check box (for example, for a ZIP copied from a file server or a USB drive), this step is
     not needed.
2. Extract all files from the ZIP. You can extract it anywhere, such as the Downloads folder.
   - The app does not run directly from inside the ZIP. Be sure to extract it.
3. Double-click install.bat in the extracted folder (sumikeshi-studio). It asks for the type of installation; type 1 or 2
   and press Enter (Enter alone chooses 1). If an earlier installation is found, it does not ask, and updates the app
   with the same type (see "Updating to a new version").
   - 1 (Just for me): Administrator rights are not required. The app is installed in
     %LOCALAPPDATA%\Programs\SumikeshiStudio.
   - 2 (All users of this PC): Administrator rights are required. The app is installed in
     C:\Program Files\SumikeshiStudio. Installation from a network folder cannot be done.
   When the installation is finished, "Sumikeshi Studio" appears on the Start menu and the desktop ("墨消しスタジオ" on
   Japanese Windows), and the app is added to "Installed apps" in Windows.
   When "Press Enter to close." appears, press Enter.
   You can delete the extracted folder after the installation (the installation folder has everything the app needs).
   install.bat shows its messages in the language selected on the start screen of the app (if none is selected, in the
   Windows display language).
4. The first time each user starts the app (see "Starting the app"), if the forms folder has no forms, the app asks
   whether to add the sample National Tax Agency forms (扶養控除等申告書, 保険料控除申告書, and 基・配・特・所の申告書).
   To add them, click "Add".
If you used version 0.2.0 or earlier, you can delete the folder where you extracted that version after the
installation (install.bat shows the location of that folder at the end of its window). The forms, the work log, and the
settings are kept as they are.

== Starting the app
Choose "Sumikeshi Studio" on the Start menu or the desktop.
If there is no shortcut, you can also start the app by double-clicking start.bat in the installed folder (just for me:
%LOCALAPPDATA%\Programs\SumikeshiStudio; all users: C:\Program Files\SumikeshiStudio).
Do not drag files onto .bat files (with a file whose name contains &, the part after it may be run as a separate
command). For other ways of starting the app, see "Starting the app" in USAGE-en.txt.

== Default location of the forms folder
If you do not select a forms folder on the start screen, the default location (%LOCALAPPDATA%\SumikeshiStudio\forms)
is used. The default location remains when you update to a new version.

== Command-line entry
The entry for exporting from the command line is sumikeshi-cli.bat in the installed folder (for how to use it, see
"Exporting from the command line" in USAGE-en.txt).
Example (just-for-me installation): %LOCALAPPDATA%\Programs\SumikeshiStudio\sumikeshi-cli.bat C:\scan --out C:\out
In an installation for all users, use "C:\Program Files\SumikeshiStudio\sumikeshi-cli.bat" (enclose it in quotes because
the path contains a space).
- For the list of options, run sumikeshi-cli.bat --help.
- When calling from another program or script, pass folders instead of individual file names, or call
  python\python.exe in the installed folder directly with -I -X utf8 -m sumikeshi_studio.cli.
  Example: %LOCALAPPDATA%\Programs\SumikeshiStudio\python\python.exe -I -X utf8 -m sumikeshi_studio.cli C:\scan --out C:\out
  Arguments passed to sumikeshi-cli.bat are read by the Command Prompt (cmd.exe), so if a file name containing & or a
  similar character is passed without quotes, the part after it may be run as a separate command. The same applies
  when files are dragged onto sumikeshi-cli.bat.

== Updating to a new version
The latest package is on the Releases page of the public repository
(https://github.com/hohm-sdx/sumikeshi-studio/releases).
1. Close the app. In an installation for all users, ask the other users of this PC to close it too (if a user left it
   running while signed in, the update is stopped).
2. If you downloaded the new ZIP from the Internet, unblock it before extracting it (step 1 of "Setup").
3. Extract the new ZIP, and double-click install.bat in that folder. It does not ask for the type of installation, and
   updates the app with the same type as before (when updating from version 0.2.0 or earlier, it asks for the type; see
   step 3 of "Setup"). The earlier version is replaced with the new version. The forms, the work log, and the settings
   are kept. To change the type of installation, uninstall the app first (see "Uninstalling"), and then install it.

== Uninstalling
1. Close the app.
2. In Windows "Settings", open "Apps" > "Installed apps" ("Apps & features" on Windows 10), select "Sumikeshi Studio"
   ("Sumikeshi Studio (all users)" for an installation for all users), and click "Uninstall". You can also uninstall
   by double-clicking uninstall.bat in the installed folder.
3. In the window that appears, type Y and press Enter to uninstall. The program, the shortcuts, and the entry in
   "Installed apps" are deleted. Uninstalling an installation for all users requires administrator rights.
4. You are asked whether to also delete the work log, the settings, and the forms in the default location of this
   account. Press Enter without typing anything to keep them. A forms folder selected on the start screen that is not
   the default location (such as a shared folder) is not deleted. However, if that folder is inside the folders of
   the work log and settings (%LOCALAPPDATA%\SumikeshiStudio, %APPDATA%\SumikeshiStudio), it is deleted with them.
The work logs, settings, and forms of other users are not deleted. If they are not needed, an administrator deletes
C:\Users\(user name)\AppData\Local\SumikeshiStudio and C:\Users\(user name)\AppData\Roaming\SumikeshiStudio of each user.

== When Windows blocks the app
If a message saying that Smart App Control blocked a file that may be unsafe appears when you double-click install.bat or
another file, the ZIP may have been extracted without being unblocked. Do the following.
1. Delete the extracted folder.
2. Unblock the ZIP (step 1 of "Setup").
3. Extract the ZIP again, and then double-click install.bat.
The app checks that it can load its components when it starts (this takes up to 5 minutes until the check passes
once after an installation or an update). For what happens when the loading of components is blocked, see
"When Windows blocks the app" in USAGE-en.txt.

== Locations of the work log and the crash log
- Work log: %LOCALAPPDATA%\SumikeshiStudio\worklog.csv
- Crash log: %LOCALAPPDATA%\SumikeshiStudio\crash.log (and crash_previous.log in the same folder, if it exists)

== Contents of this folder
The package (the folder where you extracted the ZIP):
install.bat        Installs and updates the app: extracts app\app.zip to the fixed location, and adds it to
                   "Installed apps" and the shortcuts (see "Setup" and "Updating to a new version")
scripts\           The PowerShell scripts that install.bat runs (install.ps1 and the shared common.ps1), and
                   find_powershell.bat, which finds PowerShell (do not run any of them directly)
app\app.zip        The app itself (install.bat extracts it to the installation folder; do not open it directly)
app\app.json       Values used to check app.zip (such as the version, size, and SHA-256)
The installation folder (just for me: %LOCALAPPDATA%\Programs\SumikeshiStudio; all users: C:\Program Files\SumikeshiStudio):
python\            Python 3.14, the app itself (Lib\site-packages\sumikeshi_studio), and the libraries
uninstall.bat      Uninstalls the app (see "Uninstalling")
start.bat          Starts the app
sumikeshi-cli.bat  Exports from the command line without the screen (see "Command-line entry")
scripts\           The PowerShell scripts that uninstall.bat runs (uninstall.ps1 and the shared common.ps1), and
                   find_powershell.bat, which finds PowerShell (do not run any of them directly)
In both:
README-ja.txt      The Japanese version of this document
README-en.txt      This document
USAGE-ja.txt       The Japanese version of the user guide
USAGE-en.txt       The user guide
version.txt        Records of this package, such as the version, build date, public source location (Source),
                   and the versions of Python and PDFium
licenses\          The full texts of the licenses, and the list of the licenses of the components (index.txt)
The list of Python and the libraries, with their versions, licenses, and the locations of the full texts, is in
licenses\index.txt.
Copyright (C) 2026 Hideki Ohmura
Sumikeshi Studio itself is distributed under the GNU Affero General Public License 3.0 only (AGPL-3.0-only), with an
additional permission under section 7 of the AGPL 3.0. The full text and the additional permission are in
licenses\sumikeshi-studio\.
This app comes with no warranty. To the extent permitted by applicable law, the author provides no warranty for this
app and is not liable for any damages arising from the use of this app (sections 15 and 16 of the AGPL 3.0).
The source code of the app for this package is in the public repository
(https://github.com/hohm-sdx/sumikeshi-studio), at the tag of the same version as this package ("v" followed by the
version; see the Source line of version.txt).
The app uses Qt for Python (PySide6 and shiboken6 6.12.0) for its user interface under the GNU Lesser General Public
License 3.0 (LGPL 3.0). The LGPL 3.0 adds permissions to the GNU General Public License 3.0 (GPL 3.0) and requires that
the full text of the GPL 3.0 is also provided. The full text of the LGPL 3.0 is in licenses\LGPL-3.0.txt, and the full
text of the GPL 3.0 is in licenses\GPL-3.0.txt.
GEOS 3.14.1, included in shapely (a library used by the text recognition component), is used under the GNU Lesser
General Public License 2.1 (its license text is in the shapely entry under licenses\).
The source code of Qt (PySide6, shiboken6, and qtbase of Qt) and GEOS is in the item for the same version as this
package on the Releases page of the public repository (https://github.com/hohm-sdx/sumikeshi-studio/releases).
This package contains the DLLs of the Microsoft Visual C++ Runtime. Their terms are in
licenses\Microsoft-Visual-C++-Runtime.txt (the English text and a Japanese translation; the English text prevails). By
using this package, you agree to those terms.
Portions of this software are based in part on the work of the FreeType Team (FreeType 2.14.3, included in PDFium, the
component that renders PDFs as images, in Pillow, the library that handles images, and in Qt, the user interface
component).
Portions of this software are copyright © 1996-2026 The FreeType Project (www.freetype.org). All rights reserved.
