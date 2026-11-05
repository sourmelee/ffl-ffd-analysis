"""Combine seam-review witnesses without installing recipes or counting dumps as layouts."""
from copy import deepcopy
import json
from pathlib import Path


def read_reports(paths):
    reports = []
    for path in paths:
        text = Path(path).read_text(encoding="utf-8-sig")
        values = [json.loads(line) for line in text.splitlines() if line.strip()] if Path(path).suffix.lower() == ".jsonl" else [json.loads(text)]
        for value in values:
            if not isinstance(value,dict) or value.get("schema") != "fforacle-seam-review-v1":
                raise ValueError(f"{Path(path).name}: select exported seam reviews (.json or .jsonl)")
            reports.append(value)
    return reports


def combine_reports(reports):
    """Content agreement remains a coordinate hypothesis, not historical confirmation."""
    targets, duplicates, seen, incompatible = {}, 0, set(), 0
    for report in reports:
        if not isinstance(report,dict) or report.get("schema") != "fforacle-seam-review-v1":
            raise ValueError("Unsupported seam-review schema")
        if report.get("crop_fingerprint") != "rgba-transparent-rgb-zero-v1" or not report.get("layout_signature"):
            incompatible += 1
            continue
        pair = tuple(report[k] for k in ("mobile_sha256","android_sha256","mobile_layer","android_layer"))
        # Repeated exports do not manufacture corroboration. Different snapshots
        # are retained so their port pixels can reveal incompatible review inputs.
        snapshot = tuple((tuple(g["target"]),tuple(g["target_cell"]),tuple(sorted(g["crop_sha256"].items())),g["status"],
            g.get("conflict"),g.get("animated"),g.get("animation_unknown"),
            tuple(s.get("action") for s in (g.get("provenance") or {}).get("history",[])),
            tuple((g.get("provenance") or {}).get("warnings",[]))) for g in report["correspondences"])
        identity = pair, snapshot, report.get("event_evidence","unavailable")
        if identity in seen:
            duplicates += 1
            continue
        seen.add(identity)
        layout = tuple(report["dimensions"]), report["layout_signature"]
        for group in report["correspondences"]:
            key = tuple(group["target"]), tuple(group["target_cell"])
            target = targets.setdefault(key,{"target":group["target"],"cell":group["target_cell"],
                "donors":{},"port_snapshots":set(),"statuses":set(),"blockers":set(),"witnesses":[]})
            target["port_snapshots"].add(group["crop_sha256"].get("port"))
            target["statuses"].add(group["status"])
            visible = group.get("crop_visible",{})
            if not visible.get("android"):
                target["blockers"].add("Android reference transparent or unavailable")
            if group.get("conflict"):
                target["blockers"].add("conflicting coordinate witnesses within a pair")
            if group.get("animated") or group.get("animation_unknown"):
                target["blockers"].add("animation detected or metadata unknown")
            provenance = group.get("provenance") or {}
            history = provenance.get("history",[])
            if any(s.get("action") == "Forced Android cell" or "remap" in s.get("action","").lower() for s in history) or provenance.get("warnings"):
                target["blockers"].add("existing authored cell edit or converter warning")
            witness = {k:report[k] for k in ("mobile","android","mobile_sha256","android_sha256","mobile_layer","android_layer","dimensions","layout_signature")}
            witness.update(positions=deepcopy(group["positions"]),status=group["status"])
            witness["event_evidence"]=report.get("event_evidence","unavailable")
            target["witnesses"].append(witness)
            if not visible.get("mobile") or not group["crop_sha256"].get("mobile"):
                target["blockers"].add("native Mobile witness unavailable or transparent")
                continue
            digest = group["crop_sha256"]["mobile"]
            donor = target["donors"].setdefault(digest,{"pixel_sha256":digest,"origins":{},"layouts":set(),"maps":set(),
                "events":{"agree":set(),"differ":set(),"unavailable":set()}})
            donor["layouts"].add(layout)
            donor["maps"].add(report["android"])
            label=report.get("event_evidence","unavailable")
            donor["events"][label if label in donor["events"] else "unavailable"].add(layout)
            source = group["source"]
            origin = source.get("chapter"),source.get("cpk_entry"),source.get("palette"),tuple(group["source_cell"])
            donor["origins"][origin] = {"source":deepcopy(source),"cell":deepcopy(group["source_cell"])}
    rows = []
    for target in targets.values():
        donors = []
        for donor in target["donors"].values():
            donors.append({"pixel_sha256":donor["pixel_sha256"],"origins":list(donor["origins"].values()),
                "distinct_layouts":len(donor["layouts"]),"android_records":len(donor["maps"]),
                "event_agreement_layouts":len(donor["events"]["agree"]),"event_difference_layouts":len(donor["events"]["differ"]),
                "event_unavailable_layouts":len(donor["events"]["unavailable"])})
        conflict = len(donors)>1
        if conflict:
            target["blockers"].add("different native donor pixels across maps")
        if len(target["port_snapshots"])>1:
            target["blockers"].add("different port snapshots; re-export after a common refresh")
        support = donors[0]["distinct_layouts"] if len(donors)==1 else 0
        eligible = ("port gap" in target["statuses"] and len(donors)==1 and support>=2 and not target["blockers"])
        state = ("consistent gap proposal" if eligible else "blocked / review" if target["blockers"] else
                 "single-layout gap" if "port gap" in target["statuses"] else
                 "unavailable / review" if any("unavailable" in state for state in target["statuses"]) else "no gap repair needed")
        rows.append({"target":target["target"],"cell":target["cell"],"status":state,
            "reviewed":False,"donors":donors,"blockers":sorted(target["blockers"]),
            "port_crop_sha256":sorted(target["port_snapshots"],key=lambda v:v or ""),
            "port_statuses":sorted(target["statuses"]),"witnesses":target["witnesses"]})
    rows.sort(key=lambda row:(row["status"]!="consistent gap proposal",row["target"],row["cell"]))
    return {"schema":"fforacle-reconstruction-review-v1","reports_used":len(seen),"duplicate_exports_ignored":duplicates,
        "older_reports_skipped":incompatible,"destinations":rows,
        "policy":"Coordinate hypotheses only. Repeated dumps do not add distinct layouts. No recipe or mapping is installed."}


