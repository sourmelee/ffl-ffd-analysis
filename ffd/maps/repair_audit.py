"""Static Android-baseline audit of a draft on all supplied map contexts.

Context and providers are supplied by the real renderer. This does not infer a
Mobile counterpart, execute animation, or establish historical donor identity.
"""
from PIL import Image
from .cell_inspection import crop_tile
from .seam_analysis import crop_fingerprint,edge_contrast


def context_signature(direction, images):
    return (direction,)+tuple(crop_fingerprint(im.resize((32,32),Image.Resampling.NEAREST)) if im is not None else None for im in images)


def audit_change(records_and_contexts, before_provider, after_provider, android_provider,
                 target, changed_tiles, *, known_contexts=(), threshold=.08):
    if not 0<=threshold<=1:raise ValueError("Threshold must be between 0 and 1")
    target=tuple(target);changed_tiles=set(changed_tiles);known_contexts=set(known_contexts)
    blank=Image.new('RGBA',(32,32));crops={};patterns={};affected=[];adjacent={}
    for record,context in records_and_contexts:
        if context.get('map_key')!=record.key:raise ValueError("Stale map context")
        parsed=context['parsed'];w,h=parsed['w'],parsed['h'];uses=0;boundaries=0
        for layer,plane in enumerate(parsed['layers']):
            if not plane:continue
            if len(plane)!=w*h:raise ValueError("Incomplete map plane")
            cells=[]
            for mc,hb,tile in plane:
                if hb==0 and tile==0:
                    cells.append(None);continue
                reference=context['resolve_cell'](mc,hb)
                actual=context.get('overrides',{}).get(reference,reference)
                cells.append((tuple(reference),tuple(actual),tile))
            touched={i for i,cell in enumerate(cells) if cell is not None and cell[1]==target and cell[2] in changed_tiles}
            uses+=len(touched)
            if not touched:continue
            def material(cell):
                if cell is None:return (blank,blank,blank)
                if cell not in crops:
                    reference,actual,tile=cell;android=android_provider(*reference)
                    before=before_provider(*actual);after=after_provider(*actual)
                    crops[cell]=(crop_tile(android,tile,32 if android is None or android.width>=512 else 16),
                                 crop_tile(before,tile,32),crop_tile(after,tile,32))
                return crops[cell]
            for i,left in enumerate(cells):
                for direction,j in (('right',i+1),('down',i+w)):
                    if j>=w*h or (direction=='right' and i%w==w-1) or not ({i,j}&touched):continue
                    boundaries+=1;ar,br,cr=material(left);ao,bo,co=material(cells[j])
                    images=(ar,ao,br,bo,cr,co);key=context_signature(direction,images)
                    endpoints=[]
                    for number,cell,reference,before,after in ((i,left,ar,br,cr),(j,cells[j],ao,bo,co)):
                        if cell is None:
                            endpoints.append({'clear':True});continue
                        ref,actual,tile=cell
                        gap=(reference is not None and reference.getchannel('A').getbbox() is not None
                             and before is not None and before.getchannel('A').getbbox() is None
                             and after is not None and after.getchannel('A').getbbox() is None)
                        endpoints.append({'reference':list(ref),'target':list(actual),'tile':tile,'unfilled_reference_art':gap})
                        if gap and number not in touched:
                            entry=adjacent.setdefault((actual,tile),{})
                            entry[record.key,layer,number]={'map':record.key,'map_sha256':record.raw_hash,'layer':layer,'cell':[number%w,number//w]}
                    if key not in patterns:
                        scores={name:edge_contrast(a,b,direction) for name,a,b in (('android',ar,ao),('before',br,bo),('draft',cr,co))}
                        available=all(v is not None for v in scores.values())
                        was=available and scores['before']>scores['android'] and scores['before']-scores['android']>=threshold
                        now=available and scores['draft']>scores['android'] and scores['draft']-scores['android']>=threshold
                        patterns[key]={'direction':direction,'scores':scores,'reference_available':available,
                            'introduced_flag':bool(available and now and not was),'removed_flag':bool(available and was and not now),
                            'same_graphics_as_matched_sample':key in known_contexts,'occurrences':[]}
                    patterns[key]['occurrences'].append({'map':record.key,'map_sha256':record.raw_hash,'layer':layer,
                                                        'cell':[i%w,i//w],'endpoints':endpoints})
        if uses:affected.append({'map':record.key,'tile_uses':uses,'boundaries':boundaries})
    return {'schema':'fforacle-static-draft-audit-v1','target':list(target),'changed_tiles':sorted(changed_tiles),
        'threshold':threshold,'affected_records':affected,'boundary_patterns':list(patterns.values()),
        'unfilled_adjacent_art':[{'target':list(key[0]),'tile':key[1],'occurrences':list(rows.values())} for key,rows in sorted(adjacent.items())],
        'policy':'Android-only static boundary comparison. Equivalent graphics are not independent map confirmations; animation and composite scenes are not simulated.'}
