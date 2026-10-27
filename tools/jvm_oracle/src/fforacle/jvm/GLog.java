package fforacle.jvm;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * The display list: while {@link #on}, every DoJa drawing call the game makes (Graphics 2D and
 * 3D) is appended as [target, call, args...] — images and textures by their oracle tag (or
 * "img:WxH" / "tex:N" untagged), floats as their raw bit patterns in hex. Read and cleared by
 * the oracle's "glog" op. Presentation independent: nothing here depends on how the stand-in
 * rasterises.
 */
public final class GLog {
    public static boolean on;
    public static final List<Object> log = new ArrayList<>();

    private GLog() { }

    public static void add(Object... e) {
        if (on) log.add(new ArrayList<>(Arrays.asList(e)));
    }

    public static String img(com.nttdocomo.ui.Image im) { return com.nttdocomo.ui.Image.tagOf(im); }

    public static int alpha(com.nttdocomo.ui.Image im) { return com.nttdocomo.ui.Image.alphaOf(im); }

    public static String f(float v) { return String.format("%08x", Float.floatToRawIntBits(v)); }

    public static List<Object> fs(float[] v) {
        List<Object> l = new ArrayList<>();
        if (v != null) for (float x : v) l.add(f(x));
        return l;
    }

    public static List<Object> is(int[] v) {
        List<Object> l = new ArrayList<>();
        if (v != null) for (int x : v) l.add(x);
        return l;
    }

    public static List<Object> take() {
        List<Object> l = new ArrayList<>(log);
        log.clear();
        return l;
    }
}
