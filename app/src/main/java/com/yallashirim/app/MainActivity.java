package com.yallashirim.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.speech.RecognizerIntent;
import android.util.TypedValue;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.Toast;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;

/**
 * Shows the site in a WebView and keeps it alive in the background.
 *
 * The site plays songs with a normal &lt;audio&gt; element. A small injected
 * script reports play/pause and the song title to {@link PlaybackService},
 * which runs as a foreground "media playback" service so Android does not
 * freeze or kill the app while it is in the background.
 */
public class MainActivity extends Activity {

    static final String HOME_URL = "https://yalla-shirim.com/";
    private static final String HOST = "yalla-shirim.com";

    static MainActivity instance;

    static final String ACTION_VOICE = "com.yallashirim.app.VOICE";
    private static final int REQ_VOICE = 42;

    private WebView webView;
    private String voiceJs = "";
    private final Handler main = new Handler(Looper.getMainLooper());

    private static final String INJECT_JS =
        "(function(){" +
        " if(window.__ysInit) return; window.__ysInit=true;" +
        " window.__ysH={};" +
        " try{var ms=navigator.mediaSession; if(ms&&ms.setActionHandler){" +
        "   var orig=ms.setActionHandler.bind(ms);" +
        "   ms.setActionHandler=function(a,h){window.__ysH[a]=h; try{orig(a,h);}catch(e){}};" +
        " }}catch(e){}" +
        " function audios(){return Array.prototype.slice.call(document.querySelectorAll('audio'));}" +
        " function cur(){var l=audios(); for(var i=0;i<l.length;i++){if(!l[i].paused)return l[i];}" +
        "   return window.__ysLast||l[0];}" +
        " function report(){var playing=audios().some(function(x){return !x.paused&&!x.ended;});" +
        "   var t='',ar='';" +
        "   try{var m=navigator.mediaSession&&navigator.mediaSession.metadata; if(m){t=m.title||'';ar=m.artist||'';}}catch(e){}" +
        "   try{YSApp.state(playing,t,ar);}catch(e){}}" +
        " ['play','playing','pause','ended'].forEach(function(ev){" +
        "   document.addEventListener(ev,function(e){" +
        "     if(e.target&&e.target.tagName==='AUDIO'){" +
        "       if(ev==='play'||ev==='playing') window.__ysLast=e.target;" +
        "       setTimeout(report,400);" +
        "     }},true);});" +
        " window.__ysAct=function(a){" +
        "   var h=window.__ysH[a];" +
        "   if(h){try{h({action:a});return;}catch(e){}}" +
        "   var el=cur(); if(!el)return;" +
        "   if(a==='play')el.play(); else if(a==='pause')el.pause();" +
        "   else if(a==='nexttrack'&&el.duration)el.currentTime=el.duration-0.1;" +
        " };" +
        " report();" +
        "})();";

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        instance = this;

        webView = new WebView(this);
        FrameLayout root = new FrameLayout(this);
        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        root.addView(makeMicButton());
        setContentView(root);
        voiceJs = readAsset("voice.js");

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);

        webView.addJavascriptInterface(new Bridge(), "YSApp");
        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String host = uri.getHost();
                if (host != null && (host.equals(HOST) || host.endsWith("." + HOST))) {
                    return false; // stay inside the app
                }
                // Other sites (e.g. WhatsApp share, Google sign-in) open outside
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (Exception ignored) { }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                view.evaluateJavascript(INJECT_JS, null);
                view.evaluateJavascript(voiceJs, null);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                view.evaluateJavascript(INJECT_JS, null);
                view.evaluateJavascript(voiceJs, null);
            }
        });

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            webView.loadUrl(HOME_URL);
        }

        askPermissionsOnce();
        if (ACTION_VOICE.equals(getIntent().getAction())) {
            main.postDelayed(this::startVoice, 2500);  // opened from the "voice search" shortcut
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (ACTION_VOICE.equals(intent.getAction())) startVoice();
    }

    // ---------------------------------------------------------------- voice search

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private ImageButton makeMicButton() {
        ImageButton b = new ImageButton(this);
        b.setImageResource(R.drawable.ic_mic);
        b.setBackgroundResource(R.drawable.mic_bg);
        b.setContentDescription("חיפוש קולי");
        b.setElevation(dp(8));
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(dp(60), dp(60));
        lp.gravity = Gravity.BOTTOM | Gravity.START;
        lp.setMarginStart(dp(16));
        lp.bottomMargin = dp(120);  // above the site's player bar
        b.setLayoutParams(lp);
        b.setOnClickListener(v -> startVoice());
        return b;
    }

    /** Google's speech recognition (built into Android), in Hebrew. */
    void startVoice() {
        Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "he-IL");
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "he-IL");
        i.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5);
        i.putExtra(RecognizerIntent.EXTRA_PROMPT, "איזה שיר לנגן?");
        try {
            startActivityForResult(i, REQ_VOICE);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "בטלפון הזה אין זיהוי קולי של Google. אפשר להתקין את אפליקציית Google מחנות Play.",
                    Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_VOICE || resultCode != RESULT_OK || data == null || webView == null) return;
        ArrayList<String> heard = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
        if (heard == null || heard.isEmpty()) return;
        String json = new JSONArray(heard).toString();
        webView.evaluateJavascript(voiceJs, null);
        webView.evaluateJavascript("window.__ysVoice && window.__ysVoice(" + json + ")", null);
    }

    private String readAsset(String name) {
        try (InputStream in = getAssets().open(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString("UTF-8");
        } catch (Exception e) {
            return "";
        }
    }

    /** Notification permission (Android 13+) and, once, to be exempt from battery limits. */
    private void askPermissionsOnce() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                   != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        SharedPreferences prefs = getSharedPreferences("ys", MODE_PRIVATE);
        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (!prefs.getBoolean("askedBattery", false)
                && pm != null && !pm.isIgnoringBatteryOptimizations(getPackageName())) {
            prefs.edit().putBoolean("askedBattery", true).apply();
            try {
                @SuppressLint("BatteryLife")
                Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            } catch (Exception ignored) { }
        }
    }

    /** Called by the notification / lock-screen buttons. */
    void runAction(String action) {
        main.post(() -> {
            if (webView != null) {
                webView.evaluateJavascript(INJECT_JS, null);
                webView.evaluateJavascript(
                        "window.__ysAct&&window.__ysAct('" + action + "')", null);
            }
        });
    }

    private class Bridge {
        @JavascriptInterface
        public void state(boolean playing, String title, String artist) {
            main.post(() -> PlaybackService.update(MainActivity.this, playing, title, artist));
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        webView.saveState(outState);
    }

    // NOTE: we deliberately do NOT call webView.onPause()/pauseTimers() in onPause/onStop,
    // so the page (and its music) keeps running while the app is in the background.

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            // Go to the home screen but keep playing, like a music app
            moveTaskToBack(true);
        }
    }

    @Override
    protected void onDestroy() {
        if (instance == this) instance = null;
        PlaybackService.stop(this);
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
