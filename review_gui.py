"""Tk desktop review UI. Windows preview uses the standard-library winsound."""
from __future__ import annotations

from pathlib import Path
import math
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import wave

from speech2audacity import read_script, rms_frames, estimate, write_labels
from alignment import auto_fit, manual_fit, Review
from audio_export import edit_region, export_wavs, preview_wav

try:
    import winsound
except ImportError:
    winsound = None


def gui():
    root = tk.Tk()
    root.title("speech2audacity — alignment review")
    root.geometry("1000x760")
    root.minsize(760,560)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(3, weight=1)
    form = ttk.Frame(root,padding=10)
    form.grid(row=0,column=0,sticky="ew")
    form.columnconfigure(1,weight=1)
    values = {k:tk.StringVar(value=v) for k,v in (
        ("script",""),("audio",""),("character",""),("mode","Automatic"),
        ("threshold","-40"),("gap","0.18"),("leading","0.10"),("trailing","0.15"),
        ("interval","3"))}
    for row,(key,label,types) in enumerate((
        ("script","AC script HTML",[("HTML","*.html *.htm")]),
        ("audio","Recording WAV (optional)",[("WAV","*.wav")]),
        ("character","Character filter (optional)",None))):
        ttk.Label(form,text=label).grid(row=row,column=0,sticky="w",pady=3)
        ttk.Entry(form,textvariable=values[key]).grid(row=row,column=1,sticky="ew",padx=8)
        if types:
            def browse(k=key,t=types):
                p=filedialog.askopenfilename(filetypes=t)
                if p: values[k].set(p)
            ttk.Button(form,text="Browse…",command=browse).grid(row=row,column=2)
    settings=ttk.Frame(form)
    settings.grid(row=3,column=0,columnspan=3,sticky="ew",pady=(8,0))
    ttk.Label(settings,text="Mode").pack(side="left")
    ttk.Combobox(settings,textvariable=values["mode"],values=("Automatic","Manual","Estimate only"),
                 state="readonly",width=14).pack(side="left",padx=6)
    for key,label in (("threshold","dBFS"),("gap","Gap s"),("leading","Lead s"),
                      ("trailing","Tail s"),("interval","Estimate s")):
        ttk.Label(settings,text=label).pack(side="left",padx=(8,2))
        ttk.Entry(settings,textvariable=values[key],width=6).pack(side="left")
    controls=ttk.Frame(root,padding=(10,0,10,5))
    controls.grid(row=1,column=0,sticky="ew")
    status=tk.StringVar(value="Select a script and recording, then Analyze.")
    results=queue.Queue()
    state={"generation":0,"busy":False,"data":None,"visible":[]}
    temp=tempfile.TemporaryDirectory(prefix="speech2audacity-")
    preview_path=Path(temp.name)/"preview.wav"
    flagged_only=tk.BooleanVar(value=False)

    canvas=tk.Canvas(root,height=115,background="#20252b",highlightthickness=0)
    canvas.grid(row=2,column=0,sticky="ew",padx=10,pady=4)
    tableframe=ttk.Frame(root,padding=(10,0))
    tableframe.grid(row=3,column=0,sticky="nsew")
    tableframe.rowconfigure(0,weight=1)
    tableframe.columnconfigure(0,weight=1)
    columns=("name","text","start","end","duration","review")
    table=ttk.Treeview(tableframe,columns=columns,show="headings",selectmode="browse")
    for key,label,width in zip(columns,("Filename","Dialogue","Start","End","Length","Review"),
                              (155,350,68,68,65,190)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key in ("text","review"))
    table.grid(row=0,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(tableframe,orient="vertical",command=table.yview)
    scroll.grid(row=0,column=1,sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    table.tag_configure("flag",foreground="#b45309")
    detail=tk.StringVar(value="Select a line to inspect its dialogue.")
    ttk.Label(root,textvariable=detail,wraplength=900,padding=10).grid(row=4,column=0,sticky="ew")
    ttk.Label(root,textvariable=status,wraplength=920,padding=10).grid(row=5,column=0,sticky="ew")

    def stop():
        if winsound:
            winsound.PlaySound(None,0)

    def update_buttons():
        selected = bool(state['data'] and table.selection())
        edit_button.configure(state='normal' if selected else 'disabled')
        reset_button.configure(state='normal' if state['data'] else 'disabled')
        wav_button.configure(state='normal' if state['data'] and state['data']['audio'] else 'disabled')
        analyze_button.configure(state="disabled" if state["busy"] else "normal")
        export_button.configure(state="normal" if state["data"] else "disabled")
        preview_button.configure(state="normal" if winsound and state["data"] and
                                 state["data"]["audio"] and table.selection() else "disabled")

    def invalidate(*_):
        state["generation"]+=1
        state["data"]=None
        stop()
        table.delete(*table.get_children())
        canvas.delete("all")
        detail.set("Select a line to inspect its dialogue.")
        status.set("Inputs changed. Analyze again.")
        update_buttons()

    def draw(_event=None):
        canvas.delete("all")
        data=state["data"]
        if not data: return
        width=max(1,canvas.winfo_width())
        height=max(1,canvas.winfo_height())
        duration=max(data["duration"],0.001)
        selected=table.selection()
        for i,review in enumerate(data["reviews"]):
            r=review.region
            color="#916020" if review.flags else "#275e53"
            if selected and selected[0]==str(i): color="#355fa3"
            canvas.create_rectangle(r.start/duration*width,4,r.end/duration*width,height-4,
                                    fill=color,outline="")
        levels=data["levels"]
        for x in range(width):
            if not levels: break
            a=min(len(levels)-1,x*len(levels)//width)
            b=min(len(levels),max(a+1,(x+1)*len(levels)//width))
            peak=max(levels[a:b])
            # Log RMS display, not a sample-accurate waveform.
            amp=max(0,min(1,(peak+65)/65))*(height/2-5)
            canvas.create_line(x,height/2-amp,x,height/2+amp,fill="#a9c5e0")

    def refresh():
        table.delete(*table.get_children())
        data=state["data"]
        if data:
            for i,(line,review) in enumerate(zip(data["lines"],data["reviews"])):
                if flagged_only.get() and not review.flags: continue
                r=review.region
                table.insert("","end",iid=str(i),values=(line.name,line.text,
                    f"{r.start:.2f}",f"{r.end:.2f}",f"{r.end-r.start:.2f}",
                    "; ".join(review.flags) or "No heuristic flags"),
                    tags=("flag",) if review.flags else ())
        detail.set("Select a line to inspect its dialogue.")
        draw()
        update_buttons()

    def selection(_event=None):
        data=state["data"]
        chosen=table.selection()
        if data and chosen:
            i=int(chosen[0])
            line=data["lines"][i]
            detail.set(f"{line.character} — {line.text}")
        draw()
        update_buttons()

    def select_canvas(event):
        data=state["data"]
        if not data: return
        time=event.x/max(1,canvas.winfo_width())*data["duration"]
        for i,review in enumerate(data["reviews"]):
            if review.region.start<=time<=review.region.end and table.exists(str(i)):
                table.selection_set(str(i))
                table.see(str(i))
                break

    def analyze():
        if state["busy"]: return
        invalidate()
        snapshot={k:v.get().strip() for k,v in values.items()}
        generation=state["generation"]
        state["busy"]=True
        status.set("Analyzing recording…")
        update_buttons()
        def work():
            try:
                script=Path(snapshot["script"])
                lines=read_script(script,snapshot["character"] or None)
                audio=Path(snapshot["audio"]) if snapshot["audio"] else None
                levels,step,duration=rms_frames(audio) if audio else ([],0.02,0)
                mode=snapshot["mode"]
                if not audio or mode=="Estimate only":
                    regions=estimate(lines,duration if audio else None,float(snapshot["interval"]))
                    reviews=tuple(Review(r,("Estimated position",)) for r in regions)
                    summary="Estimated positions only."
                    duration=duration or regions[-1].end
                else:
                    padding=dict(leading=float(snapshot["leading"]),trailing=float(snapshot["trailing"]))
                    result=(auto_fit(lines,levels,step,duration,**padding) if mode=="Automatic"
                            else manual_fit(lines,levels,step,duration,float(snapshot["threshold"]),
                                            float(snapshot["gap"]),**padding))
                    reviews=result.reviews
                    summary=(f"{result.alternatives} candidate fits; selected {result.threshold:g} dBFS, "
                             f"{result.min_gap:g}s gap.")
                data=dict(script=script,audio=audio,lines=lines,reviews=reviews,
                          duration=duration,levels=levels,summary=summary,original_reviews=reviews)
                results.put((generation,data,None))
            except Exception as exc:
                results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll():
        try:
            while True:
                generation,data,error=results.get_nowait()
                state["busy"]=False
                if generation==state["generation"]:
                    if error:
                        status.set("Analysis failed: "+error)
                    else:
                        state["data"]=data
                        count=sum(bool(r.flags) for r in data["reviews"])
                        status.set(f"{len(data['reviews'])} regions · {count} flagged. {data['summary']} "
                                   "Words not verified; listen to all assignments before export.")
                        refresh()
                update_buttons()
        except queue.Empty:
            pass
        root.after(100,poll)

    def preview():
        data=state["data"]
        selected=table.selection()
        if not winsound or not data or not selected or not data["audio"]: return
        try:
            stop()
            region=data["reviews"][int(selected[0])].region
            preview_wav(data["audio"],preview_path,region)
            winsound.PlaySound(str(preview_path),winsound.SND_FILENAME|winsound.SND_ASYNC)
        except (OSError,ValueError,RuntimeError,wave.Error) as exc:
            messagebox.showerror("Preview failed",str(exc))

    def edit_selected():
        data=state["data"]
        selected=table.selection()
        if not data or not selected: return
        i=int(selected[0])
        region=data["reviews"][i].region
        stop()
        dialog=tk.Toplevel(root)
        dialog.title("Adjust region")
        dialog.transient(root)
        dialog.grab_set()
        ttk.Label(dialog,text=data["lines"][i].text,wraplength=460,padding=10).grid(row=0,column=0,columnspan=2)
        start=tk.StringVar(value=f"{region.start:.6f}")
        end=tk.StringVar(value=f"{region.end:.6f}")
        for row,(label,var) in enumerate((("Start (seconds)",start),("End (seconds)",end)),1):
            ttk.Label(dialog,text=label).grid(row=row,column=0,padx=10,pady=5)
            ttk.Entry(dialog,textvariable=var).grid(row=row,column=1,padx=10,pady=5)
        def apply():
            try:
                updated=edit_region([r.region for r in data["reviews"]],i,
                                    float(start.get()),float(end.get()),data["duration"])
                reviews=list(data["reviews"])
                reviews[i]=Review(updated[i],("Manually adjusted; verify by listening",))
                data["reviews"]=tuple(reviews)
                dialog.destroy()
                refresh()
                if table.exists(str(i)):
                    table.selection_set(str(i))
                    table.see(str(i))
                status.set("Region adjusted. Listen to confirm before export.")
            except ValueError as exc:
                messagebox.showerror("Invalid boundary",str(exc),parent=dialog)
        ttk.Button(dialog,text="Apply",command=apply).grid(row=3,column=1,padx=10,pady=10)
        ttk.Button(dialog,text="Cancel",command=dialog.destroy).grid(row=3,column=0,padx=10,pady=10)
        dialog.bind("<Return>",lambda event:apply())
        dialog.bind("<Escape>",lambda event:dialog.destroy())

    def reset_regions():
        data=state["data"]
        if data and messagebox.askyesno("Reset regions","Discard all manual boundary edits?"):
            stop()
            data["reviews"]=data["original_reviews"]
            refresh()
            status.set("Original analysis restored.")

    def export_audio():
        data=state["data"]
        if not data or not data["audio"]: return
        if not messagebox.askyesno("Export WAV files",
            f"Export all {len(data['reviews'])} regions, including filtered and flagged rows? "
            "Check the spoken content and boundaries first. Existing files will not be overwritten."):
            return
        folder=filedialog.askdirectory(title="Choose WAV output folder (preferably empty)")
        if not folder: return
        try:
            stop()
            root.config(cursor="watch")
            root.update_idletasks()
            paths=export_wavs(data["audio"],Path(folder),[r.region for r in data["reviews"]])
            status.set(f"Exported {len(paths)} WAV files to {folder}")
            messagebox.showinfo("Export complete",f"Created {len(paths)} WAV files.")
        except (OSError,ValueError,wave.Error) as exc:
            messagebox.showerror("WAV export failed",str(exc))
        finally:
            root.config(cursor="")

    def export():
        data=state["data"]
        if not data: return
        if not messagebox.askyesno("Verify labels","Export these proposed labels? Check the spoken content "
                                  "and boundaries in Audacity before exporting speech files."):
            return
        p=filedialog.asksaveasfilename(defaultextension=".txt",
            initialfile=data["script"].stem+"_labels.txt",filetypes=[("Audacity labels","*.txt")])
        if not p: return
        try:
            target=Path(p)
            if target.resolve()==data["script"].resolve() or (data["audio"] and target.resolve()==data["audio"].resolve()):
                raise ValueError("Output must not replace an input file.")
            write_labels(target,[r.region for r in data["reviews"]],overwrite=True)
            status.set(f"Saved {len(data['reviews'])} labels to {target}")
        except (OSError,ValueError) as exc:
            messagebox.showerror("Export failed",str(exc))

    analyze_button=ttk.Button(controls,text="Analyze",command=analyze)
    analyze_button.pack(side="left")
    preview_button=ttk.Button(controls,text="Play selected (Windows)",command=preview)
    preview_button.pack(side="left",padx=6)
    ttk.Button(controls,text="Stop",command=stop).pack(side="left")
    ttk.Checkbutton(controls,text="Flagged only",variable=flagged_only,command=refresh).pack(side="left",padx=8)
    export_button=ttk.Button(controls,text="Export labels…",command=export)
    export_button.pack(side="right")
    wav_button=ttk.Button(controls,text="Export WAVs…",command=export_audio)
    wav_button.pack(side="right",padx=6)
    edit_button=ttk.Button(controls,text="Edit region…",command=edit_selected)
    edit_button.pack(side="left",padx=3)
    reset_button=ttk.Button(controls,text="Reset edits",command=reset_regions)
    reset_button.pack(side="left",padx=3)
    for variable in values.values(): variable.trace_add("write",invalidate)
    table.bind("<<TreeviewSelect>>",selection)
    table.bind("<Double-1>",lambda e:preview())
    table.bind("<Return>",lambda e:preview())
    table.bind("<F2>",lambda e:edit_selected())
    canvas.bind("<Configure>",draw)
    canvas.bind("<Button-1>",select_canvas)
    def close():
        stop()
        temp.cleanup()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    update_buttons()
    root.after(100,poll)
    root.mainloop()
