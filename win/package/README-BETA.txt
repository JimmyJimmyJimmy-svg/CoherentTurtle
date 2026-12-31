COHERENT TURTLE FOR WINDOWS - TEST BUILD (BETA)
Version 0.2.5-win-test.4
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
- Turtle is installed for you only. One optional step at install asks for administrator permission: it lets
  Turtle run tasks without internet (see TASKS WITHOUT INTERNET below). Everything else needs no administrator
  rights.
- Free disk space for the AI model Turtle downloads during setup (10 to 30 GB, depending on the model).
- Your own PC, not a work or school PC managed by an organisation: such PCs can set rules that Turtle's step for
  tasks without internet cannot see, so it could look in place while it does not work.


INSTALL
-------
1. Right-click the zip file > Extract All > Extract.
2. In the extracted folder, double-click "Install Coherent Turtle".
3. This build is not signed yet, so Windows warns you:
   - "Windows protected your PC": click "More info", then "Run anyway".
   - "Open File - Security Warning": click "Run".
4. A black window shows what the installer does. It copies Turtle to your user folder
   (AppData\Local\Programs\Coherent Turtle) and adds "Coherent Turtle" to the Start menu.
   Turtle cannot run from Downloads, Desktop or Documents, because those folders are closed to Turtle's tasks.
5. It then asks once: "Allow tasks without internet now?". Type y and press Enter to allow it; Windows asks for
   administrator permission (on a standard account, an administrator types their password). Press Enter alone for
   "not now". See TASKS WITHOUT INTERNET below. Then Turtle starts.
6. Keep the extracted folder if you may want to allow tasks without internet later (the installer runs from
   there). Otherwise you can delete the zip and the extracted folder.

If Smart App Control is On (Windows Security > App & browser control > Smart App Control), Windows blocks unsigned
programs completely and there is no "Run anyway". This build will not run on that PC until we sign it. Please do not
turn Smart App Control off just for this test: tell us instead. Signed builds come before the public release.


WHAT TO KNOW ABOUT SAFETY ON WINDOWS
------------------------------------
Turtle runs each task closed off: a task can change only its own folder and the folders you add, and cannot read your
Documents, Desktop, Downloads, browsers, mail, the passwords Windows saves for you, or Turtle's own keys. On Windows
this test build has these limits, which we tell you about plainly rather than hide. Turtle shows them in Settings >
Safety, under "What tasks can reach on Windows" (only the lines that apply to your PC).

- Tasks can read your Windows user settings, as tasks on a Mac can read your shell settings: your environment
  variables (also keys set with setx), the lists of files and folders you opened recently, and settings other
  programs keep there, which for a few programs include saved passwords.
  Do not keep secret keys in environment variables while you test.
- Tasks that must run with their internet off (a helper in safe mode, or work in your own browser) run as a
  separate hidden Windows account, "Coherent Turtle tasks", that cannot reach the internet or your local network
  and cannot open the files in your user folder; Turtle lets it into your turtle's folder and the folders you add.
  Like any Windows user, it can still read what is open to every user of this PC (for example other drives,
  C:\Users\Public and USB sticks).
  Such a task can still look up web addresses by name, because Windows does those lookups for it, which a task
  could misuse to send a little information out.
  If you did not allow tasks without internet at install, these tasks are refused on this PC instead: they do not
  run, rather than run with the internet on.
- Checks of code from turtles you do not know are refused on Windows in this beta: Windows cannot yet keep that code
  away from your user settings, so it does not run.
- A file moved into a private folder, such as Documents, keeps the access it had before, so tasks may still read it.
- A file with access settings of its own, set by another program, can still be read by a task that knows its exact
  path if it is in Documents, Desktop, Downloads, Pictures, Music, Videos, OneDrive or another folder Windows makes
  for you, in your app data folder (AppData\Local), or in a folder another turtle on this PC uses.
- If Windows keeps your Documents, Desktop or app data on a network drive (some work and school PCs do), tasks can
  read and change them there, because the network drive does not see Turtle's limits.
  Please do not test on such a PC.
- USB sticks and memory cards formatted FAT or exFAT cannot hold access rules, so tasks can write to them.
- A task can connect to some other programs running on this PC that accept connections from anyone on it.
- Other tasks can reach the internet and this PC's network.


TASKS WITHOUT INTERNET (NEW IN THIS BUILD)
-----------------------------------------
Some tasks must run with their internet off: a helper in safe mode after it read something another turtle sent,
and work in your own browser (so a task cannot send what it reads in your signed-in pages over the internet; see
the name-lookup limit above). On a Mac,
Turtle does this without asking. On Windows it needs one step with administrator rights, which the installer offers
once:
- Turtle makes a hidden Windows account used only for those tasks ("Coherent Turtle tasks", user name
  CoherentTurtleTasks). It is not on the sign-in screen; to see it, open Command Prompt and type: net user
  (Windows Pro also lists it in Computer Management > Local Users and Groups). Its password is random and kept in
  your Windows Credential Manager; nobody signs in with it. When the first such task runs, Windows makes a profile
  folder for it, C:\Users\CoherentTurtleTasks.
