CONTROLLER='''        private OfflineClipPlayerV62 _offlineClip;
        protected override void LoadContent()
        {
                FitOfflineViewport();
                string clipPath = Environment.GetEnvironmentVariable("CUO_RPV_CLIP");
            SetWindowPositionBySettings();
        }
        protected override void UnloadContent()
        {
        }
        protected override void Update(GameTime gameTime)
        {
            Time.Ticks = (uint)gameTime.TotalGameTime.TotalMilliseconds;
            Time.Delta = (float)gameTime.ElapsedGameTime.TotalSeconds;
            if (_offlineClip != null) SyncOfflineBackbuffer();
            Mouse.Update();
                if (_offlineFitRequested || fitSize != _offlineLastFitSize || DpiScale != _offlineLastFitDpi)
                if (_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)) SetWindowTitle(_offlineClip.Status);
                if (_offlineClip.IntegratedControls) ClassicUO.Game.OfflineReplay.OfflinePlaybackBarV149.Ensure(UO.World, _offlineClip);
                Scene.Update();
            UIManager.Update();
            if (_totalElapsed > x)
            UO.GameCursor?.Update();
        }
        protected override void Draw(GameTime gameTime)
        {
            UIManager.Draw(_uoSpriteBatch);
            UO.GameCursor?.Draw(_uoSpriteBatch);
            _uoSpriteBatch.GraphicsDevice.SetRenderTarget(null);
            _renderTargets.Draw(_uoSpriteBatch);
        }
        protected override bool BeginDraw()
        {
            return !_suppressedDraw && base.BeginDraw();
        }
        public Point OfflineViewportAvailableSize
        {
            get
            {
                Point pixels = OfflineDrawableSize;
            }
        }
        private void WindowOnClientSizeChanged(int width, int height)
        {
        }
        private bool HandleSdlEvent(IntPtr userData, SDL_Event* sdlEvent)
        {
        }
        protected override void OnExiting(object sender, EventArgs args)
        {
            _offlineClip?.Dispose();
        }
'''
