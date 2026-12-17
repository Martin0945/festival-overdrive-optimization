using System;
using System.IO;

// Where things are: next to the exe (the unpacked program), or in the project when the exe is in its FestivalOD folder.
public static class AppPaths
{
    public static readonly string ExeDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
    // the project the exe sits in (the first folder upwards with source\festival_od\config.json), or null
    public static readonly string Repo = FindRepo();
    public static string Source { get { return Repo == null ? null : Path.Combine(Repo, "source"); } }
    // the folder of recordings\ and songs\: the exe's own folder when it has a songs folder, else the repo, else the exe's folder
    public static readonly string Root = Directory.Exists(Path.Combine(ExeDir, "songs")) ? ExeDir : Repo ?? ExeDir;
    public static string Songs { get { return Path.Combine(Root, "songs"); } }
    public static string Recordings { get { return Path.Combine(Root, "recordings"); } }

    // the screen strips and thresholds: the project's own file, else the one of the packed analyser
    public static string VideoConfig { get {
        string file = @"festival_od\video\video_config.json", mine = Path.Combine(ExeDir, "analyze", file), repo = Repo == null ? "" : Path.Combine(Source, file);
        if (File.Exists(repo)) return repo;
        if (File.Exists(mine)) return mine;
        throw new FileNotFoundException("The folder analyze next to FestivalOD.exe is missing or damaged.");
    } }

    static string FindRepo()
    {
        for (var d = new DirectoryInfo(ExeDir); d != null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, @"source\festival_od\config.json"))) return d.FullName;
        return null;
    }
}