def validate_sources(reports, catalogue):
    from .seam_analysis import native_planes, repetition
    for report in reports:
        for platform in ("mobile","android"):
            record = catalogue.records.get(report[platform])
            if record is None or record.raw_hash != report[platform+"_sha256"]:
                raise ValueError("Review sources are not loaded or have changed. Re-export the review from the current sources.")
        if report.get("layout_signature"):
            record = catalogue.records[report["mobile"]]
            native, planes = native_planes(record)
            layer = report["mobile_layer"]
            if (list(report["dimensions"]) != [native["w"],native["h"]] or not 0<=layer<len(planes)
                    or planes[layer] is None or repetition([planes[layer]]) != report["layout_signature"]):
                raise ValueError("Review layout fingerprint no longer matches the loaded Mobile plane")
            android, android_planes = native_planes(catalogue.records[report["android"]])
            android_layer = report["android_layer"]
            if ([android["w"],android["h"]] != report["dimensions"] or not 0<=android_layer<len(android_planes)
                    or android_planes[android_layer] is None or len(android_planes[android_layer]) != android["w"]*android["h"]):
                raise ValueError("Review Android dimensions or layer no longer match the loaded plane")
            if report.get("exact_layer_repetition") and repetition([android_planes[android_layer]]) != report["layout_signature"]:
                raise ValueError("Review Android repetition layout no longer matches its claimed alignment")


