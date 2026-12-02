package com.yallashirim.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

/**
 * Foreground "media playback" service. While it runs Android treats the app like
 * a real music player: it is not frozen or killed in the background, and it shows
 * a "now playing" notification with play/pause/next/previous buttons.
 */
public class PlaybackService extends Service {

    private static final String CHANNEL_ID = "playback";
    private static final int NOTIF_ID = 1;

    private static final String ACTION_PLAY = "ys.play";
    private static final String ACTION_PAUSE = "ys.pause";
    private static final String ACTION_NEXT = "ys.next";
    private static final String ACTION_PREV = "ys.prev";
    private static final String ACTION_CLOSE = "ys.close";

    /** Keep the CPU awake this long after a pause, so the next song can start. */
    private static final long WAKE_GRACE_MS = 60_000;
    /** Stop the service after being paused this long. */
    private static final long IDLE_STOP_MS = 30 * 60_000;

    private static PlaybackService running;

    private boolean playing;
    private String title = "";
    private String artist = "";

    private MediaSession session;
    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable releaseLocks = this::releaseLocks;
    private final Runnable idleStop = () -> stopSelf();

    // ---------- called from MainActivity ----------

    static void update(Context ctx, boolean playing, String title, String artist) {
        if (running != null) {
            running.apply(playing, title, artist);
        } else if (playing) {
            Intent i = new Intent(ctx, PlaybackService.class)
                    .putExtra("playing", true)
                    .putExtra("title", title)
                    .putExtra("artist", artist);
            try {
                ctx.startForegroundService(i);
            } catch (Exception ignored) { }
        }
    }

    static void stop(Context ctx) {
        ctx.stopService(new Intent(ctx, PlaybackService.class));
    }

    // ---------- service lifecycle ----------

    @Override
    public void onCreate() {
        super.onCreate();
        running = this;

        NotificationManager nm = getSystemService(NotificationManager.class);
        NotificationChannel ch = new NotificationChannel(
                CHANNEL_ID, "ניגון", NotificationManager.IMPORTANCE_LOW);
        ch.setShowBadge(false);
        nm.createNotificationChannel(ch);

        session = new MediaSession(this, "YallaShirim");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { send("play"); }
            @Override public void onPause() { send("pause"); }
            @Override public void onSkipToNext() { send("nexttrack"); }
            @Override public void onSkipToPrevious() { send("previoustrack"); }
            @Override public void onStop() { send("pause"); }
        });
        session.setActive(true);

        PowerManager pm = getSystemService(PowerManager.class);
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "YallaShirim:play");
        wakeLock.setReferenceCounted(false);
        WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
        if (wm != null) {
            wifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "YallaShirim:wifi");
            wifiLock.setReferenceCounted(false);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        // Always go foreground right away (Android requires it within a few seconds).
        goForeground();

        if (intent != null) {
            String a = intent.getAction();
            if (ACTION_PLAY.equals(a)) send("play");
            else if (ACTION_PAUSE.equals(a)) send("pause");
            else if (ACTION_NEXT.equals(a)) send("nexttrack");
            else if (ACTION_PREV.equals(a)) send("previoustrack");
            else if (ACTION_CLOSE.equals(a)) {
                send("pause");
                stopSelf();
                return START_NOT_STICKY;
            } else if (intent.hasExtra("playing")) {
                apply(intent.getBooleanExtra("playing", false),
                        intent.getStringExtra("title"),
                        intent.getStringExtra("artist"));
            }
        }
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        running = null;
        handler.removeCallbacksAndMessages(null);
        releaseLocks();
        if (session != null) {
            session.setActive(false);
            session.release();
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        // App swiped away from recents: stop like a normal player.
        send("pause");
        stopSelf();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    // ---------- logic ----------

    private void send(String action) {
        MainActivity a = MainActivity.instance;
        if (a != null) {
            a.runAction(action);
        } else if ("play".equals(action)) {
            // Activity is gone: reopen it
            Intent i = new Intent(this, MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            try { startActivity(i); } catch (Exception ignored) { }
        }
    }

    private void apply(boolean isPlaying, String t, String ar) {
        playing = isPlaying;
        if (t != null && !t.isEmpty()) title = t;
        if (ar != null) artist = ar;

        handler.removeCallbacks(releaseLocks);
        handler.removeCallbacks(idleStop);
        if (playing) {
            acquireLocks();
        } else {
            handler.postDelayed(releaseLocks, WAKE_GRACE_MS);
            handler.postDelayed(idleStop, IDLE_STOP_MS);
        }

        session.setMetadata(new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title.isEmpty() ? getString(R.string.app_name) : title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, artist)
                .build());
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
                        | PlaybackState.ACTION_PLAY_PAUSE
                        | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS)
                .setState(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                        PlaybackState.PLAYBACK_POSITION_UNKNOWN, 1f)
                .build());

        goForeground();
    }

    private void goForeground() {
        Notification n = buildNotification();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        } else {
            startForeground(NOTIF_ID, n);
        }
    }

    private PendingIntent action(String a, int req) {
        Intent i = new Intent(this, PlaybackService.class).setAction(a);
        return PendingIntent.getService(this, req, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification buildNotification() {
        Intent open = new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent contentPi = PendingIntent.getActivity(this, 0, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Action prev = new Notification.Action.Builder(
                android.R.drawable.ic_media_previous, "הקודם", action(ACTION_PREV, 1)).build();
        Notification.Action pp = playing
                ? new Notification.Action.Builder(android.R.drawable.ic_media_pause, "השהה", action(ACTION_PAUSE, 2)).build()
                : new Notification.Action.Builder(android.R.drawable.ic_media_play, "נגן", action(ACTION_PLAY, 3)).build();
        Notification.Action next = new Notification.Action.Builder(
                android.R.drawable.ic_media_next, "הבא", action(ACTION_NEXT, 4)).build();
        Notification.Action close = new Notification.Action.Builder(
                android.R.drawable.ic_menu_close_clear_cancel, "סגור", action(ACTION_CLOSE, 5)).build();

        return new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_note)
                .setContentTitle(title.isEmpty() ? getString(R.string.app_name) : title)
                .setContentText(artist)
                .setContentIntent(contentPi)
                .setOngoing(playing)
                .setShowWhen(false)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .addAction(prev)
                .addAction(pp)
                .addAction(next)
                .addAction(close)
                .setStyle(new Notification.MediaStyle()
                        .setMediaSession(session.getSessionToken())
                        .setShowActionsInCompactView(0, 1, 2))
                .build();
    }

    private void acquireLocks() {
        if (wakeLock != null && !wakeLock.isHeld()) wakeLock.acquire(6 * 60 * 60_000L);
        if (wifiLock != null && !wifiLock.isHeld()) wifiLock.acquire();
    }

    private void releaseLocks() {
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
    }
}
