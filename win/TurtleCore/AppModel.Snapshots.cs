using System.Text;
using System.Text.Json.Nodes;

namespace TurtleCore;

/// Snapshots and the snapshot password (Mac SnapshotViews.swift's AppModel extension). W6b-2b unit: Snapshots.
/// The keys live in the app's own Credential Manager item (SnapshotKeys, set by the app) and reach a command only on
/// stdin; passwords too. Save a copy / Move / Bring a turtle from another PC are the next Windows test build (W8).
public sealed partial class AppModel
{
    /// Where the snapshot keys are kept: the app sets its Credential Manager store; sample mode keeps them in memory;
    /// nothing set = no store (keys unreachable, never made anew).
    public IKeyStore SnapshotKeys { get; set; } = NoKeyStore.Instance;
    public string? DnaNote { get; private set; }
    public bool DnaNoteIsError { get; private set; }
    /// What runs now: "take" | "password" | "held" | a snapshot id (its Restore waits); null = nothing.
    public string? DnaBusy { get; private set; }
    /// A snapshot to point at (from a safety alert).
    public string? DnaHighlight { get; private set; }
    DateTimeOffset? dnaAutoTried;
    /// One snapshot action at a time (the hourly one, the buttons, Restore, the password): keys are read or made, and the
    /// stored sequence number updated, by one of them only (review m1: two could each make keys, the second set
    /// replacing the first, and the seq could go down). The Mac gets this from its main actor.
    readonly SemaphoreSlim dnaGate = new(1, 1);
    readonly DateTimeOffset dnaStarted = DateTimeOffset.UtcNow;
    Dna? sampleDna;
    string? samplePassword;

    /// app-state's "dna" (sample mode: the sample's `sample_snapshots`, which the sample commands change).
    public Dna? Dna => Preview && sampleDna != null ? sampleDna : Dna.From(State?.Dna);

