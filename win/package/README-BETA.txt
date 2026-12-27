COHERENT TURTLE FOR WINDOWS - TEST BUILD (BETA)
===============================================

This is an early test build. It is a beta: it is not guaranteed to be stable, and things may break. Please use it on
a PC where that is fine, and tell us what you see. The tester checklist (TESTER_CHECKLIST.txt) says what to try and
what to send back.


WHAT YOU NEED
-------------
- Windows 11, version 24H2 or newer. Older Windows is refused with a message.
  (Check: Settings > System > About > Windows specifications.)
- A PC with an x64 processor (Intel or AMD). PCs with an ARM processor (for example Snapdragon laptops) are not
  supported: the installer and setup say so plainly. Windows can run this build there in emulation, but it will not
  give good results.
- No administrator rights are needed. Turtle is installed for you only.
- Free disk space for the AI model Turtle downloads during setup (10 to 30 GB, depending on the model).


INSTALL
-------
1. Right-click the zip file > Extract All > Extract.
2. In the extracted folder, double-click "Install Coherent Turtle".
3. This build is not signed yet, so Windows warns you:
   - "Windows protected your PC": click "More info", then "Run anyway".
   - "Open File - Security Warning": click "Run".
4. A black window shows what the installer does. It copies Turtle to your user folder
   (AppData\Local\Programs\Coherent Turtle), adds "Coherent Turtle" to the Start menu and starts it.
   Turtle cannot run from Downloads, Desktop or Documents, because those folders are closed to Turtle's tasks.
5. You can delete the zip and the extracted folder afterwards.

If Smart App Control is On (Windows Security > App & browser control > Smart App Control), Windows blocks unsigned
programs completely and there is no "Run anyway". This build will not run on that PC until we sign it. Please do not
turn Smart App Control off just for this test: tell us instead. Signed builds come before the public release.


WHAT TO KNOW ABOUT SAFETY ON WINDOWS
------------------------------------
Turtle runs each task closed off: a task can change only its own folder and the folders you add, and cannot read your
Documents, Desktop, Downloads, browsers, mail, saved passwords or Turtle's own keys. On Windows this test build has
these limits, which we will tell you about plainly rather than hide:

- Tasks can read your environment variables, including keys you saved with "setx", and Windows' list of your recent
  documents (the same as tasks can read your shell settings on a Mac). Do not keep secret keys in environment
  variables while you test.
- A task's internet access is not switched off. So anything that needs a task to run offline is refused in this
  build, with a message: safe mode after Turtle reads items it received, your own browser, and checks of code from
  strangers. The next working build adds one administrator prompt at install that makes this possible.
- USB sticks and other drives formatted as FAT or exFAT have no access protection, so tasks can write to them.
- A file you move (not copy) into a protected folder such as Documents keeps the access it had before.
- Files inside your Documents, Pictures, Music, Downloads or Desktop folders (and the other folders Windows makes
  for you) that have their own special access settings can be read by a task that knows their exact path.


NOT IN THIS BUILD
-----------------
These come in later test builds; their buttons say so:
- connecting your turtles together (the mesh) and sharing between them
- backups, and moving Turtle between a Mac and this PC
- your own browser for tasks
- pictures made by Turtle
- automatic updates (install the next test build over this one: your tasks and settings stay)


MACHINE REPORT
--------------
The report tells us your graphics card, memory, processor and how fast the AI model runs on your PC, plus a check
that Turtle's task protection works on your account. It holds no user name, no computer name, no file names and no
serial numbers. Read it before you send it.
- In Turtle: Settings > About this PC > Make report, or
- Start menu > Coherent Turtle > "Make machine report". It saves "Coherent Turtle machine report.txt" on your
  Desktop and opens it in Notepad.
Send the file back the way the checklist says.


UNINSTALL
---------
Start menu > Coherent Turtle > "Uninstall Coherent Turtle" (or double-click "Uninstall Coherent Turtle" in
AppData\Local\Programs\Coherent Turtle). It stops Turtle and removes the app, its start at sign-in, its saved keys and
the access settings it put on your folders. It asks before it deletes the downloaded AI models, and it never deletes
your Turtle folder (your tasks and their results) unless you type DELETE when asked.


OPEN SOURCE
-----------
Turtle includes other open-source programs, each listed with its licence in kit\THIRD_PARTY.md inside the install
folder. Git for Windows and BusyBox are included as separate programs under the GPL-2.0; their source code is offered
on request for three years, as that file says.
