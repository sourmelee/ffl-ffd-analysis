package fforacle.jvm;

import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.List;

/**
 * Minimal class-file constant-pool rewriter. Re-points selected static
 * Methodref entries (System.currentTimeMillis, Thread.sleep, Thread.yield,
 * System.gc) at {@code fforacle/jvm/Clock} so the original game runs on
 * virtual time. Only the Methodref's class index changes; no bytecode is
 * touched, so the class verifies exactly as before.
 */
final class Patcher {
    static final String CLOCK = "fforacle/jvm/Clock";
    static final String[][] REDIRECT = {
        {"java/lang/System", "currentTimeMillis", "()J"},
        {"java/lang/System", "gc", "()V"},
        {"java/lang/Thread", "sleep", "(J)V"},
        {"java/lang/Thread", "yield", "()V"},
    };

    static byte[] patch(byte[] cls) throws IOException {
        ByteBuffer in = ByteBuffer.wrap(cls);
        int magic = in.getInt();
        if (magic != 0xCAFEBABE) throw new IOException("not a class file");
        int minor = in.getShort() & 0xffff, major = in.getShort() & 0xffff;
        int count = in.getShort() & 0xffff;
        int poolStart = in.position();
        int[] tag = new int[count], a = new int[count], b = new int[count], off = new int[count];
        String[] utf = new String[count];
        for (int i = 1; i < count; i++) {
            off[i] = in.position();
            int t = in.get() & 0xff;
            tag[i] = t;
            switch (t) {
                case 1: { int len = in.getShort() & 0xffff; byte[] s = new byte[len]; in.get(s); utf[i] = new String(s, "UTF-8"); break; }
                case 3: case 4: in.getInt(); break;
                case 5: case 6: in.getLong(); i++; break;
                case 7: case 8: case 16: a[i] = in.getShort() & 0xffff; break;
                case 9: case 10: case 11: case 12: case 18:
                    a[i] = in.getShort() & 0xffff; b[i] = in.getShort() & 0xffff; break;
                case 15: in.get(); in.getShort(); break;
                default: throw new IOException("bad constant tag " + t + " at " + i);
            }
        }
        int poolEnd = in.position();
        byte[] pool = java.util.Arrays.copyOfRange(cls, poolStart, poolEnd);
        List<Integer> hits = new ArrayList<>();
        for (int i = 1; i < count; i++) {
            if (tag[i] != 10) continue;
            int ci = a[i], nt = b[i];
            String owner = utf[a[ci]], name = utf[a[nt]], desc = utf[b[nt]];
            for (String[] r : REDIRECT)
                if (r[0].equals(owner) && r[1].equals(name) && r[2].equals(desc)) hits.add(i);
        }
        if (hits.isEmpty()) return cls;
        int utfIdx = count, clsIdx = count + 1;
        for (int i : hits) {               // class_index lives right after the tag byte
            int p = off[i] - poolStart + 1;
            pool[p] = (byte) (clsIdx >> 8); pool[p + 1] = (byte) clsIdx;
        }
        ByteArrayOutputStream bo = new ByteArrayOutputStream(cls.length + 64);
        DataOutputStream out = new DataOutputStream(bo);
        out.writeInt(magic); out.writeShort(minor); out.writeShort(major);
        out.writeShort(count + 2);
        out.write(pool);
        out.writeByte(1); out.writeUTF(CLOCK);
        out.writeByte(7); out.writeShort(utfIdx);
        out.write(cls, poolEnd, cls.length - poolEnd);
        out.flush();
        return bo.toByteArray();
    }
}