    /// Sample mode: the snapshots to show come from the sample file's `sample_snapshots` key; keys kept in memory.
    public void LoadSampleSnapshots(string stateFile)
    {
        if (!Preview) return;
        SnapshotKeys = new MemoryKeyStore();
        try { sampleDna = Dna.From(JsonNode.Parse(File.ReadAllText(stateFile))?["sample_snapshots"]); }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException) { sampleDna = null; }
        Fire();
    }

    /// Settings scrolled to Snapshots (owner 2026-12-27: no Snapshots place in the Turtle window); highlight: a
    /// snapshot to point at (from a safety alert).
    public void ShowSnapshots(string? highlight = null)
    {
        DnaHighlight = highlight;
        SettingsRequested?.Invoke(SettingsPlace.Snapshots);
        Fire();
    }

    /// Settings closed: the pointed-at snapshot is no longer marked.
    public void CloseSnapshots()
    {
        if (DnaHighlight == null) return;
        DnaHighlight = null;
        Fire();
    }

    public void DnaSay(string? note, bool error = false)
    {
        DnaNote = note;
        DnaNoteIsError = error;
        Fire();
    }

    /// This turtle's snapshot keys (made and kept the first time they are needed). Null: they cannot be reached, and
    /// the note says so unless quiet (an existing item is never replaced: DnaRules.KeysPlan). Read off the UI thread.
    public async Task<(string Org, DnaKeys Keys)?> DnaKeysFor(bool quiet = false)
    {
        var d = Dna;
        if (d?.OrgId is not string org || org.Length == 0)
        {
            if (!quiet) DnaSay(DnaWords.Unreadable + " Try again in a moment.", error: true);
            return null;
        }
        var seq = d.Seq ?? 0;
        var store = SnapshotKeys;
        var found = await Task.Run(() => DnaKeyStore.Keys(store, org, seq));
        if (found == null)
        {
            if (!quiet) DnaSay(DnaWords.KeysUnreachable + ". " + DnaWords.KeysHelp, error: true);
            return null;
        }
        return (org, found);
    }

    /// One `turtle dna` command: keys on stdin line 1, the secret on the next line. After an answer that carries a
    /// sequence number the highest one seen is kept with the keys (never lower than what is stored now). Called inside
    /// dnaGate.
    public async Task<DnaOutcome> DnaRun(IReadOnlyList<string>? args, (string Org, DnaKeys Keys)? keys,
                                         IReadOnlyDictionary<string, string>? secret, TimeSpan? timeout = null)
    {
        if (args == null) return DnaOutcome.No("That can't be done from here.");
        if (secret != null && DnaRules.SecretLine(secret) == null)
            return new DnaOutcome(DnaOutcomeKind.WrongSecret, null, "What you typed has a character Turtle cannot use. Type it again.");
        var input = DnaRules.Input(keys?.Keys, secret);
        var r = await Toolkit.Run(args, timeout ?? TimeSpan.FromSeconds(300), input);
        if (Preview) r = SampleDna(args, input);
        var o = DnaRules.Outcome(r);
        if (keys is (string org, DnaKeys k) && o.Answer is DnaAnswer a)
        {
            var store = SnapshotKeys;
            await Task.Run(() =>
            {
                // the stored keys may carry a higher seq than the copy this command started with: never go below it
                var cur = DnaKeyStore.Get(store, org);
                var basis = cur != null && cur with { Seq = k.Seq } == k && cur.Seq > k.Seq ? cur : k;
                DnaKeyStore.NoteSeq(store, org, basis, a);
            });
        }
        return o;
    }

    DnaOutcome KeysProblem => DnaOutcome.No(DnaNote ?? DnaWords.KeysUnreachable);

    /// Called on the app's poll tick: the first automatic snapshot 10 minutes after launch, then hourly (silent; the
    /// toolkit takes one only when something changed).
    public async Task DnaAutoIfDue()
    {
        var now = DateTimeOffset.UtcNow;
        if (Preview || now - dnaStarted < DnaRules.AutoFirstAfter) return;
        if (!DnaRules.AutoDue(dnaAutoTried, now, Config.FirstRunDone, Dna)) return;
        dnaAutoTried = now;
        await DnaAuto();
    }

    /// The hourly snapshot: skipped (tried again at the next hour) while another snapshot action runs.
    public async Task DnaAuto()
    {
        if (DnaBusy != null || !await dnaGate.WaitAsync(0)) return;
        DnaOutcome o;
        try
        {
            if (await DnaKeysFor(quiet: true) is not { } k) return;
            o = await DnaRun(DnaRules.AutoArgs, k, null);
        }
        finally { dnaGate.Release(); }
        if (o.Answer?.Taken == true) await Refresh();
    }

    public async Task DnaTakeSnapshot()
    {
        if (DnaBusy != null) return;
        await dnaGate.WaitAsync();
        try
        {
            if (await DnaKeysFor() is not { } k) return;
            DnaBusy = "take";
            Fire();
            var o = await DnaRun(DnaRules.SnapshotArgs, k, null);
            if (o.Answer is DnaAnswer a) DnaSay("Snapshot taken" + (DnaRules.FilesWords(a.Files) is string f ? $": {f}." : "."));
            else DnaSay("That didn't work: " + o.Message, error: true);
        }
        finally { DnaBusy = null; dnaGate.Release(); }
        await Refresh();
    }

    /// After an import the person looked and this turtle is their own: put back what was held.
    public async Task DnaPutBackHeld()
    {
        if (DnaBusy != null) return;
        await dnaGate.WaitAsync();
        DnaBusy = "held";
        Fire();
        try
        {
            var o = await DnaRun(DnaRules.PutBackHeldArgs, null, null);
            if (o.Answer != null) DnaSay("Put back. Turtle is still paused: resume it when you are ready.");
            else DnaSay("That didn't work: " + o.Message, error: true);
        }
        finally { DnaBusy = null; dnaGate.Release(); }
        await Refresh();
    }

    public async Task<DnaOutcome> DnaRestore(DnaSnapshot s, string? password, bool olderOk)
    {
        await dnaGate.WaitAsync();
        DnaOutcome o;
        try
        {
            if (await DnaKeysFor() is not { } k) return KeysProblem;
            DnaBusy = s.Id;
            Fire();
            o = await DnaRun(DnaRules.RestoreArgs(s.Id, olderOk), k, DnaRules.OpenSecret("password", password), TimeSpan.FromSeconds(600));
        }
        finally { DnaBusy = null; dnaGate.Release(); }
        if (o.Answer is DnaAnswer a)
        {
            DnaHighlight = null;
            DnaSay(DnaRules.Restored(a.Undo, DateTimeOffset.UtcNow, Clocks));
            await Refresh();
        }
        else Fire();
        return o;
    }

    public async Task<DnaOutcome> DnaPassword(DnaSecretPurpose action, IReadOnlyDictionary<string, string> secret)
    {
        await dnaGate.WaitAsync();
        DnaOutcome o;
        try
        {
            if (await DnaKeysFor() is not { } k) return KeysProblem;
            DnaBusy = "password";
            Fire();
            o = await DnaRun(DnaRules.PasswordArgs(action), k, secret, TimeSpan.FromSeconds(600));
        }
        finally { DnaBusy = null; dnaGate.Release(); }
        if (o.Answer != null)
        {
            DnaSay(action switch
            {
                DnaSecretPurpose.Set => "Snapshots are protected with your password now.",
                DnaSecretPurpose.Change => "The password is changed.",
                _ => "The password is removed. Snapshots on this PC open without it.",
            });
            await Refresh();
        }
        else Fire();
        return o;
    }

    // ---- sample mode: the recorded command answers like the toolkit would, from the sample snapshots

    CommandResult SampleDna(IReadOnlyList<string> a, byte[]? input)
    {
        static CommandResult Ok(JsonObject o) => new(0, o.ToJsonString(), "", false);
        static CommandResult No(string e, bool wrong = false) =>
            new(wrong ? 4 : 1, new JsonObject { ["error"] = e, ["wrong_secret"] = wrong ? true : null }.ToJsonString(), "", false);
        var d = sampleDna ??= new Dna { OrgId = "sample" };
        var lines = Encoding.UTF8.GetString(input ?? Array.Empty<byte>()).Split('\n');
        int at = 0;
        if (a.Contains("--keys-stdin"))
        {
            var kl = lines.Length > at ? lines[at++] : "";
            DnaKeys? got = null;
            try { got = DnaKeys.From(JsonNode.Parse(kl)?["dna"] as JsonObject); } catch (System.Text.Json.JsonException) { }
            if (got == null) return No("the app did not hand over the snapshot keys (Keychain locked or declined?)");
        }
        var sec = new Dictionary<string, string>();
        if (a.Contains("--secret-stdin") && lines.Length > at)
        {
            try
            {
                if (JsonNode.Parse(lines[at]) is JsonObject so)
                    foreach (var kv in so) if (kv.Value is JsonValue v && v.TryGetValue<string>(out var s)) sec[kv.Key] = s;
            }
            catch (System.Text.Json.JsonException) { }
        }
        string Get(string k) => sec.TryGetValue(k, out var v) ? v : "";
        int top = d.Snapshots.Select(x => x.Seq ?? 0).DefaultIfEmpty(0).Max();
        DnaSnapshot Add(string reason)
        {
            var now = DateTimeOffset.UtcNow;
            var s = new DnaSnapshot
            {
                Id = $"{top + 1:000000}-{now:yyyyMMdd'T'HHmmss'Z'}", Seq = top + 1, CreatedAt = now.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'"),
                Reason = reason, Files = 48, Lock = d.Password ? "password" : "keychain",
            };
            d.Snapshots.Insert(0, s);
            d.Seq = s.Seq;
            top = s.Seq.Value;
            return s;
        }
        switch (a.Count > 2 ? a[2] : "")
        {
            case "auto": return Ok(new JsonObject { ["taken"] = false, ["why"] = "nothing changed" });
            case "snapshot":
                var n = Add("manual");
                return Ok(new JsonObject { ["id"] = n.Id, ["seq"] = n.Seq, ["created_at"] = n.CreatedAt, ["files"] = n.Files });
            case "held":
                d.Held.Clear(); d.HeldUrls.Clear(); d.HeldNotes.Clear();
                return Ok(new JsonObject { ["put_back"] = new JsonArray(), ["not_put_back"] = new JsonArray() });
            case "restore":
                var s = d.Snapshots.FirstOrDefault(x => a.Count > 3 && x.Id == a[3]);
                if (s == null) return No("no such snapshot");
                if (s.NeedsPassword && Get("password") != samplePassword) return No("that is not your password", wrong: true);
                if ((s.Seq ?? 0) < top && !a.Contains("--older-ok"))
                    return No("this is an older snapshot (newer snapshots exist): confirm to go back to it");
                var undo = Add("before restore");
                return Ok(new JsonObject { ["restored"] = s.Id, ["seq"] = undo.Seq, ["undo"] = undo.Id });
            case "password":
                var act = a.Count > 3 ? a[3] : "";
                if (act != "set" && (!d.Password || Get("old") != samplePassword))
                    return d.Password ? No("that is not your current password", wrong: true) : No("no password is set");
                if (act == "set" && d.Password) return No("a password is already set: change it instead");
                if (act is "set" or "change")
                {
                    if (!DnaRules.SentenceMatches(Get("sentence"), d.Sentence)) return No("type the sentence exactly as shown: " + d.Sentence);
                    if (Get("password").Length == 0 || Get("password") != Get("confirm")) return No("the two passwords are not the same");
                    samplePassword = Get("password");
                    d.Password = true;
                }
                else { samplePassword = null; d.Password = false; }
                return Ok(new JsonObject { ["password"] = d.Password });
        }
        return Ok(new JsonObject());
    }
}