def validate_snapshots(reports, data, provider):
    """Reject stale graphics/recipes even when the map record itself is unchanged."""
    from .seam_analysis import crop_fingerprint
    from .cell_inspection import crop_tile
    from ..sprites.mobile_tile_to_android import make_source_provider, load_android_mc_png
    native=make_source_provider(data.sp_slots,getattr(data,"sp_paths",{}))
    sources,ports,references={}, {}, {}
    for report in reports:
        if report.get("crop_fingerprint") != "rgba-transparent-rgb-zero-v1":continue
        for group in report["correspondences"]:
            source=group["source"];col,row=group["source_cell"]
            key=(source["chapter"],source["cpk_entry"],source.get("palette",0),col,row)
            if key not in sources:
                image=native(*key[:3]);crop=None
                if image and col>=0 and row>=0 and (col+1)*16<=image.width and (row+1)*16<=image.height:
                    crop=image.crop((col*16,row*16,col*16+16,row*16+16))
                sources[key]=crop_fingerprint(crop)
            target=tuple(group["target"]);cell=tuple(group["target_cell"]);port_key=target,cell
            if port_key not in ports:
                sheet=provider(*target);trace=getattr(provider,"provenance",{}).get(target)
                details=trace.describe(*cell) if trace else None
                crop=details["image"] if details else crop_tile(sheet,cell[1]*(sheet.width//32)+cell[0],32) if sheet else None
                ports[port_key]=(crop_fingerprint(crop),tuple(s.get("action") for s in details["history"]) if details else (),
                                 tuple(details["warnings"]) if details else ())
            reference=tuple(group.get("android_reference_target",target));ref_key=reference,group["target_tile"]
            if ref_key not in references:
                image=load_android_mc_png(data.obb_files or {},*reference)
                if image is None and reference[1]!=0:image=load_android_mc_png(data.obb_files or {},reference[0],0)
                references[ref_key]=crop_fingerprint(crop_tile(image,group["target_tile"],32 if image is None or image.width>=512 else 16))
            provenance=group.get("provenance") or {}
            expected_actions=tuple(s.get("action") for s in provenance.get("history",[]))
            if (sources[key] != group["crop_sha256"]["mobile"] or ports[port_key][0] != group["crop_sha256"]["port"]
                    or references[ref_key] != group["crop_sha256"]["android"] or ports[port_key][1] != expected_actions
                    or ports[port_key][2] != tuple(provenance.get("warnings",[]))):
                raise ValueError("Graphics or authored cell edits changed. Refresh Maps and re-export these reviews before combining them.")


def open_combined_review(checker):
    from ..gui_stub import tk,ttk,ScrolledText,filedialog,messagebox
    paths = filedialog.askopenfilenames(parent=checker.window,title="Combine exported seam reviews",
        filetypes=[("Seam reviews","*.json *.jsonl")])
    if not paths:
        return
    try:
        reports=read_reports(paths)
        validate_sources(reports,checker.maps.catalogue)
        validate_snapshots(reports,checker.maps.data,checker.maps.mobile_tile_provider())
        combined=combine_reports(reports)
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
        messagebox.showerror("Cannot combine reviews",str(exc),parent=checker.window)
        return
    win=tk.Toplevel(checker.window);win.title("Reconstruction evidence across maps");win.geometry("1100x700");win.minsize(850,550)
    eligible=sum(row["status"]=="consistent gap proposal" for row in combined["destinations"])
    ttk.Label(win,text=f"{eligible} consistent gap proposals · {combined['reports_used']} distinct review snapshots · "
        f"{combined['duplicate_exports_ignored']} duplicate exports ignored · {combined['older_reports_skipped']} older reviews skipped. "
        "No suggestions are installed; matching pixels across layouts remain evidence for review.",wraplength=1000).pack(fill="x",padx=12,pady=10)
    search=ttk.Frame(win);search.pack(fill="x",padx=12,pady=(0,6))
    ttk.Label(search,text="Filter destination, donor or review reason:").pack(side="left")
    query=tk.StringVar();ttk.Entry(search,textvariable=query).pack(side="left",fill="x",expand=True,padx=8)
    bottom=ttk.Frame(win);bottom.pack(side="bottom",fill="x",padx=12,pady=10)
    details=ScrolledText(win,height=12,wrap="word");details.pack(side="bottom",fill="x",padx=12,pady=8)
    holder=ttk.Frame(win);holder.pack(fill="both",expand=True,padx=12)
    tree=checker._tree(holder,(("target","Destination",150),("state","Review status",210),("layouts","Layouts / event agreement",160),
        ("source","Native donor origins",550)),height=12)
    def populate(*_):
        tree.delete(*tree.get_children())
        for i,row in enumerate(combined["destinations"]):
            origins=[f"{o['source']['chapter']} cpk{o['source']['cpk_entry']} palette {o['source']['palette']} {tuple(o['cell'])}" for d in row['donors'] for o in d['origins']]
            values=(f"mc{row['target'][0]}_{row['target'][1]} {tuple(row['cell'])}",row["status"],
                    " / ".join(f"{d['distinct_layouts']} / {d['event_agreement_layouts']}" for d in row['donors']),"; ".join(origins))
            haystack=(" ".join(values)+" "+" ".join(row['blockers'])).casefold()
            if all(term in haystack for term in query.get().casefold().split()):
                tree.insert("","end",iid=str(i),values=values)
    query.trace_add("write",populate);populate()
    def select(_event=None):
        if tree.selection():
            row=combined["destinations"][int(tree.selection()[0])]
            details.delete("1.0","end");details.insert("1.0",json.dumps(row,indent=2,ensure_ascii=False))
    tree.bind("<<TreeviewSelect>>",select)
    def export():
        try:
            validate_sources(reports,checker.maps.catalogue)
            validate_snapshots(reports,checker.maps.data,checker.maps.mobile_tile_provider())
            path=filedialog.asksaveasfilename(parent=win,title="Export combined reconstruction evidence",defaultextension=".json",filetypes=[("JSON review","*.json")])
            if path:Path(path).write_text(json.dumps(combined,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
            messagebox.showerror("Export failed",str(exc),parent=win)
    ttk.Button(bottom,text="Export combined evidence…",command=export).pack(side="left")
    ttk.Button(bottom,text="Close",command=win.destroy).pack(side="right")
    return win
