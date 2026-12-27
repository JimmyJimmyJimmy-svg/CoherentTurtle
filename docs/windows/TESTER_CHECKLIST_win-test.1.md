COHERENT TURTLE FOR WINDOWS - TESTER CHECKLIST (test build win-test.1)
=====================================================================

Thank you for testing. Your PC is the first real Windows PC Turtle runs on: what you write down tells us how well
Turtle works on PCs like yours. Plan about 2 hours, most of it waiting while Turtle downloads a model or works.

How to use this list: do the steps in order. Each step says what to DO, what you should SEE, and what to WRITE DOWN.
If something looks different from what it says, that is useful too: write down what you saw (a screenshot is always
welcome: press Windows + Shift + S), then carry on with the next step if you can.

Keep a text file or a sheet of paper for your notes, numbered like the steps.

Please read README-BETA.txt first: this is a beta, and it lists what this build cannot do yet.


A. ABOUT YOUR PC (once, 10 minutes)
-----------------------------------
These are the 8 questions we ask every tester. Write the answers down as step A1 to A8.

A1. Windows edition and version: Settings > System > About, under "Windows specifications": for example
    "Windows 11 Pro, 24H2, OS build 26100.2605".
A2. Graphics card, exactly: Settings > System > About > Device specifications does not show it; open Task Manager
    (Ctrl + Shift + Esc) > Performance > GPU, the name at the top right (for example "NVIDIA GeForce RTX 4060 Ti").
    If there are two GPUs (GPU 0 and GPU 1), write down both: your PC also has built-in graphics.
A3. Graphics driver version: in Task Manager > Performance > GPU, "Driver version" (also shown in NVIDIA App, AMD
    Software or Intel Arc Control).
A4. Memory and processor: Settings > System > About: "Installed RAM" and "Processor".
A5. Free disk space on C: File Explorer > This PC, under "Local Disk (C:)". Turtle's models need 10 to 30 GB.
A6. Smart App Control: Windows Security > App & browser control > Smart App Control settings: On, Off or
    Evaluation. If it is On, this test build cannot run on this PC: stop here and tell us (please do not turn it off
    just for this test).
A7. Is your Windows account an administrator? Settings > Accounts > Your info: "Administrator" or "Standard user".
A8. Do you have a Mac, or another PC with Turtle, to try connecting turtles later? (Optional; not in this build.)


B. INSTALL (10 minutes)
-----------------------
B1. DO: right-click the zip file > Extract All > Extract. Open the extracted folder.
    SEE: "Install Coherent Turtle", "README-BETA.txt", "TESTER_CHECKLIST.txt" and a folder "Coherent Turtle".
    WRITE DOWN: anything Windows said while extracting.

B2. DO: double-click "Install Coherent Turtle".
    SEE: Windows warns you because the build is not signed yet. For "Windows protected your PC", click "More info",
    then "Run anyway". For "Open File - Security Warning", click "Run".
    WRITE DOWN: which warning(s) you saw, and if anything blocked it with no way to continue.

B3. SEE: a black window that copies Turtle and ends with "Done". The Turtle window opens on its own.
    WRITE DOWN: how long it took, and the last lines of the black window if it says something went wrong
    (a screenshot is easiest). Press a key to close it.

B4. DO: open the Start menu > All apps > "Coherent Turtle" folder.
    SEE: "Coherent Turtle", "Make machine report", "Uninstall Coherent Turtle", "Read me (beta)".


C. SETUP (20 to 60 minutes, mostly the download)
------------------------------------------------
C1. DO: in the Turtle window, start setup.
    SEE: before anything is downloaded, Turtle checks your PC and gives an honest verdict, one of: works well /
    works, but slowly / will not give good results, with the reason. Most PC types say "not yet tested": that is
    expected, your PC is how we test them.
    WRITE DOWN: the verdict, word for word, and what it says about your graphics card and memory.

C2. DO: look at the model Turtle suggests for your PC, and choose it (or another if you prefer).
    WRITE DOWN: which model it suggested and which one you chose, and its size.

C3. DO: let the download and the first start of the model finish.
    SEE: progress with a percentage, never a spinner with no information for minutes.
    WRITE DOWN: how long the download took, how long "loading the model" took, and any step that looked stuck
    (with a screenshot).

C4. SEE: setup ends, the window shows Turtle is ready. A small turtle sits near the clock (click ^ if you do not
    see it; Windows sometimes hides new icons there).
    WRITE DOWN: anything confusing in setup, in your own words.


D. THE MACHINE REPORT (5 minutes)
---------------------------------
D1. DO: in Turtle: Settings > About this PC > Make report. (If that is not there, or the app does not start:
    Start menu > Coherent Turtle > "Make machine report".)
    SEE: a report in plain words. It ends with the check that Turtle's task protection works on your account.
    The Start menu way saves "Coherent Turtle machine report.txt" on your Desktop and opens it in Notepad.
D2. DO: read it. It must hold no user name, no computer name, no file names and no serial numbers. If you see
    anything personal, tell us and do not send it.
    WRITE DOWN: the protection check's result (passed / failed) and the speed numbers if it shows them.
D3. DO: keep the file; you send it at the end (step G).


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

E5. DO: click Stop on a running task, and Pause and Resume in Turtle.
    SEE: each does what it says within a few seconds.
    WRITE DOWN: anything that did not.


F. A FEW CHECKS (10 minutes)
----------------------------
F1. DO: Settings: look through every section. Buttons for things this build does not have (connecting turtles,
    backups, your own browser, pictures, updates) must say they come in a later test build, not do nothing.
    WRITE DOWN: any button that did nothing, or any wording you did not understand.
F2. DO: open Safety. SEE: a plain sentence that tasks on Windows can read environment variables and your recent
    documents list. WRITE DOWN: whether it was clear to you.
F3. DO: restart the PC (if "Start at sign-in" is on in Settings). SEE: the turtle is back near the clock after you
    sign in. WRITE DOWN: whether it came back.
F4. DO (optional, at the very end, only if you do not want to keep Turtle): Start menu > Coherent Turtle >
    "Uninstall Coherent Turtle". SEE: it asks before removing anything, asks before deleting the downloaded models,
    and never deletes your Turtle folder unless you type DELETE. WRITE DOWN: anything left behind (Start menu entry,
    the turtle near the clock, the folder AppData\Local\Programs\Coherent Turtle).


G. SEND IT BACK
---------------
Send us, in one message (email or chat, the way you got this build):
1. Your notes for A1-A8 and every step above.
2. The machine report file ("Coherent Turtle machine report.txt" from your Desktop, or the text from Settings >
   About this PC).
3. Screenshots of anything that went wrong.
4. If Turtle crashed: the file AppData\Local\Coherent Turtle\logs\crash.log in your user folder, if it exists
   (type %LOCALAPPDATA%\Coherent Turtle\logs in the File Explorer address bar to find it). It may show your
   user name inside folder paths; read it first and remove anything you do not want to send.

Thank you!
