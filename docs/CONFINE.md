# Running someone else's code: `organism confine`

When a part comes back from another turtle (or a reply from a frontier model you connected), Turtle wants to run
that part's check before anything joins your project. The code in that part was written by someone else's model,
so the check runs confined:

    organism confine run --dir STAGED_COPY -- node --check web/game.js

What the check CAN do: read the staged copy and the system's own runtime files, write inside a scratch copy that is
deleted afterwards, run python3 / node / sh / bash and plain file tools (ls, cat, grep, sed, cp...).

What it CANNOT do (each one is tested by `organism confine attack` and by a self-test before every run):
read your home folder, keys, keychains, history, Turtle's private state; change anything outside its scratch copy;
reach the internet, this computer's model or app ports, other programs' sockets or shared memory; see, signal or
trace other programs; run curl, ssh, osascript, open, launchctl, security, pbpaste...; keep running after the check
(time, memory, process and disk limits; everything it started is stopped).

How: on a Mac, the system sandbox (sandbox-exec) with a profile that denies everything not listed; on Linux, new
user/mount/pid/network namespaces, Landlock, seccomp and a sized memory file system. If the self-test lets anything
through, or the computer lacks these, nothing runs (exit 3).

Known limits (stated, not hidden): the check can see names, sizes and dates of files (not contents); its output and
exit code are written by the other side's code, so a pass means "it did no harm and said it passed", not "it is
correct"; the memory limit is checked every 50 ms, so a short burst can go over before it is stopped. This is the
first layer. Projects with people you do not know will need a virtual machine (planned), and received parts are not
run at all until the confinement has passed an attack test on a real Mac.
