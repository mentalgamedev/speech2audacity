"""Optional audio quality report window. Does not alter approvals or audio automatically."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import queue
import threading
import tkinter as tk
from ui_theme import configure_tags, active_palette
from tkinter import ttk,filedialog,messagebox

from project import fingerprint
from quality import QualitySettings,inspect_audio,write_quality_csv,Cancelled
from timeline import load_settings,save_settings,settings_path


def show_quality(parent,data,get_snapshot,go_to,mark_review):
    window=tk.Toplevel(parent)
    window.configure(background=active_palette(parent).background)
    window.title("Speech4Games — Audio quality control")
    window.geometry("1160x740")
    window.minsize(850,550)
    window.transient(parent)
    window.grab_set()
    window.columnconfigure(0,weight=1)
    window.rowconfigure(4,weight=1)
    prefs_path=settings_path().with_name("quality.json")
    defaults=asdict(QualitySettings())
    saved=load_settings(prefs_path)
    values={k:tk.StringVar(value=saved.get(k,str(v))) for k,v in defaults.items()}
    status=tk.StringVar(value="Scan the source recording and current regions. No audio or approvals will change.")
    detail=tk.StringVar(value="Full-scale samples are measurable; silence, noise and edge warnings are heuristics.")
    filter_flags=tk.BooleanVar(value=True)
    state={"busy":False,"report":None,"snapshot":None,"cancel":None,"closed":False}
    results=queue.Queue()

    options=ttk.LabelFrame(window,text="Quality targets (dBFS unless specified)",padding=8)
    options.grid(row=0,column=0,sticky="ew",padx=10,pady=8)
    specs=(("near_peak","Near peak"),("activity","Activity threshold"),("quiet_speech","Quiet active RMS"),
           ("quiet_background","Quiet-window target"),("long_silence","Internal silence (s)"),("level_delta","Level difference (dB)"),
           ("sample_rate","Sample rate (0=off)"),("channels","Channels (0=off)"),("bits","Bits (0=off)"))
    for i,(key,label) in enumerate(specs):
        row,col=divmod(i,3)
        ttk.Label(options,text=label).grid(row=row,column=col*2,sticky="w",padx=4,pady=3)
        ttk.Entry(options,textvariable=values[key],width=9).grid(row=row,column=col*2+1,sticky="w",padx=(4,14))
    ttk.Label(window,textvariable=status,wraplength=1080,padding=(10,4)).grid(row=1,column=0,sticky="ew")
    progress=ttk.Progressbar(window,mode="determinate",maximum=100)
    progress.grid(row=2,column=0,sticky="ew",padx=10,pady=3)
    controls=ttk.Frame(window,padding=10)
    controls.grid(row=3,column=0,sticky="ew")
    frame=ttk.Frame(window,padding=(10,0))
    frame.grid(row=4,column=0,sticky="nsew")
    frame.columnconfigure(0,weight=1)
    frame.rowconfigure(0,weight=1)
    table=ttk.Treeview(frame,columns=("name","state","peak","rms","rails","silence","flags"),show="headings",selectmode="browse")
    for key,label,width in (("name","Expected filename",160),("state","Review state",100),("peak","Peak dBFS",80),
                             ("rms","Active RMS",85),("rails","Full-scale",80),("silence","Silence (s)",90),("flags","Warnings",430)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key in ("name","flags"))
    table.grid(row=0,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(frame,orient="vertical",command=table.yview)
    scroll.grid(row=0,column=1,sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    configure_tags(table)
    ttk.Label(window,textvariable=detail,wraplength=1080,padding=10).grid(row=5,column=0,sticky="ew")
    actions=ttk.Frame(window,padding=10)
    actions.grid(row=6,column=0,sticky="ew")

    def selection():
        chosen=table.selection()
        if not chosen or state["report"] is None:return None
        return state["report"].takes[int(chosen[0])]

    def buttons():
        busy=state["busy"]
        has=state["report"] is not None
        selected=selection()
        scan_button.configure(state="disabled" if busy else "normal")
        cancel_button.configure(state="normal" if busy else "disabled")
        report_button.configure(state="normal" if has and not busy else "disabled")
        go_button.configure(state="normal" if selected and not busy else "disabled")
        review_button.configure(state="normal" if selected and selected.state!="Missing" and not busy else "disabled")

    def fmt(x):
        return "—" if x is None else f"{x:.1f}"

    def show_detail(_event=None):
        t=selection()
        if t is None:
            detail.set("Select a take for details. Warnings are not automatic rejection criteria.")
        else:
            m=t.metrics
            extra=(f"Overall RMS {fmt(m.rms)} dBFS · {m.quiet_fraction*100:.1f}% quiet windows · "
                   f"character median difference {fmt(t.level_difference)} dB") if m else "No valid sample range."
            detail.set(f"{t.name} · {t.start:.3f}–{t.end:.3f}s · {extra}\n"
                       + ("; ".join(t.flags) if t.flags else "No configured warnings"))
        buttons()

    def refresh(*_):
        table.delete(*table.get_children())
        report=state["report"]
        if report:
            for t in report.takes:
                if filter_flags.get() and not t.flags:continue
                m=t.metrics
                table.insert("","end",iid=str(t.index),values=(t.name,t.state,fmt(m.peak) if m else "—",
                             fmt(m.active_rms) if m else "—",m.rail_samples if m else "—",
                             fmt(m.internal_silence) if m else "—","; ".join(t.flags) or "No warnings"),
                             tags=("warn",) if t.flags else ())
        show_detail()

    def start():
        if state["busy"]:return
        try:
            settings=QualitySettings(**{k:(int(v.get()) if isinstance(defaults[k],int) else float(v.get())) for k,v in values.items()})
        except ValueError as exc:
            messagebox.showerror("Invalid targets",str(exc),parent=window)
            return
        snap=get_snapshot()
        cancellation=threading.Event()
        state.update(busy=True,report=None,snapshot=snap,cancel=cancellation)
        refresh()
        status.set("Verifying original WAV and script…")
        progress["value"]=0
        def work():
            try:
                if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                    raise ValueError("Source files changed. Reanalyze first.")
                report=inspect_audio(data["audio"],snap,data["lines"],settings,cancellation,
                                     lambda n,total:results.put(("progress",100*n/total)))
                if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                    raise ValueError("Source files changed during inspection.")
                results.put(("done",report))
            except Cancelled:results.put(("cancelled",None))
            except Exception as exc:results.put(("error",str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def cancel():
        if state["busy"]:
            state["cancel"].set()
            status.set("Cancelling inspection…")

    def poll():
        if state["closed"]:return
        try:
            while True:
                kind,value=results.get_nowait()
                if kind=="progress":
                    progress["value"]=value
                    if not state["cancel"].is_set():status.set(f"Inspecting samples… {value:.0f}%")
                    continue
                state["busy"]=False
                if kind=="done":
                    if get_snapshot()!=state["snapshot"]:
                        status.set("Regions changed. Run the inspection again.")
                    else:
                        state["report"]=value
                        m=value.recording
                        status.set(f"{value.rate} Hz · {value.bits}-bit · {value.channels} ch · "
                                   f"peak {m.peak:.1f} dBFS · RMS {m.rms:.1f} dBFS · "
                                   f"{m.rail_samples:,} full-scale samples · quiet-window p10 {m.quiet_percentile:.1f} dBFS\n"
                                   f"{sum(bool(t.flags) for t in value.takes)}/{len(value.takes)} regions with warnings. "
                                   +("; ".join(value.flags) if value.flags else "No recording-level warnings."))
                        progress["value"]=100
                elif kind=="cancelled":status.set("Inspection cancelled. No partial report retained.")
                else:
                    status.set("Inspection failed: "+value)
                    messagebox.showerror("Inspection failed",value,parent=window)
                refresh()
        except queue.Empty:pass
        window.after(100,poll)

    def valid():
        if get_snapshot()!=state["snapshot"]:
            messagebox.showwarning("Stale report","Run inspection again after changing regions.",parent=window)
            return False
        return True

    def export():
        if state["report"] is None or not valid():return
        p=filedialog.asksaveasfilename(parent=window,defaultextension=".csv",initialfile="audio_quality.csv",filetypes=[("CSV","*.csv")])
        if not p:return
        try:
            write_quality_csv(p,state["report"])
            messagebox.showinfo("Report saved","Recording and all region measurements exported.",parent=window)
        except OSError as exc:messagebox.showerror("Export failed",str(exc),parent=window)

    def go(mark=False):
        t=selection()
        if t is None or not valid():return
        if mark and not messagebox.askyesno("Mark needs review","Mark this take Needs review? An existing approval will be revoked.",parent=window):
            return
        close()
        if mark:mark_review(t.index)
        go_to(t.index)

    scan_button=ttk.Button(controls,text="Inspect audio",command=start)
    scan_button.pack(side="left")
    cancel_button=ttk.Button(controls,text="Cancel",command=cancel)
    cancel_button.pack(side="left",padx=5)
    ttk.Checkbutton(controls,text="Warnings only",variable=filter_flags,command=refresh).pack(side="left",padx=10)
    report_button=ttk.Button(controls,text="Export CSV…",command=export)
    report_button.pack(side="right")
    go_button=ttk.Button(actions,text="Go to selected region",command=go)
    go_button.pack(side="left")
    review_button=ttk.Button(actions,text="Mark selected Needs review",command=lambda:go(True))
    review_button.pack(side="left",padx=5)
    def close():
        if state["busy"]:
            cancel()
            return
        state["closed"]=True
        try:save_settings({k:v.get() for k,v in values.items()},prefs_path)
        except OSError:pass
        window.destroy()
    ttk.Button(actions,text="Close",command=close).pack(side="right")
    table.bind("<<TreeviewSelect>>",show_detail)
    table.bind("<Double-1>",lambda e:go())
    window.protocol("WM_DELETE_WINDOW",close)
    buttons()
    window.after(100,poll)
    return window
