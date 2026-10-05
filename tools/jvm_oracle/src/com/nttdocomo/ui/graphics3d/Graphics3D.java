package com.nttdocomo.ui.graphics3d;

import com.nttdocomo.ui.util3d.Transform;

public interface Graphics3D {
    void setTransform(Transform t);
    void setPerspectiveView(float a, float b, float c);
    void setFog(Fog f);
    void renderObject3D(DrawableObject3D o, Transform t);
    void flushBuffer();
}
