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
from timeline import View, drag_bounds, load_settings, save_settings

try:
    import winsound
except ImportError:
    winsound = None


def gui():
    root = tk.Tk()
    root.title("speech2audacity — alignment review")
    root.geometry("1100x800")
    root.minsize(900,600)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(3, weight=1)
    form = ttk.Frame(root,padding=10)
    form.grid(row=0,column=0,sticky="ew")
    form.columnconfigure(1,weight=1)
    values = {k:tk.StringVar(value=v) for k,v in (
        ("script",""),("audio",""),("character",""),("mode","Automatic"),
        ("threshold","-40"),("gap","0.18"),("leading","0.10"),("trailing","0.15"),
        ("interval","3"))}
    saved=load_settings()
    for key,var in values.items():
        if key in saved:
            var.set(saved[key])
    if values["mode"].get() not in ("Automatic","Manual","Estimate only"):
        values["mode"].set("Automatic")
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
    playback={"timer":None,"sequence":False}
    view=View.full(1)
    drag={"index":None,"edge":None,"original":None}
    locations={"output":saved.get("output","")}

    state={"generation":0,"busy":False,"data":None,"visible":[]}
    temp=tempfile.TemporaryDirectory(prefix="speech2audacity-")
    preview_path=Path(temp.name)/"preview.wav"
    flagged_only=tk.BooleanVar(value=False)

    timeline_frame=ttk.Frame(root,padding=(10,0))
    timeline_frame.grid(row=2,column=0,sticky="ew")
    timeline_frame.columnconfigure(0,weight=1)
    navigation=ttk.Frame(timeline_frame)
    navigation.grid(row=0,column=0,sticky="ew")
    time_range=tk.StringVar(value="Recording overview")
    ttk.Label(navigation,textvariable=time_range).pack(side="right")
    canvas=tk.Canvas(timeline_frame,height=145,background="#20252b",highlightthickness=0)
    canvas.grid(row=1,column=0,sticky="ew",pady=4)
    horizontal=ttk.Scrollbar(timeline_frame,orient="horizontal")
    horizontal.grid(row=2,column=0,sticky="ew")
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
        if playback["timer"] is not None:
            root.after_cancel(playback["timer"])
            playback["timer"]=None
        playback["sequence"]=False
        if winsound:
            winsound.PlaySound(None,0)

    def update_buttons():
        selected = bool(state['data'] and table.selection())
        sequence_button.configure(state="normal" if winsound and selected and state["data"]["audio"] else "disabled")
        edit_button.configure(state='normal' if selected else 'disabled')
        reset_button.configure(state='normal' if state['data'] else 'disabled')
        wav_button.configure(state='normal' if state['data'] and state['data']['audio'] else 'disabled')
        analyze_button.configure(state="disabled" if state["busy"] else "normal")
        export_button.configure(state="normal" if state["data"] else "disabled")
        preview_button.configure(state="normal" if winsound and state["data"] and
                                 state["data"]["audio"] and table.selection() else "disabled")

    def invalidate(*_):
        nonlocal view
        view=View.full(1)
        drag.update(index=None,edge=None,original=None)
        state["generation"]+=1
        state["data"]=None
        stop()
        table.delete(*table.get_children())
        canvas.delete("all")
        horizontal.set(0,1)
        time_range.set("Recording overview")
        detail.set("Select a line to inspect its dialogue.")
        status.set("Inputs changed. Analyze again.")
        update_buttons()

    def draw(_event=None):
        canvas.delete("all")
        data=state["data"]
        if not data: return
        width=max(1,canvas.winfo_width())
        height=max(1,canvas.winfo_height())
        selected=table.selection()
        for i,review in enumerate(data["reviews"]):
            r=review.region
            if r.end<view.start or r.start>view.start+view.span: continue
            x1,x2=view.position(r.start)*width,view.position(r.end)*width
            color="#916020" if review.flags else "#275e53"
            if selected and selected[0]==str(i): color="#355fa3"
            canvas.create_rectangle(max(0,x1),4,min(width,x2),height-24,fill=color,outline="")
        levels=data["levels"]
        step=data["step"]
        middle=(height-20)/2
        for x in range(width):
            if not levels: break
            left=view.at(x/width)
            right=view.at((x+1)/width)
            a=min(len(levels)-1,max(0,int(left/step)))
            b=min(len(levels),max(a+1,math.ceil(right/step)))
            peak=max(levels[a:b])
            amp=max(0,min(1,(peak+65)/65))*(middle-5)
            canvas.create_line(x,middle-amp,x,middle+amp,fill="#a9c5e0")
        # Selected region has visible, draggable boundary handles.
        if selected:
            r=data["reviews"][int(selected[0])].region
            for edge in (r.start,r.end):
                x=view.position(edge)*width
                if 0<=x<=width:
                    canvas.create_line(x,0,x,height-22,fill="#f3d16b",width=2)
                    canvas.create_rectangle(x-4,2,x+4,12,fill="#f3d16b",outline="")
        tick=10**math.floor(math.log10(view.span/5))
        tick=min(t for t in (tick,tick*2,tick*5,tick*10) if t>=view.span/8)
        t=math.ceil(view.start/tick)*tick
        while t<=view.start+view.span+1e-8:
            x=view.position(t)*width
            canvas.create_line(x,height-22,x,height-17,fill="#b8c5d3")
            canvas.create_text(x,height-9,text=f"{t:.2f}",fill="#dce4ec",anchor="center")
            t+=tick
        horizontal.set(view.start/view.duration,(view.start+view.span)/view.duration)
        time_range.set(f"{view.start:.2f}–{view.start+view.span:.2f} s / {view.duration:.2f} s")

    def zoom(factor, fraction=.5):
        nonlocal view
        if state["data"]:
            view=view.zoom(factor,fraction)
            draw()

    def full_view():
        nonlocal view
        if state["data"]:
            view=View.full(state["data"]["duration"])
            draw()

    def focus_region():
        nonlocal view
        data=state["data"]
        if data and table.selection():
            r=data["reviews"][int(table.selection()[0])].region
            span=min(view.duration,max(.5,(r.end-r.start)*2))
            view=View(0.,span,view.duration).move((r.start+r.end-span)/2)
            draw()

    def scroll_view(*args):
        nonlocal view
        if not state["data"]: return
        if args[0]=="moveto":
            view=view.move(float(args[1])*view.duration)
        elif args[0]=="scroll":
            view=view.move(view.start+int(args[1])*view.span*(.8 if args[2]=="pages" else .1))
        draw()

    def wheel(event):
        direction=event.delta>0 if getattr(event,"delta",0) else event.num==4
        zoom(1.5 if direction else 1/1.5,event.x/max(1,canvas.winfo_width()))
        return "break"

    def update_row(i):
        data=state["data"]
        review=data["reviews"][i]
        r=review.region
        line=data["lines"][i]
        if table.exists(str(i)):
            table.item(str(i),values=(line.name,line.text,f"{r.start:.2f}",f"{r.end:.2f}",
                f"{r.end-r.start:.2f}","; ".join(review.flags) or "No heuristic flags"),
                tags=("flag",) if review.flags else ())

    def apply_region(i,start,end):
        data=state["data"]
        updated=edit_region([r.region for r in data["reviews"]],i,start,end,data["duration"])
        reviews=list(data["reviews"])
        reviews[i]=Review(updated[i],("Manually adjusted; verify by listening",))
        data["reviews"]=tuple(reviews)
        update_row(i)
        draw()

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
        nonlocal view
        data=state["data"]
        chosen=table.selection()
        if data and chosen:
            i=int(chosen[0])
            line=data["lines"][i]
            detail.set(f"{line.character} — {line.text}")
            r=data["reviews"][i].region
            if drag["index"] is None:
                view=view.reveal(r.start,r.end)
        draw()
        update_buttons()

    def select_canvas(event):
        data=state["data"]
        if not data: return
        width=max(1,canvas.winfo_width())
        selected=table.selection()
        if selected:
            i=int(selected[0])
            r=data["reviews"][i].region
            candidates=[(abs(event.x-view.position(t)*width),edge) for t,edge in
                        ((r.start,"start"),(r.end,"end")) if 0<=view.position(t)<=1]
            if candidates:
                distance,edge=min(candidates)
                if distance<=8:
                    stop()
                    drag.update(index=i,edge=edge,original=data["reviews"][i])
                    return
        time=view.at(event.x/width)
        for i,review in enumerate(data["reviews"]):
            if review.region.start<=time<=review.region.end and table.exists(str(i)):
                table.selection_set(str(i))
                table.see(str(i))
                break

    def drag_canvas(event):
        data=state["data"]
        i=drag["index"]
        if not data or i is None: return
        regions=[r.region for r in data["reviews"]]
        start,end=drag_bounds(regions,i,drag["edge"],
                              view.at(event.x/max(1,canvas.winfo_width())),data["duration"])
        apply_region(i,start,end)

    def release_canvas(_event):
        if drag["index"] is not None:
            drag.update(index=None,edge=None,original=None)
            status.set("Boundary adjusted. Listen to confirm before export.")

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
                          duration=duration,levels=levels,step=step,summary=summary,original_reviews=reviews)
                results.put((generation,data,None))
            except Exception as exc:
                results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll():
        nonlocal view
        try:
            while True:
                generation,data,error=results.get_nowait()
                state["busy"]=False
                if generation==state["generation"]:
                    if error:
                        status.set("Analysis failed: "+error)
                    else:
                        state["data"]=data
                        view=View.full(data["duration"])
                        count=sum(bool(r.flags) for r in data["reviews"])
                        status.set(f"{len(data['reviews'])} regions · {count} flagged. {data['summary']} "
                                   "Words not verified; listen to all assignments before export.")
                        refresh()
                update_buttons()
        except queue.Empty:
            pass
        root.after(100,poll)

    def play_index(i):
        data=state["data"]
        if not winsound or not data or not data["audio"]: return
        region=data["reviews"][i].region
        try:
            winsound.PlaySound(None,0)
            preview_wav(data["audio"],preview_path,region)
            winsound.PlaySound(str(preview_path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            if table.exists(str(i)):
                table.selection_set(str(i))
                table.see(str(i))
            if playback["sequence"]:
                # Allow a small gap between successive clips.
                playback["timer"]=root.after(max(1,math.ceil((region.end-region.start+.18)*1000)),
                                             lambda: advance(i))
        except (OSError,ValueError,RuntimeError,wave.Error) as exc:
            stop()
            messagebox.showerror("Preview failed",str(exc))

    def advance(i):
        playback["timer"]=None
        if not playback["sequence"] or not state["data"]: return
        # Respect the current flagged-only filter when advancing.
        visible=[int(x) for x in table.get_children()]
        next_index=next((x for x in visible if x>i),None)
        if next_index is None:
            stop()
        else:
            play_index(next_index)

    def preview():
        selected=table.selection()
        if selected:
            stop()
            play_index(int(selected[0]))

    def play_sequence():
        selected=table.selection()
        if selected:
            stop()
            playback["sequence"]=True
            play_index(int(selected[0]))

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
        folder=filedialog.askdirectory(title="Choose WAV output folder (preferably empty)",initialdir=locations["output"] or str(data["audio"].parent))
        if not folder: return
        try:
            stop()
            root.config(cursor="watch")
            root.update_idletasks()
            paths=export_wavs(data["audio"],Path(folder),[r.region for r in data["reviews"]])
            locations["output"]=folder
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
    preview_button=ttk.Button(controls,text="Play selected",command=preview)
    preview_button.pack(side="left",padx=6)
    sequence_button=ttk.Button(controls,text="Play onward",command=play_sequence)
    sequence_button.pack(side="left")
    ttk.Button(controls,text="Stop",command=stop).pack(side="left",padx=3)
    ttk.Checkbutton(controls,text="Flagged only",variable=flagged_only,command=lambda:(stop(),refresh())).pack(side="left",padx=8)
    export_button=ttk.Button(controls,text="Export labels…",command=export)
    export_button.pack(side="right")
    wav_button=ttk.Button(controls,text="Export WAVs…",command=export_audio)
    wav_button.pack(side="right",padx=6)
    edit_button=ttk.Button(navigation,text="Edit region…",command=edit_selected)
    edit_button.pack(side="left",padx=3)
    reset_button=ttk.Button(navigation,text="Reset edits",command=reset_regions)
    reset_button.pack(side="left",padx=3)
    ttk.Button(navigation,text="Zoom +",command=lambda:zoom(2)).pack(side="left",padx=3)
    ttk.Button(navigation,text="Zoom −",command=lambda:zoom(.5)).pack(side="left",padx=3)
    ttk.Button(navigation,text="Fit all",command=full_view).pack(side="left",padx=3)
    ttk.Button(navigation,text="Focus selected",command=focus_region).pack(side="left",padx=3)
    horizontal.configure(command=scroll_view)
    for variable in values.values(): variable.trace_add("write",invalidate)
    table.bind("<<TreeviewSelect>>",selection)
    table.bind("<Double-1>",lambda e:preview())
    table.bind("<Return>",lambda e:preview())
    table.bind("<F2>",lambda e:edit_selected())
    canvas.bind("<Configure>",draw)
    canvas.bind("<Button-1>",select_canvas)
    canvas.bind("<B1-Motion>",drag_canvas)
    canvas.bind("<ButtonRelease-1>",release_canvas)
    canvas.bind("<MouseWheel>",wheel)
    canvas.bind("<Button-4>",wheel)
    canvas.bind("<Button-5>",wheel)
    def close():
        stop()
        try:
            save_settings({**{k:v.get() for k,v in values.items()},**locations})
        except OSError as exc:
            messagebox.showwarning("Settings not saved",str(exc),parent=root)
        temp.cleanup()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    update_buttons()
    root.after(100,poll)
    root.mainloop()
