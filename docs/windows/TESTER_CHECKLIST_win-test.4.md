COHERENT TURTLE FOR WINDOWS - TESTER CHECKLIST (test build 0.2.5-win-test.4)
=============================================================================

Thank you for testing. Your PC is the first real Windows PC Turtle runs on: what you write down tells us how well
Turtle works on PCs like yours. Plan about 2.5 hours, most of it waiting while Turtle downloads a model or works.

How to use this list: do the steps in order. Each step says what to DO, what you should SEE, and what to WRITE DOWN.
If something looks different from what it says, that is useful too: write down what you saw (a screenshot is always
welcome: press Windows + Shift + S), then carry on with the next step if you can.

Keep a text file or a sheet of paper for your notes, numbered like the steps.

Please read README-BETA.txt first: this is a beta, and it lists what this build cannot do yet.


A. ABOUT YOUR PC (once, 10 minutes)
-----------------------------------
These are the questions we ask every tester. Write the answers down as step A1 to A9.

A1. Windows edition and version: Settings > System > About, under "Windows specifications": for example
    "Windows 11 Pro, 24H2, OS build 26100.2605".
A2. Graphics card, exactly: Settings > System > About > Device specifications does not show it; open Task Manager
    (Ctrl + Shift + Esc) > Performance > GPU, the name at the top right (for example "NVIDIA GeForce RTX 4060 Ti"),
    and the "Dedicated GPU memory" shown under the graphs (for example 16.0 GB).
    If there are two GPUs (GPU 0 and GPU 1), write down both: your PC also has built-in graphics.
A3. Graphics driver version: in Task Manager > Performance > GPU, "Driver version" (also shown in NVIDIA App, AMD
    Software or Intel Arc Control).
A4. Memory and processor: Settings > System > About: "Installed RAM" and "Processor".
A5. Free disk space on C: File Explorer > This PC, under "Local Disk (C:)". Turtle's models need 10 to 30 GB.
A6. Smart App Control: Windows Security > App & browser control > Smart App Control settings: On, Off or
    Evaluation. If it is On, this test build cannot run on this PC: stop here and tell us (please do not turn it off
    just for this test).
A7. Is your Windows account an administrator? Settings > Accounts > Your info: "Administrator" or "Standard user".
A8. Do you have a Mac with Coherent Turtle 0.2.4 or newer (or a second PC with this build)? Then you can also do section H,
    connecting the two turtles. (Optional.)
A9. Is Google Chrome or Microsoft Edge on this PC, and which version (Chrome: ... menu > Help > About Google Chrome;
    Edge: ... menu > Help and feedback > About Microsoft Edge)? Section G uses it.


B. INSTALL (10 minutes)
-----------------------
B1. DO: right-click the zip file > Extract All > Extract. Open the extracted folder.
    SEE: "Install Coherent Turtle", "README-BETA", "TESTER_CHECKLIST" and a folder "Coherent Turtle" (Windows may
    show the names with ".txt" or ".cmd" at the end; both are fine).
    WRITE DOWN: anything Windows said while extracting.

B2. DO: double-click "Install Coherent Turtle".
    SEE: Windows warns you because the build is not signed yet. For "Windows protected your PC", click "More info",
    then "Run anyway". For "Open File - Security Warning", click "Run".
    WRITE DOWN: which warning(s) you saw, and if anything blocked it with no way to continue.

