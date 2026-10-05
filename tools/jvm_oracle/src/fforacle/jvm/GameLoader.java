package fforacle.jvm;

import java.util.Map;

/** Defines the jar's classes (patched for virtual time); everything else delegates. */
final class GameLoader extends ClassLoader {
    private final Map<String, byte[]> jar;
    GameLoader(Map<String, byte[]> jar, ClassLoader parent) { super(parent); this.jar = jar; }
    @Override protected synchronized Class<?> loadClass(String name, boolean resolve) throws ClassNotFoundException {
        Class<?> c = findLoadedClass(name);
        if (c == null) {
            byte[] b = jar.get(name.replace('.', '/') + ".class");
            if (b != null) {
                try { b = Patcher.patch(b); } catch (java.io.IOException e) { throw new ClassNotFoundException(name, e); }
                c = defineClass(name, b, 0, b.length);
            } else {
                return super.loadClass(name, resolve);
            }
        }
        if (resolve) resolveClass(c);
        return c;
    }
}
