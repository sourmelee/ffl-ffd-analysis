package fforacle.jvm;

/**
 * Virtual time for the original game: work takes zero time, sleep() advances
 * the clock by exactly the requested milliseconds. With the game's 15 fps
 * pacing every frame therefore lasts 1000/15 = 66 ms of game time.
 */
public final class Clock {
    static volatile long now = 1_300_000_000_000L;   // arbitrary fixed epoch (2011)
    public static long currentTimeMillis() { return now; }
    public static void sleep(long ms) { if (ms > 0) now += ms; }
    public static void yield() { }
    public static void gc() { }
}
