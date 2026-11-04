package fforacle.jvm;

import com.nttdocomo.ui.AudioPresenter;
import com.nttdocomo.ui.Canvas;
import com.nttdocomo.ui.Graphics;
import com.nttdocomo.ui.MediaSound;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Runtime shared by the DoJa stubs and the oracle controller: the user's
 * scratchpad image and jar resources, the screen buffer, virtual input,
 * audio bookkeeping, the frame hand-off and the event trace.
 */
public final class Host {
    public static final int SCREEN_W = 240, SCREEN_H = 320;

    // ---- data -------------------------------------------------------------
    static byte[] scratchpad = new byte[0];          // body only (the .sp 64-byte header stripped)
    static byte[] spHeader = new byte[64];
    static Map<String, byte[]> jar = new HashMap<>();
    static String[] args = {};
    static String sourceURL = "http://localhost/ffl/";

    // ---- screen -----------------------------------------------------------
    static final int[] screen = new int[SCREEN_W * SCREEN_H];
    private static Graphics screenG;
    public static synchronized Graphics screenGraphics() {
        if (screenG == null) screenG = Graphics.forBuffer(screen, SCREEN_W, SCREEN_H);
        return screenG;
    }

    // ---- trace ------------------------------------------------------------
    static final List<Map<String, Object>> trace = new ArrayList<>();
    static boolean traceSpWrites = true, traceResources = false;
    public static synchronized void trace(String ev, long v) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("f", frame); m.put("ev", ev); m.put("v", v);
        trace.add(m);
    }
    static synchronized void traceMap(Map<String, Object> m) { m.put("f", frame); trace.add(m); }
    // ---- soft keys (0.38.0): Frame.setSoftLabel calls, in order -----------------------
    static final List<Map<String, Object>> softLabels = new ArrayList<>();
    public static synchronized void softLabel(int key, String label) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("f", frame); m.put("key", key); m.put("label", label);
        softLabels.add(m);
    }

    // ---- frame hand-off ---------------------------------------------------
    static final Object lock = new Object();
    static long frame = 0;            // index of the boundary the game is at / will reach next
    static long runUntil = 0;         // park when frame == runUntil
    static boolean parked = false, dead = false;
    static Throwable death;
    static Canvas canvas;
    static final Map<Long, Integer> holdAt = new HashMap<>();       // frame -> keypad mask (sticky)
    static final Map<Long, int[]> pressAt = new HashMap<>();        // frame -> key codes pressed
    static int held = 0;

    public static int frameBoundary(Canvas c) {
        canvas = c;
        synchronized (lock) {
            while (frame >= runUntil) {
                parked = true;
                lock.notifyAll();
                try { lock.wait(); } catch (InterruptedException e) { throw new Stop("interrupted"); }
                if (stopRequested) throw new Stop("stopped");
            }
            parked = false;
        }
        deliverAudio();
        Integer h = holdAt.remove(frame);
        if (h != null) held = h;
        int[] p = pressAt.remove(frame);
        if (p != null) for (int k : p) c.processEvent(0, k);
        frame++;
        return held;
    }
    static volatile boolean stopRequested = false;

    /** Thrown to unwind the game thread (an Error, so the game's catch(Exception) cannot swallow it). */
    public static final class Stop extends Error { Stop(String m) { super(m); } }
    public static void terminate() { trace("terminate", 0); throw new Stop("terminate"); }

    public static String[] appArgs() { return args.clone(); }
    public static String sourceURL() { return sourceURL; }

    // ---- connector ---------------------------------------------------------
    static int[] spPosLen(String url) {
        String q = url.substring(url.indexOf(';') + 1);
        int pos = 0, len = -1;
        for (String kv : q.split(",")) {
            String[] p = kv.split("=");
            if (p[0].trim().equals("pos")) pos = Integer.parseInt(p[1].trim());
            if (p[0].trim().equals("length")) len = Integer.parseInt(p[1].trim());
        }
        return new int[]{pos, len};
    }
    public static InputStream openInput(String url) throws IOException {
        if (url.startsWith("scratchpad:")) {
            int[] pl = spPosLen(url);
            int pos = pl[0], len = pl[1] < 0 ? scratchpad.length - pos : pl[1];
            if (pos < 0 || pos > scratchpad.length) throw new IOException("scratchpad pos " + pos);
            len = Math.min(len, scratchpad.length - pos);
            return new ByteArrayInputStream(scratchpad, pos, len);
        }
        if (url.startsWith("resource:")) {
            String name = url.substring(url.indexOf(":///") + 4);
            byte[] b = jar.get(name);
            if (traceResources) trace("resource " + name, b == null ? -1 : b.length);
            if (b == null) throw new IOException("no resource " + name);
            return new ByteArrayInputStream(b);
        }
        trace("Connector.open " + url, 0);
        throw new IOException("offline (FFOracle JVM oracle)");
    }
    public static OutputStream openOutput(String url) throws IOException {
        if (!url.startsWith("scratchpad:")) { trace("Connector.write " + url, 0); throw new IOException("offline"); }
        final int[] pl = spPosLen(url);
        return new ByteArrayOutputStream() {
            @Override public void close() {
                byte[] b = toByteArray();
                int n = Math.min(b.length, scratchpad.length - pl[0]);
                if (n > 0) System.arraycopy(b, 0, scratchpad, pl[0], n);
                if (traceSpWrites) {
                    Map<String, Object> m = new LinkedHashMap<>();
                    m.put("ev", "sp.write"); m.put("pos", pl[0]); m.put("len", n);
                    traceMap(m);
                }
            }
        };
    }

    // ---- data-version shim ------------------------------------------------
    /**
     * Scratchpads dumped from app-data version 6 (header byte 6 = 6: the
     * Prologue and Online dumps) store boot_data §1 (magic) with a 51-byte
     * body; this jar (data version 8) reads 54 bytes. When enabled, an
     * inflated boot_data.dat with the v6 layout is widened to v8 in memory
     * (fields 166[0..2] u8 -> s16); every other byte is unchanged.
     */
    static boolean upconvertV6 = true;
    static int upconverted = 0;
    static int be32(byte[] b, int p) { return (b[p] & 255) << 24 | (b[p + 1] & 255) << 16 | (b[p + 2] & 255) << 8 | (b[p + 3] & 255); }
    static int magicEnd(byte[] b, int start, int end, int body) {
        int n = (b[start] & 255) << 8 | (b[start + 1] & 255), p = start + 2;
        for (int i = 0; i < n; i++) {
            for (int k = 0; k < 2; k++) { if (p >= end) return -1; p += 1 + (b[p] & 255); }
            p += body;
            if (p > end) return -1;
        }
        return p;
    }
    public static byte[] filterResource(byte[] b) {
        if (!upconvertV6 || b.length < 96 || be32(b, 0) != 88) return b;
        int[] toc = new int[22];
        for (int i = 0; i < 22; i++) {
            toc[i] = be32(b, i * 4);
            if (i > 0 && toc[i] < toc[i - 1]) return b;
        }
        if (toc[21] != b.length) return b;
        int s = toc[1], e = toc[2];
        if (magicEnd(b, s, e, 51) != e || magicEnd(b, s, e, 54) == e) return b;
        int n = (b[s] & 255) << 8 | (b[s + 1] & 255);
        ByteArrayOutputStream o = new ByteArrayOutputStream(b.length + 3 * n);
        o.write(b, 0, s + 2);
        int p = s + 2;
        for (int i = 0; i < n; i++) {
            for (int k = 0; k < 2; k++) { int L = b[p] & 255; o.write(b, p, 1 + L); p += 1 + L; }
            o.write(b, p, 37);
            for (int k = 0; k < 3; k++) { o.write(0); o.write(b[p + 37 + 2 * k]); o.write(b[p + 38 + 2 * k]); }
            o.write(b, p + 43, 8);
            p += 51;
        }
        o.write(b, e, b.length - e);
        byte[] r = o.toByteArray();
        int delta = 3 * n;
        for (int i = 2; i < 22; i++) {
            int v = toc[i] + delta;
            r[i * 4] = (byte) (v >> 24); r[i * 4 + 1] = (byte) (v >> 16); r[i * 4 + 2] = (byte) (v >> 8); r[i * 4 + 3] = (byte) v;
        }
        upconverted++;
        trace("boot_data v6->v8 magic layout", n);
        return r;
    }

    // ---- audio ------------------------------------------------------------
    /** Frames until AUDIO_COMPLETE per sound bank (bank 0 = BGM, 1 = jingles, 2 = SE); -1 = never. */
    static int[] completeAfter = {-1, 45, 1};
    static final List<AudioPresenter> presenters = new ArrayList<>();
    public static final class Sound implements MediaSound {
        public final int size, seq;
        static int counter = 0;
        public Sound(int size) { this.size = size; this.seq = counter++; }
        public void use() { }
        public void unuse() { }
        public void dispose() { }
    }
    public static synchronized void registerAudio(AudioPresenter p) { presenters.add(p); }
    static int[] soundId(MediaSound s) {
        try {
            Object tbl = Oracle.staticByType("s", "[[Lcom/nttdocomo/ui/MediaSound;");
            if (tbl instanceof MediaSound[][]) {
                MediaSound[][] t = (MediaSound[][]) tbl;
                for (int b = 0; b < t.length; b++) if (t[b] != null)
                    for (int i = 0; i < t[b].length; i++) if (t[b][i] == s) return new int[]{b, i};
            }
        } catch (Throwable e) { }
        return new int[]{-1, -1};
    }
    public static void audioPlay(AudioPresenter p) {
        int[] id = soundId(p.getSound());
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("ev", "play"); m.put("port", p.port); m.put("bank", id[0]); m.put("idx", id[1]);
        traceMap(m);
        int bank = id[0];
        p.remaining = (bank >= 0 && bank < completeAfter.length) ? completeAfter[bank] : -1;
    }
    public static void audioStop(AudioPresenter p) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("ev", "stop"); m.put("port", p.port);
        traceMap(m);
    }
    static void deliverAudio() {
        for (AudioPresenter p : new ArrayList<>(presenters)) {
            if (p.remaining > 0 && --p.remaining == 0) {
                p.remaining = -1;
                if (p.listener() != null) p.listener().mediaAction(p, AudioPresenter.AUDIO_COMPLETE, 0);
            }
        }
    }
}
