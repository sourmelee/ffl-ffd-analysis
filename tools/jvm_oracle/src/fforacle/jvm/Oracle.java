package fforacle.jvm;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.lang.reflect.Array;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * FFOracle JVM oracle — runs the user's own FFL Mobile jar (DoJa i-appli) on
 * stub DoJa classes, driven by JSON lines on stdin (one reply per line on
 * stdout). Nothing from the jar or the scratchpad is stored: both are read
 * at run time from the paths the caller gives.
 *
 * Paths address game state: ["j", "m:I", 3, "c:[I", 0] = static field m (int)
 * of class j, then element 3, then its instance field c, then element 0.
 * A field spec is "name:descriptor" (the obfuscated names repeat with
 * different types) or a bare name when it is unique.
 */
public final class Oracle {
    static GameLoader loader;
    static final Map<String, Object> handles = new HashMap<>();
    static Thread game;
    static PrintStream out;

    public static void main(String[] argv) throws Exception {
        out = new PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), true, "UTF-8");
        System.setOut(new PrintStream(new ByteArrayOutputStream()));   // the game must not corrupt the channel
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
        String line;
        while ((line = in.readLine()) != null) {
            if (line.trim().isEmpty()) continue;
            Map<String, Object> rep = new LinkedHashMap<>();
            Object id = null;
            try {
                @SuppressWarnings("unchecked") Map<String, Object> req = (Map<String, Object>) Json.parse(line);
                id = req.get("id");
                rep.put("id", id);
                Object r = dispatch(req);
                rep.put("ok", true);
                rep.put("result", r);
                if ("quit".equals(req.get("op"))) { out.println(Json.write(rep)); break; }
            } catch (Throwable t) {
                rep.put("id", id);
                rep.put("ok", false);
                rep.put("error", t.toString());
                List<Object> st = new ArrayList<>();
                Throwable c = t; while (c.getCause() != null && c != c.getCause()) c = c.getCause();
                for (StackTraceElement e : c.getStackTrace()) { st.add(e.toString()); if (st.size() > 12) break; }
                rep.put("cause", c.toString());
                rep.put("stack", st);
            }
            out.println(Json.write(rep));
        }
        System.exit(0);
    }

    // ------------------------------------------------------------------ ops
    @SuppressWarnings("unchecked")
    static Object dispatch(Map<String, Object> q) throws Exception {
        String op = (String) q.get("op");
        switch (op) {
            case "load": return load(q);
            case "boot": load(q); return boot(q);
            case "step": return step(q);
            case "get": return toJson(resolve((List<Object>) q.get("path")), depth(q));
            case "set": set((List<Object>) q.get("path"), q.get("value")); return null;
            case "call": return call(q);
            case "new": {   // instantiate a game class with its no-arg constructor and keep it as a handle
                java.lang.reflect.Constructor<?> k = cls((String) q.get("cls")).getDeclaredConstructor();
                k.setAccessible(true);
                Object o = k.newInstance();
                handles.put((String) q.get("store"), o);
                return toJson(o, depth(q));
            }
            case "drop": handles.remove((String) q.get("store")); return null;
            case "hold": handles.put((String) q.get("store"), resolve((List<Object>) q.get("path"))); return null;   // keep the object at "path" as a handle
            case "fill": {   // write several fields of the object at "path" in place: {"name:desc": value, ...}
                Object o = resolve((List<Object>) q.get("path"));
                fromJson(q.get("value"), o.getClass(), o);
                return null;
            }
            case "statics": return statics((String) q.get("cls"), depth(q));
            case "snapshot": {
                Map<String, Object> m = new LinkedHashMap<>();
                for (Object c : (List<Object>) q.get("classes")) m.put((String) c, statics((String) c, depth(q)));
                return m;
            }
            case "seed": seed(((Number) q.get("seed")).longValue()); return null;
            case "rng": return rngOp(q);
            case "screenshot": return screenshot((String) q.get("path"));
            case "image": {   // write a stored DoJa Image (createImage target) as an ARGB PNG
                com.nttdocomo.ui.Image im = (com.nttdocomo.ui.Image) handles.get((String) q.get("store"));
                return imageDump(im, (String) q.get("path"));
            }
            case "pixels": {   // a stored DoJa Image as base64 RGB bytes (row-major, w*h*3)
                com.nttdocomo.ui.Image im = (com.nttdocomo.ui.Image) handles.get((String) q.get("store"));
                int w = im.getWidth(), h = im.getHeight();
                int[] px = com.nttdocomo.ui.Image.argbOf(im);
                byte[] b = new byte[w * h * 3];
                for (int i = 0; i < w * h; i++) { b[3 * i] = (byte) (px[i] >> 16); b[3 * i + 1] = (byte) (px[i] >> 8); b[3 * i + 2] = (byte) px[i]; }
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("w", w); m.put("h", h);
                if (Boolean.TRUE.equals(q.get("digest"))) {   // MD5 of the RGB bytes only
                    StringBuilder hx = new StringBuilder();
                    for (byte x : java.security.MessageDigest.getInstance("MD5").digest(b)) hx.append(String.format("%02x", x & 255));
                    m.put("md5", hx.toString());
                } else m.put("rgb", java.util.Base64.getEncoder().encodeToString(b));
                return m;
            }
            case "batch": {   // run several requests in one round trip; results in order
                List<Object> out = new ArrayList<>();
                for (Object r : (List<Object>) q.get("ops")) out.add(dispatch((Map<String, Object>) r));
                return out;
            }
            case "clear": {   // null the elements [from, to) of the object array at "path"
                Object a = resolve((List<Object>) q.get("path"));
                int n = java.lang.reflect.Array.getLength(a);
                int lo = q.get("from") == null ? 0 : ((Number) q.get("from")).intValue();
                int hi = q.get("to") == null ? n : Math.min(n, ((Number) q.get("to")).intValue());
                for (int i = lo; i < hi; i++) java.lang.reflect.Array.set(a, i, null);
                return Math.max(0, hi - lo);
            }
            case "renew": {   // replace every element of the object array at "path" with a fresh no-arg instance
                Object a = resolve((List<Object>) q.get("path"));
                int n = java.lang.reflect.Array.getLength(a), k = 0;
                for (int i = 0; i < n; i++) {
                    Object e = java.lang.reflect.Array.get(a, i);
                    if (e == null) continue;
                    java.lang.reflect.Constructor<?> c = e.getClass().getDeclaredConstructor();
                    c.setAccessible(true);
                    java.lang.reflect.Array.set(a, i, c.newInstance());
                    k++;
                }
                return k;
            }
            case "ihash": {   // identity hash codes of the objects at "paths" (who is who in a display list)
                List<Object> out = new ArrayList<>();
                for (Object pth : (List<Object>) q.get("paths")) {
                    Object o;
                    try { o = resolve((List<Object>) pth); } catch (Exception e) { o = null; }
                    out.add(o == null ? null : System.identityHashCode(o));
                }
                return out;
            }
            case "glog": {   // the display list: {"on": bool} switches logging; returns and clears the log
                if (q.get("on") != null) GLog.on = (Boolean) q.get("on");
                return GLog.take();
            }
            case "trace": {
                synchronized (Host.class) { List<Object> t = new ArrayList<>(Host.trace); Host.trace.clear(); return t; }
            }
            case "state": return state();
            case "spdump": Files.write(new File((String) q.get("path")).toPath(), Host.scratchpad); return Host.scratchpad.length;
            case "sp": {   // read scratchpad bytes as hex
                int pos = ((Number) q.get("pos")).intValue(), len = ((Number) q.get("len")).intValue();
                StringBuilder b = new StringBuilder();
                for (int i = pos; i < pos + len && i < Host.scratchpad.length; i++) b.append(String.format("%02x", Host.scratchpad[i] & 255));
                return b.toString();
            }
            case "audio": {
                List<Object> l = (List<Object>) q.get("complete_after");
                for (int i = 0; i < l.size() && i < Host.completeAfter.length; i++) Host.completeAfter[i] = ((Number) l.get(i)).intValue();
                return null;
            }
            case "softlabels": {   // the soft-key labels set since the last call (and clears them)
                synchronized (Host.class) {
                    List<Object> out = new ArrayList<>(Host.softLabels);
                    Host.softLabels.clear();
                    return out;
                }
            }
            case "quit": stopGame(); return null;
            default: throw new IllegalArgumentException("unknown op " + op);
        }
    }
    static int depth(Map<String, Object> q) { Object d = q.get("depth"); return d == null ? 6 : ((Number) d).intValue(); }

    static Map<String, Object> state() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("frame", Host.frame); m.put("parked", Host.parked); m.put("dead", Host.dead);
        m.put("death", Host.death == null ? null : Host.death.toString());
        m.put("clock", Clock.now);
        m.put("rng_draws", rng == null ? null : rng.draws);
        return m;
    }

    // ----------------------------------------------------------------- load
    static Object load(Map<String, Object> q) throws Exception {
        if (loader != null) return "already loaded";
        String jarPath = (String) q.get("jar"), spPath = (String) q.get("sp");
        Map<String, byte[]> entries = new HashMap<>();
        try (ZipInputStream z = new ZipInputStream(new FileInputStream(jarPath))) {
            ZipEntry e; byte[] buf = new byte[8192];
            while ((e = z.getNextEntry()) != null) {
                ByteArrayOutputStream bo = new ByteArrayOutputStream(); int n;
                while ((n = z.read(buf)) > 0) bo.write(buf, 0, n);
                entries.put(e.getName(), bo.toByteArray());
            }
        }
        Host.jar = entries;
        if (spPath != null) {
            byte[] sp = Files.readAllBytes(new File(spPath).toPath());
            int hdr = q.get("sp_header") == null ? 64 : ((Number) q.get("sp_header")).intValue();
            Host.spHeader = java.util.Arrays.copyOfRange(sp, 0, hdr);
            Host.scratchpad = java.util.Arrays.copyOfRange(sp, hdr, sp.length);
        }
        if (q.get("upconvert_v6") != null) Host.upconvertV6 = (Boolean) q.get("upconvert_v6");
        Object patch = q.get("sp_patch");   // {"offset": value} applied to the in-memory scratchpad only
        if (patch instanceof Map) for (Map.Entry<?, ?> e : ((Map<?, ?>) patch).entrySet())
            Host.scratchpad[Integer.parseInt(e.getKey().toString())] = (byte) ((Number) e.getValue()).intValue();
        Object a = q.get("args");
        if (a instanceof List) { List<?> l = (List<?>) a; Host.args = new String[l.size()]; for (int i = 0; i < l.size(); i++) Host.args[i] = String.valueOf(l.get(i)); }
        if (q.get("source_url") != null) Host.sourceURL = (String) q.get("source_url");
        loader = new GameLoader(entries, Oracle.class.getClassLoader());
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("classes", entries.keySet().stream().filter(k -> k.endsWith(".class")).count());
        r.put("scratchpad", Host.scratchpad.length);
        return r;
    }

    static ScriptedRandom rng;
    /** Replaces the game's Random (static field of type java.util.Random in class j). */
    static void seed(long s) throws Exception {
        rng = new ScriptedRandom(s);
        Class<?> j = cls("j");
        for (Field f : j.getDeclaredFields())
            if (Modifier.isStatic(f.getModifiers()) && f.getType() == java.util.Random.class) {
                f.setAccessible(true); f.set(null, rng);
            }
    }
    @SuppressWarnings("unchecked")
    static Object rngOp(Map<String, Object> q) throws Exception {
        if (q.get("seed") != null) seed(((Number) q.get("seed")).longValue());
        if (rng == null) seed(0);
        if (q.get("sequence") != null) {
            rng.script.clear(); rng.scriptPos = 0;
            for (Object o : (List<Object>) q.get("sequence")) rng.script.add(((Number) o).intValue());
        }
        if (q.get("log") != null) { rng.log = (Boolean) q.get("log"); rng.drawn.clear(); }
        if (Boolean.TRUE.equals(q.get("reset_count"))) { rng.draws = 0; rng.drawn.clear(); }
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("draws", rng.draws); m.put("script_left", rng.script.size() - rng.scriptPos);
        m.put("drawn", new ArrayList<Object>(rng.drawn));
        return m;
    }

    // ----------------------------------------------------------------- game
    static Object boot(Map<String, Object> q) throws Exception {
        if (game != null) throw new IllegalStateException("already booted");
        final Class<?> app = cls(q.get("main") == null ? "FFL" : (String) q.get("main"));
        seed(q.get("seed") == null ? 0L : ((Number) q.get("seed")).longValue());
        Host.runUntil = 0;
        game = new Thread(() -> {
            try {
                Object o = app.getDeclaredConstructor().newInstance();
                Method start = app.getMethod("start");
                start.invoke(o);
                synchronized (Host.lock) { Host.dead = true; Host.lock.notifyAll(); }
            } catch (Throwable t) {
                Throwable c = t; while (c.getCause() != null && c != c.getCause()) c = c.getCause();
                synchronized (Host.lock) { Host.dead = true; Host.death = c; Host.lock.notifyAll(); }
            }
        }, "ffl-game");
        game.setDaemon(true);
        game.start();
        waitParked();
        return state();
    }

    @SuppressWarnings("unchecked")
    static Object step(Map<String, Object> q) throws Exception {
        long n = q.get("frames") == null ? 1 : ((Number) q.get("frames")).longValue();
        // inputs: [[frame_offset, held_mask, [keys...]], ...] relative to the current frame
        Object in = q.get("input");
        if (in instanceof List) for (Object o : (List<Object>) in) {
            List<Object> e = (List<Object>) o;
            long f = Host.frame + ((Number) e.get(0)).longValue();
            if (e.size() > 1 && e.get(1) != null) Host.holdAt.put(f, ((Number) e.get(1)).intValue());
            if (e.size() > 2 && e.get(2) != null) {
                List<Object> ks = (List<Object>) e.get(2);
                int[] k = new int[ks.size()];
                for (int i = 0; i < k.length; i++) k[i] = ((Number) ks.get(i)).intValue();
                Host.pressAt.put(f, k);
            }
        }
        synchronized (Host.lock) {
            if (Host.dead) return state();
            Host.runUntil = Host.frame + n;
            Host.lock.notifyAll();
        }
        waitParked();
        return state();
    }
    static void waitParked() throws InterruptedException {
        synchronized (Host.lock) {
            long t0 = System.currentTimeMillis();
            while (!Host.dead && !(Host.parked && Host.frame == Host.runUntil)) {
                Host.lock.wait(1000);
                if (System.currentTimeMillis() - t0 > 600_000) throw new IllegalStateException("game thread did not reach the frame boundary");
            }
        }
    }
    static void stopGame() {
        if (game == null) return;
        synchronized (Host.lock) { Host.stopRequested = true; Host.lock.notifyAll(); }
    }

    static Object imageDump(com.nttdocomo.ui.Image im, String path) throws Exception {
        int w = im.getWidth(), h = im.getHeight();
        int[] px = com.nttdocomo.ui.Image.argbOf(im);
        java.awt.image.BufferedImage bi = new java.awt.image.BufferedImage(w, h, java.awt.image.BufferedImage.TYPE_INT_ARGB);
        bi.setRGB(0, 0, w, h, px, 0, w);
        javax.imageio.ImageIO.write(bi, "png", new File(path));
        return path;
    }

    static Object screenshot(String path) throws Exception {
        java.awt.image.BufferedImage im = new java.awt.image.BufferedImage(Host.SCREEN_W, Host.SCREEN_H, java.awt.image.BufferedImage.TYPE_INT_RGB);
        im.setRGB(0, 0, Host.SCREEN_W, Host.SCREEN_H, Host.screen, 0, Host.SCREEN_W);
        javax.imageio.ImageIO.write(im, "png", new File(path));
        return path;
    }

    // ------------------------------------------------------------ reflection
    static Class<?> cls(String name) throws ClassNotFoundException {
        if (loader == null) throw new IllegalStateException("load first");
        return Class.forName(name, true, loader);
    }
    static String desc(Class<?> c) {
        if (c.isArray()) return "[" + desc(c.getComponentType());
        if (c == int.class) return "I"; if (c == long.class) return "J"; if (c == short.class) return "S";
        if (c == byte.class) return "B"; if (c == boolean.class) return "Z"; if (c == char.class) return "C";
        if (c == float.class) return "F"; if (c == double.class) return "D"; if (c == void.class) return "V";
        return "L" + c.getName().replace('.', '/') + ";";
    }
    static String mdesc(Method m) {
        StringBuilder b = new StringBuilder("(");
        for (Class<?> p : m.getParameterTypes()) b.append(desc(p));
        return b.append(")").append(desc(m.getReturnType())).toString();
    }
    static Field field(Class<?> c, String spec) throws NoSuchFieldException {
        String name = spec, d = null;
        int k = spec.indexOf(':');
        if (k >= 0) { name = spec.substring(0, k); d = spec.substring(k + 1); }
        Field hit = null; int hits = 0;
        for (Class<?> x = c; x != null; x = x.getSuperclass())
            for (Field f : x.getDeclaredFields())
                if (f.getName().equals(name) && (d == null || desc(f.getType()).equals(d))) { if (hit == null) hit = f; hits++; }
        if (hit == null) throw new NoSuchFieldException(c.getName() + "." + spec);
        if (d == null && hits > 1) throw new NoSuchFieldException("ambiguous field " + c.getName() + "." + spec + " (give name:descriptor)");
        hit.setAccessible(true);
        return hit;
    }
    static Object staticByType(String cname, String d) throws Exception {
        Class<?> c = cls(cname);
        for (Field f : c.getDeclaredFields())
            if (Modifier.isStatic(f.getModifiers()) && desc(f.getType()).equals(d)) { f.setAccessible(true); return f.get(null); }
        return null;
    }

    /** Walks a path; returns the final value. */
    static Object resolve(List<Object> path) throws Exception {
        Object cur; int i;
        String head = (String) path.get(0);
        if (head.startsWith("@")) { cur = handles.get(head.substring(1)); i = 1; }
        else {
            Class<?> c = cls(head);
            if (path.size() == 1) return c;
            cur = field(c, (String) path.get(1)).get(null); i = 2;
        }
        for (; i < path.size(); i++) cur = stepInto(cur, path.get(i));
        return cur;
    }
    static Object stepInto(Object cur, Object key) throws Exception {
        if (cur == null) throw new NullPointerException("null along path at " + key);
        if (key instanceof Number) return Array.get(cur, ((Number) key).intValue());
        return field(cur.getClass(), (String) key).get(cur);
    }
    static void set(List<Object> path, Object value) throws Exception {
        if (path.size() == 2 && !((String) path.get(0)).startsWith("@")) {
            Field f = field(cls((String) path.get(0)), (String) path.get(1));
            assign(null, f, value);
            return;
        }
        Object parent = resolve(path.subList(0, path.size() - 1));
        Object key = path.get(path.size() - 1);
        if (key instanceof Number) {
            int idx = ((Number) key).intValue();
            Object old = Array.get(parent, idx);
            Class<?> ct = parent.getClass().getComponentType();
            Array.set(parent, idx, fromJson(value, ct, old));
        } else {
            assign(parent, field(parent.getClass(), (String) key), value);
        }
    }
    static void assign(Object owner, Field f, Object value) throws Exception {
        if (Modifier.isFinal(f.getModifiers())) {
            Object old = f.get(owner);
            if (old != null && old.getClass().isArray()) { fromJson(value, f.getType(), old); return; }   // in place
            throw new IllegalAccessException("final field " + f);
        }
        f.set(owner, fromJson(value, f.getType(), f.get(owner)));
    }

    /** JSON -> Java of type t; arrays and game objects are filled in place when {@code old} fits. */
    @SuppressWarnings("unchecked")
    static Object fromJson(Object v, Class<?> t, Object old) throws Exception {
        if (v instanceof Map && ((Map<String, Object>) v).containsKey("h")) return handles.get((String) ((Map<String, Object>) v).get("h"));
        if (v instanceof Map && ((Map<String, Object>) v).containsKey("path")) return resolve((List<Object>) ((Map<String, Object>) v).get("path"));
        if (v == null) return null;
        if (t == int.class || t == Integer.class) return ((Number) v).intValue();
        if (t == long.class || t == Long.class) return ((Number) v).longValue();
        if (t == short.class || t == Short.class) return ((Number) v).shortValue();
        if (t == byte.class || t == Byte.class) return ((Number) v).byteValue();
        if (t == boolean.class || t == Boolean.class) return v instanceof Boolean ? v : ((Number) v).intValue() != 0;
        if (t == char.class || t == Character.class) return (char) ((Number) v).intValue();
        if (t == float.class || t == Float.class) return ((Number) v).floatValue();
        if (t == double.class || t == Double.class) return ((Number) v).doubleValue();
        if (t == String.class) return v.toString();
        if (t.isArray()) {
            List<Object> l = (List<Object>) v;
            Object arr = (old != null && Array.getLength(old) == l.size()) ? old : Array.newInstance(t.getComponentType(), l.size());
            for (int i = 0; i < l.size(); i++) {
                Object prev = Array.get(arr, i);
                Array.set(arr, i, fromJson(l.get(i), t.getComponentType(), prev));
            }
            return arr;
        }
        if (v instanceof Map) {
            Map<String, Object> m = (Map<String, Object>) v;
            Object obj = old;
            if (obj == null) {
                String cn = m.get("__class") != null ? (String) m.get("__class") : t.getName();
                java.lang.reflect.Constructor<?> k = cls(cn).getDeclaredConstructor();
                k.setAccessible(true);
                obj = k.newInstance();
            }
            for (Map.Entry<String, Object> e : m.entrySet()) {
                if (e.getKey().startsWith("__")) continue;
                Field f = field(obj.getClass(), e.getKey());
                assign(obj, f, e.getValue());
            }
            return obj;
        }
        throw new IllegalArgumentException("cannot convert " + v + " to " + t);
    }

    static boolean isGameClass(Class<?> c) { return c.getClassLoader() == loader; }

    static Object toJson(Object v, int depth) { return toJson(v, depth, new IdentityHashMap<>()); }
    static Object toJson(Object v, int depth, IdentityHashMap<Object, Boolean> seen) {
        if (v == null || v instanceof Number || v instanceof Boolean || v instanceof String) return v;
        if (v instanceof Character) return (int) (Character) v;
        if (v instanceof Class) return "<class " + ((Class<?>) v).getName() + ">";
        Class<?> c = v.getClass();
        if (c.isArray()) {
            if (depth <= 0) return "<array " + desc(c) + " len=" + Array.getLength(v) + ">";
            List<Object> l = new ArrayList<>();
            int n = Array.getLength(v);
            for (int i = 0; i < n; i++) l.add(toJson(Array.get(v, i), depth - 1, seen));
            return l;
        }
        if (isGameClass(c)) {
            if (seen.containsKey(v)) return "<cycle " + c.getName() + ">";
            if (depth <= 0) return "<" + c.getName() + ">";
            seen.put(v, true);
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("__class", c.getName());
            for (Field f : c.getDeclaredFields()) {
                if (Modifier.isStatic(f.getModifiers())) continue;
                f.setAccessible(true);
                try { m.put(f.getName() + ":" + desc(f.getType()), toJson(f.get(v), depth - 1, seen)); } catch (IllegalAccessException e) { }
            }
            seen.remove(v);
            return m;
        }
        return "<" + c.getSimpleName() + ">";
    }
    static Map<String, Object> statics(String cname, int depth) throws Exception {
        Class<?> c = cls(cname);
        Map<String, Object> m = new LinkedHashMap<>();
        for (Field f : c.getDeclaredFields()) {
            if (!Modifier.isStatic(f.getModifiers())) continue;
            f.setAccessible(true);
            m.put(f.getName() + ":" + desc(f.getType()), toJson(f.get(null), depth));
        }
        return m;
    }

    @SuppressWarnings("unchecked")
    static Object call(Map<String, Object> q) throws Exception {
        Class<?> c = cls((String) q.get("cls"));
        String name = (String) q.get("name"), d = (String) q.get("desc");
        Method m = null;
        for (Method x : c.getDeclaredMethods()) if (x.getName().equals(name) && (d == null || mdesc(x).equals(d))) { m = x; break; }
        if (m == null) throw new NoSuchMethodException(c.getName() + "." + name + d);
        m.setAccessible(true);
        List<Object> args = q.get("args") == null ? new ArrayList<>() : (List<Object>) q.get("args");
        Class<?>[] pt = m.getParameterTypes();
        Object[] a = new Object[pt.length];
        for (int i = 0; i < pt.length; i++) a[i] = fromJson(args.get(i), pt[i], null);
        Object self = null;
        if (!Modifier.isStatic(m.getModifiers())) self = fromJson(q.get("self"), c, null);
        Object r;
        try { r = m.invoke(self, a); }
        catch (java.lang.reflect.InvocationTargetException e) { throw new RuntimeException("game exception: " + e.getCause(), e.getCause()); }
        if (q.get("store") != null) handles.put((String) q.get("store"), r);
        Map<String, Object> res = new LinkedHashMap<>();
        res.put("ret", toJson(r, depth(q)));
        if (q.get("args_out") != null) {   // read back argument objects (arrays / game objects mutated in place)
            List<Object> outs = new ArrayList<>();
            for (Object o : a) outs.add(toJson(o, depth(q)));
            res.put("args", outs);
        }
        return res;
    }
}
