package fforacle.jvm;

import java.util.ArrayList;
import java.util.List;

/**
 * Replacement for the game's java.util.Random (FFL draws every random number
 * through one static Random in class j). Seeded mode reproduces
 * java.util.Random exactly; scripted mode returns the given nextInt() values
 * first. Every draw is counted and, optionally, logged.
 */
public final class ScriptedRandom extends java.util.Random {
    final List<Integer> script = new ArrayList<>();
    int scriptPos = 0;
    public long draws = 0;
    public boolean log = false;
    public final List<Integer> drawn = new ArrayList<>();
    public ScriptedRandom(long seed) { super(seed); }
    @Override public int nextInt() {
        int v = scriptPos < script.size() ? script.get(scriptPos++) : super.nextInt();
        draws++;
        if (log) drawn.add(v);
        return v;
    }
    @Override public int nextInt(int bound) {
        draws++;
        int v = scriptPos < script.size() ? Math.floorMod(script.get(scriptPos++), bound) : super.nextInt(bound);
        if (log) drawn.add(v);
        return v;
    }
}
