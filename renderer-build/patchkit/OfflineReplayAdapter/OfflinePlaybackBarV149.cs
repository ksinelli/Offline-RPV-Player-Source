// Native, docked replay controls. No server or packet mutations outside clip-player methods.
using System;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Game.UI.Controls;
using ClassicUO.Game.Managers;
using ClassicUO.Input;
using ClassicUO.Utility;
namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflinePlaybackBarV149 : Gump
    {
        private readonly OfflineClipPlayerV62 _clip;
        private readonly ResizePic _background;
        private readonly ActionButton _play;
        private readonly Label _status;
        private readonly SeekSlider _slider;
        private long _lastUi = -100;
        internal static void Ensure(World world, OfflineClipPlayerV62 clip)
        {
            if (!OfflineReplayMode.Enabled || !clip.IntegratedControls) return;
            if (UIManager.GetGump<OfflinePlaybackBarV149>() == null)
                UIManager.Add(new OfflinePlaybackBarV149(world,clip));
        }
        private sealed class ActionButton : NiceButton
        {
            private readonly Action _click;
            public ActionButton(int x,int width,string text,Action click) : base(x,3,width,22,ButtonAction.Activate,text, hue:0x0035, font:1)
            { _click=click; IsSelectable=false; }
            protected override void OnMouseUp(int x,int y,MouseButtonType button) { if (button==MouseButtonType.Left) _click(); }
        }
        private sealed class SeekSlider : HSliderBar
        {
            private readonly OfflineClipPlayerV62 _clip;
            public bool Dragging {get; private set;}
            public SeekSlider(OfflineClipPlayerV62 clip,int width) : base(6,31,width,0,10000,0,HSliderBarStyle.MetalWidgetRecessedBar) { _clip=clip; }
            public long SelectedMs => _clip.StartMs + (_clip.EndMs-_clip.StartMs)*Value/10000;
            protected override void OnMouseDown(int x,int y,MouseButtonType button)
            {
                if (button==MouseButtonType.Left) { Dragging=true; _clip.Pause(); }
                base.OnMouseDown(x,y,button);
            }
            protected override void OnMouseUp(int x,int y,MouseButtonType button)
            {
                base.OnMouseUp(x,y,button);
                if (button==MouseButtonType.Left && Dragging) { Dragging=false; _clip.RequestSeek(SelectedMs); }
            }
        }
        private OfflinePlaybackBarV149(World world,OfflineClipPlayerV62 clip) : base(world,0,0)
        {
            _clip=clip; CanMove=false; CanCloseWithRightClick=false; AcceptMouseInput=true; WantUpdateSize=false;
            Width=800; Height=52;
            Add(_background=new ResizePic(0x0A28){X=0,Y=0,Width=Width,Height=Height});
            _background.AcceptMouseInput=false;
            Add(_play=new ActionButton(5,65,"Play",clip.Toggle));
            Add(new ActionButton(73,62,"Restart",()=>clip.RequestSeek(clip.StartMs)));
            Add(new ActionButton(138,44,"-10s",()=>clip.RequestSeek(clip.PositionMs-10000)));
            Add(new ActionButton(185,44,"+10s",()=>clip.RequestSeek(clip.PositionMs+10000)));
            Add(new ActionButton(232,55,"Fit",clip.Fit));
            Add(new ActionButton(290,89,"Open RPV",clip.OpenAnother));
            _status=new Label("",true,0x0035,0,font:1,style:FontStyle.BlackBorder){X=386,Y=7,AcceptMouseInput=false}; Add(_status);
            Add(_slider=new SeekSlider(clip,Width-12));
        }
        public override void Update()
        {
            var size=Client.Game.OfflineViewportAvailableSize;
            X=0; Y=Math.Max(0,size.Y-54); Width=Math.Max(1,size.X); Height=52;
            if (_background.Width!=Width) _background.Width=Width;
            int w=Math.Max(40,Width-12);
            if (_slider.BarWidth!=w) { _slider.BarWidth=w; _slider.Width=w; }
            long now = Environment.TickCount64;
            if (now - _lastUi < 100) { base.Update(); return; }
            _lastUi = now;
            string action = _clip.Playing ? "Pause" : "Play";
            if (_play.TextLabel.Text != action) _play.TextLabel.Text = action;
            _status.Text=_slider.Dragging?$"Seek to {_slider.SelectedMs/60000:00}:{_slider.SelectedMs/1000%60:00}":_clip.ShortStatus;
            if (!_slider.Dragging)
                _slider.Value=(int)((_clip.PositionMs-_clip.StartMs)*10000/Math.Max(1,_clip.EndMs-_clip.StartMs));
            base.Update();
        }
    }
}