B3. SEE: a black window that copies Turtle. Then it explains tasks without internet and asks "Allow tasks without
    internet now?".
    DO: type y and press Enter. Windows asks for administrator permission ("Do you want to allow this app to make
    changes to your device?"): click Yes (on a standard account, an administrator types their password).
    SEE: "Tasks without internet are allowed.", then "Done". The Turtle window opens on its own.
    WRITE DOWN: how long it took, what the administrator window said, and the last lines of the black window if it
    says something went wrong (a screenshot is easiest). Press a key to close it.
    If no administrator can approve it: press Enter instead of y, write that down, and skip section G (your own
    browser needs this step). Your Safety section (F2) then says such tasks are refused on this PC.
B3b. DO (optional, to see what the step made): Start menu > type "cmd" > open Command Prompt > type: net user
    and press Enter. SEE: "CoherentTurtleTasks" in the list. WRITE DOWN: whether you saw it.

B4. DO: open the Start menu > All apps > "Coherent Turtle" folder.
    SEE: "Coherent Turtle", "Make machine report", "Uninstall Coherent Turtle", "Read me (beta)".
B5. DO: now, before setup, do section D (the machine report). Leave the Turtle window as it is meanwhile.


C. SETUP (20 to 60 minutes, mostly the download)
------------------------------------------------
C1. SEE: the Welcome page in the Turtle window. Before anything is downloaded, Turtle checks your PC; the box
    "This PC: ..." gives the verdict with its reason. In this build most Windows PCs say "Not yet tested": that is
    expected, your PC is how we test them. A PC with little memory and no graphics card Turtle can use says "Will not
    give good results". If it says "Fix this first", it names a driver to install: install it, click Check Again, and
    write that down too.
    WRITE DOWN: the verdict, word for word, and what it says about your graphics card and memory. Then click
    Continue (or "Continue Anyway").

C2. DO: look at the model under "Recommended for this PC" and click "Download and Use" (or click "Show Other Models
    That Fit This PC" and pick another).
    WRITE DOWN: which model it suggested, which one you chose, and its download size.

C3. DO: let the download and the first start of the model finish.
    SEE: progress with a percentage, never a spinner with no information for minutes.
    WRITE DOWN: how long the download took, how long "loading the model" took, and any step that looked stuck
    (with a screenshot).

C4. SEE: "Almost done": you may give your turtle a name, and choose whether it starts when you sign in (leave that
    on for step F3). Click Finish. Then "<name> is ready": click "Open <name>". A small turtle sits in the taskbar
    near the clock (click ^ if you do not see it; Windows puts new icons there).
    WRITE DOWN: anything confusing in setup, in your own words.


D. THE MACHINE REPORT (5 minutes; right after B4, BEFORE setup)
---------------------------------------------------------------
D1. DO: Start menu > All apps > Coherent Turtle > "Make machine report". Click it once only. A black window says
    "Making the machine report"; wait (up to a few minutes). Do it before setup: once Turtle is set up it keeps
    running, and the protection check then does not run (it says "not checked"), so that it never changes folders
    while a task may be running.
    SEE: Notepad opens "Coherent Turtle machine report.txt" (also saved on your Desktop). It starts with the verdict
    for your PC and ends with "Task confinement on this PC": the check that Turtle's task protection works on your
    account. Press a key to close the black window.
D2. DO: read it. It should hold no user name, no computer name, no file names and no serial numbers. If you see
    anything personal, tell us and do not send it.
    WRITE DOWN: the line "Task confinement on this PC": PASSED or FAILED, and any line marked FAIL. (The report has
    no speed numbers yet: you write down the speed yourself in step E3.)
D3. DO: keep the file; you send it at the end (step I).


E. FIRST REAL TASKS (30 to 60 minutes, mostly waiting)
------------------------------------------------------
E1. DO: send Turtle this task: "Say hello and tell me which model you are."
    SEE: it is answered within a few minutes.
    WRITE DOWN: how long until the answer, and the answer.

E2. DO: send: "Make a text file called groceries.txt with five things for a pancake breakfast."
    SEE: the task finishes; the file appears under the task in Turtle (Files / Artifacts) and opens.
    WRITE DOWN: how long it took, and whether the file is right.

E3. DO: while a task runs, click Watch.
    SEE: what Turtle is doing now: loading, reading, writing, with how fast it writes (words or tokens a second).
    WRITE DOWN: the "tokens a second" (or similar) number you see while it writes.

E4. DO: send a small real task of your own, something you would actually use (for example "Make a one-page
    website about my favourite recipe" or "Sort the lines of this list ..."). Let it finish.
    WRITE DOWN: the task, how long it took, and whether the result was good: good / usable with fixes / poor.

E5. DO: on a running task click "Stop Task". Then click Pause at the bottom of the window, and Resume.
    SEE: each does what it says within a few seconds.
    WRITE DOWN: anything that did not.


F. A FEW CHECKS (10 minutes)
----------------------------
F1. DO: open Settings (the "..." More button at the bottom of the window > Settings...) and look through every
    section. Buttons for things this build does not have (saving a copy for another PC, pictures, updates, Start
    Fresh, choosing a model file, online models) must say they come in a later test build, or why they are refused
    on Windows, not do nothing.
    WRITE DOWN: any button that did nothing, or any wording you did not understand.
F2. DO: open More > Settings... and scroll to the "Safety" section. SEE: under "What tasks can reach on Windows", the same
    sentences as in README-BETA, among them: "Tasks can read your Windows user settings, as tasks on a Mac can read
    your shell settings: your environment variables (also keys set with setx), the lists of files and folders you
    opened recently, and settings other programs keep there, which for a few programs include saved passwords."
    Because you allowed tasks without internet in B3, it also says that such tasks "run as a separate hidden Windows
    account" and that they "can still look up web addresses by name".
    WRITE DOWN: whether each sentence was clear to you.
F3. DO: if "Start <name> when I sign in" is on (Settings > Background), restart the PC. SEE: the turtle is back near
    the clock after you sign in. WRITE DOWN: whether it came back.
F4. DO (optional, at the very end, after sections G and H, only if you do not want to keep Turtle):
    Start menu > Coherent Turtle >
    "Uninstall Coherent Turtle". SEE: it asks before removing anything, asks before deleting the downloaded models,
    and never deletes your Turtle folder unless you type DELETE. It also asks whether to remove the hidden tasks
    account and its firewall rule (y, then Windows asks for administrator permission once more).
    WRITE DOWN: anything left behind (Start menu entry,
    the turtle near the clock, the folder Coherent Turtle in %LOCALAPPDATA%\Programs). To check the folder: type
    %LOCALAPPDATA%\Programs in the File Explorer address bar and press Enter.
    If Uninstall says it could not undo everything and asks you to restart and run it again, do that once. If it
    says the same after the restart, stop and send us the text of that window (Turtle stays installed meanwhile).


G. YOUR OWN BROWSER (30 minutes; needs Chrome or Edge, and B3 answered y)
-------------------------------------------------------------------------
Use test sites only (the ones below): this is a beta. Do not let Turtle into your bank, shop or mail while testing.

G1. DO: More > Settings... > "Use your own browser": switch it on.
    SEE: the switch turns on and the steps to connect your browser appear. If the switch is greyed out and a line
    starting "Refused on this PC" (or one about Windows Firewall) shows under it, the step in B3 is not in place:
    write down both lines word for word, and skip to section H.
G2. DO: click "Install the Helper". Then follow steps 2 and 3 shown there: click "Open Chrome's extensions page" (or
    "Open Edge's"), turn on Developer mode, click "Load unpacked", and choose the Turtle extension folder ("Copy the
    Folder's Path" in Settings, then paste it into the folder window's address bar, press Enter, and click "Select
    Folder").
    SEE: within a few seconds Settings says "Your browser is connected."
    WRITE DOWN: which browser, how long it took, and any step that was unclear.
G3. DO: send Turtle: "Open https://example.com in my browser and tell me the page's title."
    SEE: the Turtle window asks "... wants to open example.com in your browser" with Allow once / Always for this
    site / Never for this site. Click "Allow once". A "Turtle" tab group opens in your browser, and the answer says
    the title ("Example Domain").
    WRITE DOWN: how long it took, and whether anything opened outside the Turtle tab group.
G4. DO: while Turtle works in your browser (send the G3 task again if it already finished), click "Stop" on the line
    "... is using your browser" in the Turtle window. SEE: Turtle stops within a few seconds and its tabs close; the
    window says you pressed Stop. Click Resume.
G5. DO: Settings > Safety: under "In safe mode", look for the helper that read the page (reading a web page puts it
    in safe mode). SEE: it is listed, and no line says it "starts no tasks". Send a new small task (for example "Make
    a text file called notes.txt with the word hello") and SEE it run while the helper is in safe mode.
    WRITE DOWN: whether it ran.
G6. DO (optional, the batch approval): make a file list.csv in your Turtle folder with three lines:
    "https://example.com", "https://example.org", "https://example.net" (in Notepad: File > Save as, "Save as type":
    All files, file name list.csv, in your Turtle folder; Settings > "Where things are" shows where that is). Send: "In my browser, open each address in
    list.csv one after another and write each page's title into titles.txt. Treat it as one batch job."
    SEE: Turtle asks once to approve the batch ("Approve the whole batch", with what it covers and for how long), or
    asks about each new site. Approve; SEE titles.txt with three titles.
    WRITE DOWN: which questions you were asked, and whether titles.txt is right.


H. CONNECT WITH A MAC (optional, 20 minutes; needs a Mac with Coherent Turtle 0.2.4 or newer, or a second PC with this build)
---------------------------------------------------------------------------------------------------------------------
Both turtles need their model set up (section C). Write down how long each step took and anything that looked odd.

H1. DO (on the PC): click the Mesh button under the turtle's name (it says "Mesh off" at first) > "New
    Connection...". If Turtle asks first, read what connecting means and press "Turn On". Then click "Join".
H2. DO (on the Mac): in the Turtle window, the mesh menu > "New Connection..." (agree first if the Mac asks) >
    "Invite". SEE: a code such as "472-amber-falcon" (it works once, for 10 minutes). Type it into the PC's Code
    box (or send it to yourself) and press "Connect" on the PC.
    SEE: after a short while the Mac turtle is listed under Mesh on the PC, and the PC turtle on the Mac.
    WRITE DOWN: how long it took from Connect until both showed each other.
H3. DO (on the PC): Mesh > next to the Mac turtle, "Ping". Close the Mesh panel, wait a few seconds and open it again.
    SEE: hovering over the Mac turtle's line (or its "..." menu) says "Last answered" with the time.
H4. DO (on the PC): Mesh > next to the Mac turtle, "Message...". Type a short message and press Send.
    On the Mac, the mesh button in the Turtle window shows "1 new": its menu > "Message... (1 new)" next to the PC
    turtle opens the message; answer it there. SEE: on the PC, the Mesh button shows a number for the new
    message; open Message... to read it.
H5. DO (on the PC): Artifacts > a finished file (for example groceries.txt) > "Share" > choose the Mac turtle >
    read what will be removed from the copy > Send. SEE (on the Mac): Artifacts > "Shared with me" shows it.
H6. DO (on the Mac): share a file to the PC the same way. SEE (on the PC): Artifacts > the menu > "Shared with me"
    shows it with Accept and Decline (on a PC a shared item waits for you). Press Accept; SEE it arrive.
    WRITE DOWN: whether each step worked, how long it took, and what any message said.


I. NEW IN THIS BUILD (15 minutes; after E)
------------------------------------------
I1. DO: Turtle window > Results > on a finished task, click "What happened". SEE: what it was asked, the steps, how
    it ended and why. Press "Copy details" and paste into Notepad: SEE a short account of the task.
I2. DO: in the same view, press "Save logs for support". SEE: File Explorer opens with a zip selected in Downloads
    (or, if Windows refused Downloads, in your Turtle folder's "Support logs"; the view names the folder).
    WRITE DOWN: where it went. Open the zip: no key or password of yours should be in it.
I3. DO: ask Turtle in your own words for something that changes a file, for example "make a file notes.txt with
    three ideas for dinner". SEE: no approval card first (what you ask for is your yes). A task that ends while it
    waits for your answer says "Waiting for your yes", never a tick. A task that changed nothing says "Did not
    finish" and why.
I4. With your own browser on (section G): ask "find the opening hours of the nearest library on the web". SEE: no
    card for each site it reads. It should still ask before sending, posting, paying or deleting anything.
I5. Only if your PC is short of memory (8 GB): during a long task, open many browser tabs. SEE: if Windows runs low
    on memory, the task stops with "Windows reported critically low memory" and the model restarts smaller, instead
    of the PC freezing. WRITE DOWN: whether the PC froze at any time.


J. SEND IT BACK
---------------
Send us, in one message (email or chat, the way you got this build):
1. Your notes for A1-A9 and every step above.
2. The machine report file ("Coherent Turtle machine report.txt" from your Desktop).
3. Screenshots of anything that went wrong.
4. The zip from I2 ("Save logs for support"), if a task went wrong.
5. If Turtle crashed: the file AppData\Local\Coherent Turtle\logs\crash.log in your user folder, if it exists
   (type %LOCALAPPDATA%\Coherent Turtle\logs in the File Explorer address bar to find it). It may show your
   user name inside folder paths; read it first and remove anything you do not want to send.

Thank you!
