using System.Text.Json;
using System.Text.Json.Serialization;

namespace TurtleCore;

/// The app's own small record (app.json in %LOCALAPPDATA%\Coherent Turtle; the Mac app's AppConfig, same key names).
/// The organism keeps everything else. Unknown keys from a newer app are kept when saving.
public sealed class AppConfig
{
    [JsonPropertyName("organismPath")] public string? OrganismPath { get; set; }
    [JsonPropertyName("createdByApp")] public bool CreatedByApp { get; set; }
    [JsonPropertyName("firstRunDone")] public bool FirstRunDone { get; set; }
    /// artifacts_total when the Artifacts tab was last opened (what is new since is counted from it)
    [JsonPropertyName("artifactsSeen")] public int? ArtifactsSeen { get; set; }
    [JsonPropertyName("lastAppBuild")] public string? LastAppBuild { get; set; }
    [JsonExtensionData] public Dictionary<string, JsonElement>? Other { get; set; }

    public static string DefaultPath() =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Coherent Turtle", "app.json");

    public static AppConfig Load(string path)
    {
        try { return JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(path)) ?? new AppConfig(); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return new AppConfig(); }
    }

    /// Written to a temporary file first, then moved over the old one (never half a file).
    public void Save(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        File.Move(tmp, path, overwrite: true);
    }
}
