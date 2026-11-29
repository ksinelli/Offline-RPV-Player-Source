// Decode tiledata's legacy inline inflection markers for read-only labels.
using System.Globalization;
using System.Text;

namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineItemNameV218
    {
        internal static string Format(string raw, int amount, ushort graphic)
        {
            if (string.IsNullOrWhiteSpace(raw))
                return $"Item 0x{graphic:X4}";
            var result = new StringBuilder(raw.Length);
            int at = 0;
            while (at < raw.Length)
            {
                int open = raw.IndexOf('%', at);
                if (open < 0) { result.Append(raw, at, raw.Length-at); break; }
                result.Append(raw, at, open-at);
                int close = raw.IndexOf('%', open+1);
                if (close < 0) { result.Append(raw, open, raw.Length-open); break; }
                string token = raw.Substring(open+1, close-open-1);
                int slash = token.IndexOf('/');
                // Legacy tile data: plural suffix, or plural/singular alternatives.
                // Only substitute simple letter suffixes; don't interpret other
                // percent-delimited content as inflection data.
                bool suffix = token.Length != 0;
                foreach (char ch in token)
                    if (!char.IsLetter(ch) && ch != '/') suffix = false;
                if (suffix && (slash < 0 || token.IndexOf('/', slash+1) < 0))
                {
                    if (amount > 1)
                        result.Append(slash < 0 ? token : token.Substring(0, slash));
                    else if (slash >= 0)
                        result.Append(token.Substring(slash+1));
                }
                else
                    result.Append(raw, open, close-open+1);
                at = close+1;
            }
            string name = result.ToString().Trim();
            if (name.Length == 0) name = $"Item 0x{graphic:X4}";
            return amount > 1 ? amount.ToString(CultureInfo.InvariantCulture) + " " + name : name;
        }
    }
}