- Turtle adds one Windows Firewall rule, "Coherent Turtle: tasks without internet", that blocks that account's
  internet. Turtle's own services on this PC (the model, your browser's link to Turtle) stay reachable.
- Keep Windows Firewall on: if it is off, Turtle refuses these tasks and says so in Settings. Some antivirus
  programs turn Windows Firewall off and use their own; on such a PC these tasks stay refused.
- Without this step, these tasks are refused on this PC, and "Use your own browser" cannot be switched on.
  To allow it later, run "Install Coherent Turtle" again from the extracted folder: answer y to replace Turtle
  (this stops Turtle and any task it is running), then y to allow tasks without internet.
- One account serves everyone on this PC: if a second Windows user installs Turtle and allows this too, it is the
  same account, and uninstalling for one user (and removing the account) turns these tasks off for the other.
- Uninstall asks whether to remove the account and the rule (one more administrator prompt). If you keep them,
  they stay and are unused.


YOUR OWN BROWSER (NEW IN THIS BUILD)
------------------------------------
Turtle can work in your Chrome or Edge, with your logins, through the Turtle extension: only in its own "Turtle"
tab group, asking before each new site, and again before paying, sending, posting, deleting, changing account
settings or filling passwords. For a batch job (for example one email per row of a list) you can approve the whole
batch once. It needs tasks without internet (above) and a model on this PC.
To set it up: Settings > Use your own browser > switch it on, then follow the steps shown there (install the
helper, turn on Developer mode on your browser's extensions page, Load unpacked with the folder Turtle shows).
Stop (in the Turtle window, or the bar your browser shows) ends it at once.


NOT IN THIS BUILD
-----------------
These come in later Windows test builds; their buttons say so:
- saving a copy for another PC, moving your turtle, and bringing a turtle from another PC (Mac or PC); snapshots
  on this PC work
- Start Fresh
- pictures made by Turtle
- choosing a model file yourself, models other apps keep, online AI models, and a different model for each step
- the lists of what your turtle can do, the apps it built, and projects
- automatic updates (to update now, install the next test build over this one: your tasks and settings stay)


CONNECTING YOUR TURTLES (NEW IN THIS BUILD)
------------------------------------------
The Mesh button under the turtle's name connects your turtle with turtles of people you choose, on a Mac or a PC,
with a one-time code (New Connection... > Invite on one side, Join on the other). Connected turtles can ping, send
short messages (Message...) and share finished work (Share on a card in Artifacts). A shared item appears under
Artifacts > Shared with me; on this PC it comes in only after you press Accept, as a copy with hidden details
removed. Turtle does not run it, and programs and scripts are refused. Your PC connects to the other turtle
directly where it can, otherwise through the turtle relay; the other side can see your internet address.
Not in this build on Windows: projects with other turtles, your own relay, hiding your internet address (relay
only), linking through a shared folder, and notices for new messages (the number on the Mesh button shows them).


MACHINE REPORT
--------------
The report tells us your Windows version, graphics card, memory and processor, which engine Turtle picked, and
whether Turtle's task protection works on your account. It does not measure speed yet: how fast the model runs on
your PC is something you write down yourself (checklist step E3). It should hold no user name, no computer name, no
file names and no serial numbers. Read it before you send it, and remove anything personal you see.
- Make it right after installing, before setup (once Turtle runs, its protection check does not run).
- Start menu > Coherent Turtle > "Make machine report" (click once). It takes up to a few minutes, then saves
  "Coherent Turtle machine report.txt" on your Desktop and opens it in Notepad.
Send the file back the way the checklist says.


UNINSTALL
---------
Start menu > Coherent Turtle > "Uninstall Coherent Turtle" (or type %LOCALAPPDATA%\Programs\Coherent Turtle in the
File Explorer address bar, press Enter and double-click "Uninstall Coherent Turtle" there). It stops Turtle and
removes the app, its start at sign-in and the access settings it put on your folders. The keys of your snapshots
stay while your Turtle folder stays (without them the snapshots could not be opened again). It asks before
it deletes the downloaded AI models, and it never deletes your Turtle folder (your tasks and their results) unless
you type DELETE when asked (then the snapshot keys go too). If Uninstall cannot undo everything, it stops,
keeps the app and tells you to restart the PC and run it again. Your Turtle folder is the folder "Turtle" in your user folder
(C:\Users\<your name>\Turtle, or Turtle-2 if that name was taken); Settings > "Where things are" shows it.


OPEN SOURCE
-----------
Turtle includes other open-source programs, each listed with its licence in kit\THIRD_PARTY.md inside the install
folder. Git for Windows and BusyBox are included as separate programs under the GPL-2.0; their source code is offered
on request for three years, as that file says. To ask for it, write to the person who sent you this build.
