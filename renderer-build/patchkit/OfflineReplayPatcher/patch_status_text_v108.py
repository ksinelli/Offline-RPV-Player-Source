"""v108 status and overhead text; no network packet dispatch or movement changes."""
from patch_native_diagnostics_v107 import generate as base_generate, ADAPTER, once, sha

def generate(importer,transport,world,controller):
    importer,transport,world,controller=base_generate(importer,transport,world,controller)
    importer=once(importer,'using ClassicUO.Game.GameObjects;', 'using ClassicUO.Game.GameObjects;\nusing ClassicUO.Network;')
    importer=once(importer,'        private void ApplyVital(JsonElement data)', '''        // Apply status during both normal playback and silent reconstruction.
        private void ApplyRecordedStatusAndName(JsonElement delta)
        {
            if (delta.TryGetProperty("recorded_status", out var s))
            {
                Mobile mobile = _world.Mobiles.Get(s.GetProperty("serial").GetUInt32());
                if (mobile == null || mobile.IsDestroyed) return;
                string name = s.GetProperty("name").GetString();
                if (!string.IsNullOrEmpty(name)) mobile.Name = name;
                mobile.Hits = s.GetProperty("hits").GetUInt16();
                mobile.HitsMax = s.GetProperty("hits_max").GetUInt16();
                if (s.TryGetProperty("stamina", out var stamina))
                {
                    mobile.Stamina = stamina.GetUInt16();
                    mobile.StaminaMax = s.GetProperty("stamina_max").GetUInt16();
                    mobile.Mana = s.GetProperty("mana").GetUInt16();
                    mobile.ManaMax = s.GetProperty("mana_max").GetUInt16();
                }
            }
            // Only exact name labels, not guild titles, spell labels or party messages.
            if (delta.TryGetProperty("recorded_message", out var m) && m.GetProperty("type").GetByte() == 6 && m.TryGetProperty("text", out var label))
            {
                Mobile mobile = _world.Mobiles.Get(m.GetProperty("serial").GetUInt32());
                string name = m.GetProperty("name").GetString();
                if (mobile != null && !mobile.IsDestroyed && !string.IsNullOrEmpty(name) && label.GetString() == name && string.IsNullOrEmpty(mobile.Name))
                    mobile.Name = name;
            }
        }
        private bool _recordedTextFailed;
        private long _messageCalls;
        // Only forward consumption invokes the local text manager. No packet handler,
        // socket, synthesized speech trigger or guessed poison strength.
        public void PlayRecordedMessage(JsonElement e)
        {
            if (_recordedTextFailed || !e.TryGetProperty("recorded_message", out var m)) return;
            try
            {
                uint serial = m.GetProperty("serial").GetUInt32();
                Entity parent = serial == uint.MaxValue || serial == 0 ? null : _world.Get(serial);
                if (parent != null && parent.IsDestroyed) parent = null;
                string name = m.GetProperty("name").GetString() ?? "";
                string text;
                if (m.TryGetProperty("cliloc", out var cliloc))
                {
                    text = Client.Game.UO.FileManager.Clilocs.Translate(cliloc.GetInt32(), m.GetProperty("arguments").GetString());
                    if (text == null) return;
                    string affix = m.GetProperty("affix").GetString() ?? "";
                    text = (m.GetProperty("affix_flags").GetByte() & 1) != 0 ? affix + text : text + affix;
                }
                else text = m.TryGetProperty("power_words", out var words) ? words.GetString() : m.GetProperty("text").GetString();
                var type = (MessageType)m.GetProperty("type").GetByte();
                if ((m.GetProperty("affix_flags").GetByte() & 2) != 0) type = MessageType.System;
                if (parent == null && (type == MessageType.Spell || type == MessageType.Label)) return;
                // Actor-addressed regular messages, including poison clilocs, are overhead.
                TextType textType = type == MessageType.Guild || type == MessageType.Alliance ? TextType.GUILD_ALLY : parent != null && type != MessageType.System ? TextType.OBJECT : TextType.SYSTEM;
                ushort hue = m.GetProperty("hue").GetUInt16();
                ushort fontWord = m.GetProperty("font").GetUInt16();
                byte font = fontWord <= byte.MaxValue ? (byte)fontWord : (byte)0;
                bool unicode = m.GetProperty("unicode").GetBoolean();
                if (unicode && !Client.Game.UO.FileManager.Fonts.UnicodeFontExists(font)) font = 0;
                _world.MessageManager.HandleMessage(parent, text, name, hue, type, font, textType, unicode, m.GetProperty("language").GetString());
                _messageCalls++;
            }
            catch (Exception ex)
            {
                _recordedTextFailed = true;
                Console.WriteLine("RPV recorded text disabled after error: " + ex);
            }
        }
        private void ApplyVital(JsonElement data)''')
    importer=once(importer,'            mobile.Name = data.GetProperty("name").GetString() ?? "";', '''            // A sparse position update with an empty name is not a name change.
            string recordedName = data.GetProperty("name").GetString();
            if (!string.IsNullOrEmpty(recordedName)) mobile.Name = recordedName;
            else if (mobile.Name == null) mobile.Name = "";''')
    importer=once(importer,'            CurrentReplayTimeMs = t;','            ApplyRecordedStatusAndName(delta);\n            CurrentReplayTimeMs = t;')
    importer=once(importer,'            ProfileManager.CurrentProfile.EnableMusic = false;', '''            ProfileManager.CurrentProfile.EnabledSpellFormat = false;
            ProfileManager.CurrentProfile.EnabledSpellHue = false;
            ProfileManager.CurrentProfile.OverrideAllFonts = false;
            ProfileManager.CurrentProfile.EnableMusic = false;''')
    importer=once(importer,'            writer.WriteStartObject("api_calls");','''            writer.WriteNumber("message_calls", _messageCalls);
            writer.WriteBoolean("message_disabled", _recordedTextFailed);
            writer.WriteNumber("player_hits", _world.Player.Hits);
            writer.WriteNumber("player_stamina", _world.Player.Stamina);
            writer.WriteNumber("player_mana", _world.Player.Mana);
            writer.WriteStartObject("api_calls");''')
    transport=once(transport,'                        CountForwardDispatch(_events[_next]);','                        _importer.PlayRecordedMessage(_events[_next]);\n                        CountForwardDispatch(_events[_next]);')
    return importer,transport,world,controller

def apply(fork):
    root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',root/'Game/World.cs',root/'GameController.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files));new=dest/'OfflineObservedMidpointsV106.cs'
    if new.exists():raise ValueError('midpoint source already exists')
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    new.write_bytes((ADAPTER/new.name).read_bytes())
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]),controller_sha256=sha(files[3]),midpoint_source_sha256=sha(new))
