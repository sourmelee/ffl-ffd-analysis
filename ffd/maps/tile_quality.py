"""Palette-tolerant interior comparisons; review evidence, never donor identity."""
import numpy as np
from PIL import Image


def tile_structure(native, port):
    if native is None or port is None:
        return {"metric":"rgba16-color-partition-ari-v1","classification":"reference unavailable","review":False}
    def pixels(image):
        a=np.array(image.convert("RGBA").resize((16,16),Image.Resampling.NEAREST))
        a[a[:,:,3]==0,:3]=0
        return a
    a,b=pixels(native),pixels(port)
    def labels(array):
        _,first,inverse=np.unique(array.reshape(-1,4),axis=0,return_index=True,return_inverse=True)
        ranks=np.empty(len(first),dtype=int)
        ranks[np.argsort(first)]=np.arange(len(first))
        return ranks[inverse.reshape(-1)].reshape(16,16),len(first)
    la,colors=labels(a);lb,_=labels(b)
    # Adjusted Rand agreement compares the spatial colour partition without
    # assigning meaning to RGB values or palette indices. No sklearn dependency.
    contingency=np.zeros((int(la.max())+1,int(lb.max())+1),dtype=np.int64)
    np.add.at(contingency,(la.ravel(),lb.ravel()),1)
    choose2=lambda values:float(np.sum(values*(values-1)/2))
    same=choose2(contingency);rows=choose2(contingency.sum(axis=1));cols=choose2(contingency.sum(axis=0))
    expected=rows*cols/(256*255/2);maximum=(rows+cols)/2
    agreement=(same-expected)/(maximum-expected) if maximum>expected else 1.0
    partition=max(0.0,min(1.0,1-agreement))
    def boundaries(array):
        return np.concatenate((np.any(array[:,1:]!=array[:,:-1],axis=2).ravel(),
                               np.any(array[1:]!=array[:-1],axis=2).ravel()))
    boundary=float(np.mean(boundaries(a)!=boundaries(b)))
    alpha=float(np.abs(a[:,:,3].astype(float)-b[:,:,3]).mean()/255)
    visible=bool(a[:,:,3].any())
    informative=visible and 1<colors<205
    exact=bool(np.array_equal(a,b))
    topology=bool(np.array_equal(la,lb) and np.array_equal(a[:,:,3],b[:,:,3]))
    review=visible and (alpha>.02 or (informative and (boundary>.10 or partition>.15) and not topology))
    af,bf=a.astype(float)/255,b.astype(float)/255
    af[:,:,:3]*=af[:,:,3:4];bf[:,:,:3]*=bf[:,:,3:4]
    classification=("same native pixels" if exact else "native reference transparent" if not visible else
                    "alpha differs" if alpha>.02 else "low-information pattern" if not informative else
                    "color pattern agrees; colors may differ" if topology else
                    "interior color pattern differs" if review else "small interior difference")
    return {"metric":"rgba16-color-partition-ari-v1","classification":classification,"review":review,"informative":informative,
            "same_pixels":exact,"same_palette_topology":topology,"alpha_difference":alpha,
            "color_boundary_difference":boundary,"color_partition_difference":partition,
            "premultiplied_color_difference":float(np.abs(af-bf).mean())}
