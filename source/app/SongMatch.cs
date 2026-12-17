using System;
using System.Collections.Generic;
using System.Text;

// Which song is on the screen? First the HUD text (title and instrument, the artist when titles clash); when that does
// not settle it (a title that scrolls, a misread), the notes on the scan row against every known chart.
public class SongMatch
{
    readonly List<SongPlan> songs; string last;
    public SongMatch(List<SongPlan> known) { songs = known; }

    public static string Slug(string s)
    {
        var sb = new StringBuilder();
        foreach (char c in (s ?? "").ToLowerInvariant()) if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) sb.Append(c);
        return sb.ToString();
    }

    public static string InstrumentOf(string text)      // as hud.instrument_of
    {
        string up = (text ?? "").ToUpperInvariant();
        return up.Contains("VOCAL") ? "Tap Vocals" : up.Contains("BASS") ? "Bass" : up.Contains("LEAD") ? "Lead" : up.Contains("DRUM") ? "Drums" : null;
    }

    // one reading of the HUD -> the known song it names, or null (no such song, or not sure): the instrument must be the
    // song's and the title read must be the song's title, or a piece of it (6+ characters: a long title scrolls and
    // shows only a part) that fits no other song. Two readings in a row must agree.
    public SongPlan Text(string artist, string title, string instrument)
    {
        string inst = InstrumentOf(instrument), t = Slug(title), a = Slug(artist);
        SongPlan hit = null;
        if (inst != null && t.Length >= 3)
        {
            var c = songs.FindAll(s => s.Instrument == inst && s.Title != "" && Piece(Slug(s.Title), t));
            if (c.Count > 1 && a.Length >= 4)
            {
                var c2 = c.FindAll(s => { string sa = Slug(s.Artist); return sa != "" && (sa.Contains(a) || a.Contains(sa)); });
                if (c2.Count > 0) c = c2;
            }
            if (c.Count == 1) hit = c[0];
        }
        string key = hit != null ? hit.Folder : null;
        bool again = key != null && key == last;
        last = key;
        return again ? hit : null;
    }

    // is `read` the title or a piece of it? A scrolling title is cut in the middle of a letter at both ends and the OCR
    // misreads those (Sunflower: "Inflower - Spider-Man: Into the", "... Into tl"), so of a long piece (16+ characters)
    // up to 3 characters at each end, 4 in all, may be wrong
    static bool Piece(string title, string read)
    {
        if (title == read) return true;
        if (read.Length < 6) return false;
        if (title.Contains(read)) return true;
        if (read.Length < 16) return false;
        for (int i = 0; i <= 3; i++)
            for (int j = 0; j <= 3 && i + j <= 4; j++)
                if (title.Contains(read.Substring(i, read.Length - i - j))) return true;
        return false;
    }

    // two readings of the same text? A run of 4 characters in common (a title scrolls and is misread at its ends)
    public static bool Alike(string a, string b)
    {
        int n = Math.Min(4, Math.Min(a.Length, b.Length)); if (n < 3) return false;
        for (int i = 0; i + n <= b.Length; i++) if (a.Contains(b.Substring(i, n))) return true;
        return false;
    }

    // the notes seen so far (time, lane) against every chart -> the song, or null. best / second = share of the notes that
    // fit the best and the next chart. A song is taken when 80 % fit and no other chart comes within 25 points; with
    // 20 notes several charts that fit are the same song in more than one folder (the newest wins).
    public SongPlan Notes(List<KeyValuePair<double, int>> seen, out double best, out double second)
    {
        best = second = 0; SongPlan hit = null; var good = new List<SongPlan>();
        foreach (var s in songs)
        {
            double f = Fit(s, seen);
            if (f > best) { second = best; best = f; hit = s; } else if (f > second) second = f;
            if (f >= 0.8) good.Add(s);
        }
        if (hit == null || best < 0.8) return null;
        if (second <= best - 0.25) return hit;
        if (seen.Count < 20) return null;
        good.Sort((x, y) => (x.Title == "") != (y.Title == "") ? (x.Title == "" ? 1 : -1) : y.Written.CompareTo(x.Written));
        return good[0];                              // a folder with the song's name first, then the newest
    }

    // share of the seen notes that hit a chart note of their lane (60 ms) at the best clock shift: the first note seen
    // may be the chart's first note, a later one (notes missed: up to 2 s) or a flash before the song (up to 30 s)
    public static double Fit(SongPlan s, List<KeyValuePair<double, int>> seen)
    {
        const double lo = -2.0, hi = 30.0, bin = 0.01; const int tol = 6;
        int nb = (int)((hi - lo) / bin) + 1, best = 0;
        var cnt = new short[nb]; var mark = new short[nb];
        double h0 = seen[0].Key;
        for (int i = 0; i < seen.Count; i++)
        {
            double h = seen[i].Key - h0; int lane = seen[i].Value;
            int j = Array.BinarySearch(s.NoteT, h - hi); if (j < 0) j = ~j;
            for (; j < s.NoteT.Length && s.NoteT[j] <= h - lo; j++)
            {
                if (((s.NoteMask[j] >> lane) & 1) == 0) continue;
                int b = (int)Math.Round((h - s.NoteT[j] - lo) / bin);
                for (int k = Math.Max(0, b - tol); k <= Math.Min(nb - 1, b + tol); k++)
                    if (mark[k] != i + 1) { mark[k] = (short)(i + 1); if (++cnt[k] > best) best = cnt[k]; }
            }
        }
        return (double)best / seen.Count;
    }
}
