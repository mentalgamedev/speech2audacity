"""Tk desktop review UI. Windows preview uses the standard-library winsound."""
from __future__ import annotations

from pathlib import Path
import math
import queue
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import wave

from speech2audacity import read_script, rms_frames, estimate, write_labels
from alignment import auto_fit, manual_fit, Review
from audio_export import edit_region, export_wavs, preview_wav
from timeline import View, drag_bounds, load_settings, save_settings, settings_path
from project import Snapshot, History, fingerprint, save_project, load_project, STATES, valid_evidence, project_inputs, UNASSIGNED, free_takes
from audio_tools import cached_pcm, snap_time, ExportOptions, export_processed
from game_project import load_game,save_game,put_session,open_session,settings_values,get_session
from ui_theme import apply_theme, configure_tags, review_matches, FILTERS, time_label

try:
    import winsound
except ImportError:
    winsound = None


def gui(smoke_test=False):
    root = tk.Tk()
    root.title("Speech4Games 1.9.1 — Alignment & review")
    root.geometry("1240x850")
    root.minsize(900,650)
    if smoke_test: root.withdraw()
    root.columnconfigure(0, weight=1)
    root.rowconfigure(3, weight=1)
    form = ttk.Frame(root,padding=10)
    form.grid(row=0,column=0,sticky="ew")
    form.columnconfigure(1,weight=1)
    values = {k:tk.StringVar(value=v) for k,v in (
        ("script",""),("audio",""),("character",""),("mode","Automatic"),
        ("threshold","-40"),("gap","0.18"),("leading","0.10"),("trailing","0.15"),
        ("interval","3"))}
    saved={} if smoke_test else load_settings()
    theme_name=tk.StringVar(value=saved.get("theme","Dark") if saved.get("theme","Dark") in ("Dark","Light") else "Dark")
    apply_theme(root,theme_name.get())
    header=ttk.Frame(form)
    header.grid(row=0,column=0,columnspan=3,sticky="ew",pady=(0,8))
    ttk.Label(header,text="Speech4Games",style="Title.TLabel").pack(side="left")
    ttk.Label(header,text="  ALIGN  /  VERIFY  /  EDIT  /  EXPORT",style="Muted.TLabel").pack(side="left",padx=8)
    theme_picker=ttk.Combobox(header,textvariable=theme_name,values=("Dark","Light"),state="readonly",width=7)
    theme_picker.pack(side="right")
    ttk.Label(header,text="Theme",style="Muted.TLabel").pack(side="right",padx=6)
    for key,var in values.items():
        if key in saved:
            var.set(saved[key])
    if values["mode"].get() not in ("Automatic","Manual","Estimate only","Free takes"):
        values["mode"].set("Automatic")
    for row,(key,label,types) in enumerate((
        ("script","AC script HTML",[("HTML","*.html *.htm")]),
        ("audio","Recording WAV (optional)",[("WAV","*.wav")]),
        ("character","Character filter (optional)",None)),1):
        ttk.Label(form,text=label).grid(row=row,column=0,sticky="w",pady=3)
        ttk.Entry(form,textvariable=values[key]).grid(row=row,column=1,sticky="ew",padx=8)
        if types:
            def browse(k=key,t=types):
                p=filedialog.askopenfilename(filetypes=t)
                if p: values[k].set(p)
            ttk.Button(form,text="Browse…",command=browse).grid(row=row,column=2)
    mode_bar=ttk.Frame(form)
    mode_bar.grid(row=4,column=0,columnspan=3,sticky="ew",pady=(6,0))
    ttk.Label(mode_bar,text="Alignment mode",style="Section.TLabel").pack(side="left")
    ttk.Combobox(mode_bar,textvariable=values["mode"],values=("Automatic","Manual","Estimate only","Free takes"),
                 state="readonly",width=14).pack(side="left",padx=8)
    advanced_open=tk.BooleanVar(value=saved.get("advanced","0")=="1")
    settings=ttk.Frame(form)
    settings.grid(row=5,column=0,columnspan=3,sticky="ew",pady=(4,0))
    for key,label in (("threshold","dBFS"),("gap","Gap s"),("leading","Lead s"),
                      ("trailing","Tail s"),("interval","Estimate s")):
        ttk.Label(settings,text=label).pack(side="left",padx=(8,2))
        ttk.Entry(settings,textvariable=values[key],width=6).pack(side="left")
    def show_advanced():
        if advanced_open.get():settings.grid()
        else:settings.grid_remove()
        advanced_button.configure(text="Hide settings" if advanced_open.get() else "Alignment settings…")
    def toggle_advanced():
        advanced_open.set(not advanced_open.get())
        show_advanced()
    advanced_button=ttk.Button(mode_bar,command=toggle_advanced)
    advanced_button.pack(side="left",padx=4)
    def mode_changed(*_):
        if values["mode"].get() in ("Manual","Free takes"):
            advanced_open.set(True)
            show_advanced()
    values["mode"].trace_add("write",mode_changed)
    if values["mode"].get() in ("Manual","Free takes"):advanced_open.set(True)
    show_advanced()
    controls=ttk.Frame(root,padding=(10,0,10,5))
    controls.grid(row=1,column=0,sticky="ew")
    status=tk.StringVar(value="Select a script and recording, then Analyze.")
    results=queue.Queue()
    playback={"timer":None,"sequence":False,"cursor_timer":None,"started":None,"region":None,"loop":False}
    view=View.full(1)
    drag={"index":None,"edge":None,"original":None}
    locations={"output":saved.get("output","")}
    snap_enabled=tk.BooleanVar(value=saved.get("snap","0")=="1")
    export_preferences={k:saved.get(k,v) for k,v in (("mono","0"),("bits","0"),("fade","0"),("existing","fail"))}

    state={"generation":0,"busy":False,"data":None,"visible":[]}
    game={"path":None,"doc":None}
    game_label=tk.StringVar(value="No game project")
    ttk.Label(header,textvariable=game_label,style="Muted.TLabel").pack(side="left",padx=8)
    temp=tempfile.TemporaryDirectory(prefix="Speech4Games-")
    preview_path=Path(temp.name)/"preview.wav"
    flagged_only=tk.BooleanVar(value=False)
    review_filter=tk.StringVar(value="All regions")
    review_search=tk.StringVar()
    approved_only=tk.BooleanVar(value=True)
    syncing=False
    project_bar=ttk.Frame(form)
    project_bar.grid(row=6,column=0,columnspan=3,sticky="ew",pady=(8,0))

    timeline_frame=ttk.Frame(root,padding=(10,0))
    timeline_frame.grid(row=2,column=0,sticky="ew")
    timeline_frame.columnconfigure(0,weight=1)
    navigation=ttk.Frame(timeline_frame)
    navigation.grid(row=0,column=0,sticky="ew")
    time_range=tk.StringVar(value="Recording overview")
    ttk.Label(navigation,textvariable=time_range).pack(side="right")
    canvas=tk.Canvas(timeline_frame,height=155,background="#141b25",highlightthickness=0)
    canvas.grid(row=1,column=0,sticky="ew",pady=4)
    horizontal=ttk.Scrollbar(timeline_frame,orient="horizontal")
    horizontal.grid(row=2,column=0,sticky="ew")
    tableframe=ttk.Frame(root,padding=(10,0))
    tableframe.grid(row=3,column=0,sticky="nsew")
    tableframe.rowconfigure(1,weight=1)
    tableframe.columnconfigure(0,weight=1)
    review_bar=ttk.Frame(tableframe,padding=(0,6))
    review_bar.grid(row=0,column=0,columnspan=2,sticky="ew")
    review_actions=ttk.Frame(tableframe,padding=(0,5))
    review_actions.grid(row=2,column=0,columnspan=2,sticky="ew")
    columns=("name","text","start","end","duration","state","review")
    table=ttk.Treeview(tableframe,columns=columns,show="headings",selectmode="browse")
    for key,label,width in zip(columns,("Filename","Dialogue","Start","End","Length","State","Review"),
                              (155,320,65,65,60,90,200)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key in ("text","review"))
    table.grid(row=1,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(tableframe,orient="vertical",command=table.yview)
    scroll.grid(row=1,column=1,sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    configure_tags(table)
    detail=tk.StringVar(value="Select a line to inspect its dialogue.")
    ttk.Label(root,textvariable=detail,wraplength=900,padding=(10,6)).grid(row=4,column=0,sticky="ew")
    footer=ttk.Frame(root,style="Panel.TFrame")
    footer.grid(row=5,column=0,sticky="ew")
    footer.columnconfigure(0,weight=1)
    progress_text=tk.StringVar(value="No session")
    ttk.Label(footer,textvariable=progress_text,style="Panel.TLabel",padding=(10,5)).grid(row=0,column=0,sticky="w")
    approval_progress=ttk.Progressbar(footer,maximum=100,length=180)
    approval_progress.grid(row=0,column=1,sticky="e",padx=10,pady=5)
    ttk.Label(footer,textvariable=status,wraplength=920,style="Status.TLabel").grid(row=1,column=0,columnspan=2,sticky="ew")

    def stop():
        if playback["timer"] is not None:
            root.after_cancel(playback["timer"])
            playback["timer"]=None
        playback["sequence"]=False
        playback["loop"]=False
        if playback["cursor_timer"] is not None:
            root.after_cancel(playback["cursor_timer"])
            playback["cursor_timer"]=None
        playback["started"]=None
        playback["region"]=None
        canvas.delete("playhead")
        if winsound:
            winsound.PlaySound(None,0)

    def current():
        return state["data"]["history"].current

    def line_for(i):
        return current().line(state["data"]["lines"],i)

    def sync_reviews():
        # Keep chronological slot order for the existing timeline and preview code.
        state["data"]["reviews"]=current().slots

    def update_buttons():
        data=state["data"]
        selected = bool(data and table.selection() and not state['busy'])
        for button in (swap_button,suggest_button,approve_button,mark_button,assign_button,split_button):
            button.configure(state="normal" if selected else "disabled")
        save_button.configure(state="normal" if data and not state["busy"] else "disabled")
        open_button.configure(state="disabled" if state["busy"] else "normal")
        undo_button.configure(state="normal" if data and not state["busy"] and data["history"].undo_stack else "disabled")
        redo_button.configure(state="normal" if data and not state["busy"] and data["history"].redo_stack else "disabled")
        sequence_button.configure(state="normal" if winsound and selected and state["data"]["audio"] else "disabled")
        loop_button.configure(state="normal" if winsound and selected and data["audio"] else "disabled")
        edit_button.configure(state='normal' if selected else 'disabled')
        reset_button.configure(state='normal' if data and not state['busy'] else 'disabled')
        wav_button.configure(state='normal' if data and data['audio'] and not state['busy'] else 'disabled')
        analyze_button.configure(state="disabled" if state["busy"] else "normal",text="Analyzing…" if state["busy"] else "Analyze")
        export_button.configure(state="normal" if data and not state["busy"] else "disabled")
        preview_button.configure(state="normal" if winsound and selected and data["audio"] else "disabled")

    def inputs_changed(*_):
        if not syncing:
            if state["data"]:
                status.set("Inputs changed. Analyze to replace the active project; current review still uses its original files.")
            elif state["busy"]:
                status.set("Analysis in progress; current input changes are not part of this run.")
            else:
                status.set("Select Analyze to load the input files.")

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
        if not data:
            canvas.create_text(max(1,canvas.winfo_width())/2,max(1,canvas.winfo_height())/2,text="Load a script and recording to begin",fill="#9eafc3")
            return
        width=max(1,canvas.winfo_width())
        height=max(1,canvas.winfo_height())
        selected=table.selection()
        for i,review in enumerate(data["reviews"]):
            r=review.region
            if r.end<view.start or r.start>view.start+view.span: continue
            x1,x2=view.position(r.start)*width,view.position(r.end)*width
            color="#674a29" if row_flags(i) else "#254841"
            if current().states[i]=="Approved": color="#24583f"
            if current().states[i]=="Missing": color="#67383e"
            if selected and selected[0]==str(i): color="#375b89"
            canvas.create_rectangle(max(0,x1),4,min(width,x2),height-26,fill=color,outline="")
            if min(width,x2)-max(0,x1)>80:
                canvas.create_text(max(0,x1)+5,12,text=line_for(i).name[:23],fill="#d1deef",anchor="w",font=("TkDefaultFont",8))
        middle=(height-20)/2+7
        peaks=data.get("peaks")
        canvas.create_line(0,middle,width,middle,fill="#526471")
        if peaks:
            for x,(lo,hi) in enumerate(peaks.columns(view.start,view.span,width)):
                canvas.create_line(x,middle-hi*(middle-22),x,middle-lo*(middle-22),fill="#bdd4ea")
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
            canvas.create_text(x,height-9,text=time_label(t),fill="#dce4ec",anchor="center")
            t+=tick
        horizontal.set(view.start/view.duration,(view.start+view.span)/view.duration)
        time_range.set(f"{view.start:.2f}–{view.start+view.span:.2f} s / {view.duration:.2f} s")
        draw_playhead()

    def draw_playhead():
        canvas.delete("playhead")
        region=playback["region"]
        if region is None or playback["started"] is None: return
        position=region.start+max(0,time.monotonic()-playback["started"])
        position=min(region.end,position)
        fraction=view.position(position)
        if 0<=fraction<=1:
            x=fraction*max(1,canvas.winfo_width())
            canvas.create_line(x,0,x,canvas.winfo_height()-22,fill="#ff7272",width=2,tags="playhead")

    def tick_playhead():
        playback["cursor_timer"]=None
        if playback["started"] is None: return
        draw_playhead()
        playback["cursor_timer"]=root.after(30,tick_playhead)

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

    def row_flags(i):
        snap=current()
        flags=list(snap.slots[i].flags)
        assignment=snap.assignments[i]
        if assignment==UNASSIGNED: flags.append("Unassigned audio")
        elif snap.assignments.count(assignment)>1: flags.append("Alternative take")
        if i in state["data"].get("suggestions",{}):
            flags.append("Possible adjacent swap")
        return flags

    def row_values(i):
        r=current().slots[i].region
        line=line_for(i)
        return (line.name,line.text,f"{r.start:.2f}",f"{r.end:.2f}",
                f"{r.end-r.start:.2f}",current().states[i],
                "; ".join(row_flags(i)) or "No heuristic flags")

    def row_tag(i):
        status=current().states[i]
        if status=="Approved": return ("approved",)
        if status=="Missing": return ("missing",)
        if row_flags(i) or status=="Needs review": return ("flag",)
        return ()

    def update_row(i):
        if table.exists(str(i)):
            table.item(str(i),values=row_values(i),tags=row_tag(i))

    def dirty(data):
        return (data.get("recovered",False) or (game["doc"] is not None and not data.get("game_session_id")) or current()!=data["saved_snapshot"] or
                locations["output"]!=data.get("output",locations["output"]) or
                valid_evidence(data.get("recognition",{}),current())!=data.get("saved_recognition",{}))

    def update_summary():
        data=state["data"]
        if not data: return
        snap=current()
        plan=snap.plan_export(data["lines"])
        approved,missing=plan.approved,plan.missing
        total=len(data["lines"])
        approval_progress["value"]=100*approved/max(1,total)
        progress_text.set(f"{approved:,} of {total:,} lines approved  ·  {missing:,} missing  ·  {plan.ambiguous:,} unresolved takes")
        unsaved=" *unsaved*" if dirty(data) else ""
        name=(data.get("game_session_name") or data["script"].name) if game["doc"] else (data["project_path"].name if data["project_path"] else data["script"].name)
        status.set(f"{name}{unsaved} · {approved}/{len(data['lines'])} lines approved · {missing} missing · "
                   f"{len(snap.slots)} audio regions · {plan.unassigned} unassigned · {plan.ambiguous} unresolved takes · "
                   f"{len(data['suggestions'])//2} possible swaps. Words not verified automatically. "
                   +data.get("timing",""))

    def refresh(keep=None):
        data=state["data"]
        if keep is None and table.selection(): keep=table.selection()[0]
        table.delete(*table.get_children())
        if data:
            snap=current()
            data["suggestions"]=snap.suggestions(data["lines"])
            count=0
            for i,review in enumerate(snap.slots):
                line=line_for(i)
                if not review_matches(snap.states[i],snap.assignments.count(snap.assignments[i]),snap.assignments[i]==UNASSIGNED,row_flags(i),review_search.get(),line.name,line.text,line.character,review_filter.get(),flagged_only.get()):
                    continue
                tags=row_tag(i)+(("stripe",) if count%2 else ())
                table.insert("","end",iid=str(i),values=row_values(i),tags=tags)
                count+=1
            visible_count.set(f"{count:,} / {len(snap.slots):,} regions")
            if keep is not None and table.exists(str(keep)):
                table.selection_set(str(keep))
                table.see(str(keep))
            update_summary()
        else:
            visible_count.set("0 regions")
            progress_text.set("No session")
            approval_progress["value"]=0
        detail.set("Select a line to inspect its dialogue.")
        selection()

    def commit(value,keep=None):
        if state["busy"]: return
        stop()
        if state["data"]["history"].change(value):
            sync_reviews()
            refresh(keep)

    def apply_region(i,start,end):
        data=state["data"]
        snap=current()
        updated=edit_region([r.region for r in snap.slots],i,start,end,data["duration"])
        review=Review(updated[i],("Manually adjusted; verify by listening",))
        if drag["index"] is not None:
            # Preview edits during drag, create a single undo entry on release.
            data["history"].current=snap.with_review(i,review)
            sync_reviews()
            update_row(i)
            draw()
        else:
            commit(snap.with_review(i,review),i)

    def undo():
        if state["data"] and not state["busy"]:
            stop()
            state["data"]["history"].undo()
            sync_reviews()
            refresh()

    def redo():
        if state["data"] and not state["busy"]:
            stop()
            state["data"]["history"].redo()
            sync_reviews()
            refresh()

    def selected_index():
        return int(table.selection()[0]) if state["data"] and table.selection() and not state["busy"] else None

    def swap_selected(suggested=False):
        i=selected_index()
        if i is None: return
        data=state["data"]
        j=data["suggestions"].get(i)
        if suggested:
            if j is None:
                messagebox.showinfo("No suggestion","No strong adjacent duration-based swap suggestion for this line.")
                return
            if messagebox.askyesno("Confirm suggested swap",
                f"Swap audio assignments?\n\n{line_for(i).text}\n↔\n{line_for(j).text}\n\n"
                "Duration is only a hint; verify both recordings by listening."):
                commit(current().swap(i,j),i)
            return
        dialog=tk.Toplevel(root)
        dialog.title("Swap assignments")
        dialog.transient(root)
        dialog.grab_set()
        ttk.Label(dialog,text=f"Swap {line_for(i).name} with:",padding=10).pack(anchor="w")
        candidates=[k for k in range(len(current().slots)) if k!=i]
        if not candidates:
            dialog.destroy()
            return
        options=[f"{k+1}: {line_for(k).name} — {line_for(k).text}" for k in candidates]
        combo=ttk.Combobox(dialog,values=options,state="readonly",width=85)
        combo.pack(padx=10,pady=5)
        default=j if j in candidates else (i+1 if i+1 in candidates else i-1)
        combo.current(candidates.index(default))
        def apply():
            k=candidates[combo.current()]
            dialog.destroy()
            commit(current().swap(i,k),i)
        ttk.Button(dialog,text="Swap",command=apply).pack(pady=10)
        dialog.bind("<Return>",lambda e:apply())
        dialog.bind("<Escape>",lambda e:dialog.destroy())

    def mark_take(i,status):
        snap=current()
        if status=="Approved":
            assignment=snap.assignments[i]
            if assignment==UNASSIGNED:
                messagebox.showinfo("Assignment required","Assign this audio to a script line first (Edit > Assign dialogue).",parent=root)
                return False
            if any(j!=i and a==assignment and snap.states[j]=="Approved" for j,a in enumerate(snap.assignments)):
                if not messagebox.askyesno("Choose preferred take","Approve this take instead of the currently approved take? The previous approval will become Needs review.",parent=root):
                    return False
        commit(snap.mark(i,status),i)
        return True

    def assign_selected():
        i=selected_index()
        if i is None:return
        data=state["data"]
        snap=current()
        lines=data["lines"]
        counts=snap.groups(len(lines))
        dialog=tk.Toplevel(root)
        dialog.title("Assign dialogue / choose alternative take")
        dialog.transient(root)
        dialog.grab_set()
        ttk.Label(dialog,text="Choose the script line spoken in this audio region. Existing assignments are retained as alternative takes.",wraplength=620,padding=10).pack()
        query=tk.StringVar()
        ttk.Entry(dialog,textvariable=query,width=75).pack(padx=10,pady=4)
        listing=tk.Listbox(dialog,width=95,height=16,exportselection=False)
        listing.pack(padx=10,pady=4,fill="both",expand=True)
        visible=[]
        def update(*_):
            listing.delete(0,"end")
            visible.clear()
            needle=query.get().strip().casefold()
            if not needle or needle in "unassigned":
                visible.append(UNASSIGNED)
                listing.insert("end","(Unassigned — exclude audio)")
            for j,line in enumerate(lines):
                label=f"{line.name} | {line.character} | {line.text} | {len(counts[j])} active take(s)"
                if needle in label.casefold():
                    visible.append(j)
                    listing.insert("end",label)
            if snap.assignments[i] in visible:
                k=visible.index(snap.assignments[i])
                listing.selection_set(k)
                listing.see(k)
        def apply():
            choice=listing.curselection()
            if not choice:return
            a=visible[choice[0]]
            dialog.destroy()
            commit(snap.assign(i,a,len(lines)),i)
        query.trace_add("write",update)
        ttk.Button(dialog,text="Assign",command=apply).pack(pady=8)
        listing.bind("<Double-1>",lambda e:apply())
        dialog.bind("<Escape>",lambda e:dialog.destroy())
        update()

    def split_selected():
        i=selected_index()
        if i is None:return
        r=current().slots[i].region
        t=simpledialog.askfloat("Split region","Split at absolute recording time (seconds):",initialvalue=round((r.start+r.end)/2,6),parent=root)
        if t is None:return
        try: commit(current().split(i,t),i)
        except ValueError as exc: messagebox.showerror("Cannot split",str(exc),parent=root)

    def merge_selected():
        i=selected_index()
        if i is None:return
        if i+1>=len(current().slots):
            messagebox.showinfo("Cannot merge","No following chronological region.",parent=root)
            return
        if messagebox.askyesno("Merge regions","Merge this and the next chronological audio region, including the silence between them? Different script assignments will be cleared.",parent=root):
            commit(current().merge_next(i),i)

    def remove_selected():
        i=selected_index()
        if i is not None and messagebox.askyesno("Remove region","Remove this region from the session? The original recording will not be modified.",parent=root):
            commit(current().remove(i),min(i,len(current().slots)-2))

    def add_region():
        data=state["data"]
        if not data or state["busy"]:return
        start=simpledialog.askfloat("Add unassigned region","Start time (seconds):",initialvalue=0.,parent=root)
        if start is None:return
        end=simpledialog.askfloat("Add unassigned region","End time (seconds):",initialvalue=min(data["duration"],start+1),parent=root)
        if end is None:return
        try:
            snap,i=current().insert(start,end,data["duration"])
            commit(snap,i)
        except ValueError as exc:messagebox.showerror("Cannot add region",str(exc),parent=root)

    def script_coverage():
        data=state["data"]
        if not data or state["busy"]:return
        snap=current()
        dialog=tk.Toplevel(root)
        dialog.title("Script coverage and alternative takes")
        dialog.geometry("950x520")
        dialog.transient(root)
        dialog.grab_set()
        tree=ttk.Treeview(dialog,columns=("name","text","takes","status"),show="headings")
        for key,label,width in (("name","Expected filename",160),("text","Dialogue",480),("takes","Active takes",90),("status","Coverage",140)):
            tree.heading(key,text=label)
            tree.column(key,width=width)
        scroll=ttk.Scrollbar(dialog,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True,padx=10,pady=10)
        groups=snap.groups(len(data["lines"]))
        for a,line in enumerate(data["lines"]):
            indices=groups[a]
            status="Missing" if not indices else "Approved" if any(snap.states[i]=="Approved" for i in indices) else "Choose take" if len(indices)>1 else "Pending review"
            tree.insert("","end",iid=str(a),values=(line.name,line.text,len(indices),status))
        def go():
            choice=tree.selection()
            if not choice:return
            indices=groups[int(choice[0])]
            if not indices:return
            i=next((i for i in indices if snap.states[i]=="Approved"),indices[0])
            dialog.destroy()
            clear_filters()
            refresh(i)
        tree.bind("<Double-1>",lambda e:go())
        ttk.Button(dialog,text="Go to first/preferred take",command=go).pack(pady=5)

    def mark_selected(status=None,advance=False):
        i=selected_index()
        if i is None: return
        if status is None:
            dialog=tk.Toplevel(root)
            dialog.title("Review status")
            dialog.transient(root)
            dialog.grab_set()
            value=tk.StringVar(value=current().states[i])
            for s in STATES:
                ttk.Radiobutton(dialog,text=s,variable=value,value=s).pack(anchor="w",padx=12,pady=3)
            def apply():
                dialog.destroy()
                if value.get()=="Missing" and not messagebox.askyesno("Mark missing",
                    "Exclude this line from exports? Its audio slot is retained for reassignment."):
                    return
                mark_take(i,value.get())
            ttk.Button(dialog,text="Apply",command=apply).pack(pady=8)
            return
        if not mark_take(i,status):return
        if advance:
            next_row=next((x for x in table.get_children() if int(x)>i),None)
            if next_row is not None:
                table.selection_set(next_row)
                table.see(next_row)
                if winsound and state["data"]["audio"]: preview()

    def save_current():
        data=state["data"]
        if not data or state["busy"]: return False
        if game["doc"] is not None:
            try:
                updated,key=put_session(game["doc"],game["path"],data,current(),locations["output"],data.get("game_session_id"))
                save_game(game["path"],updated,expected=game["doc"])
                game["doc"]=updated
                data["game_session_id"]=key
                data["game_session_name"]=get_session(updated,key)["name"]
                data["saved_snapshot"]=current()
                data["output"]=locations["output"]
                data["saved_recognition"]=valid_evidence(data.get("recognition",{}),current())
                data["recovered"]=False
                from game_recovery import clear_recovery
                clear_recovery(game["path"])
                update_summary()
                return True
            except (OSError,ValueError) as exc:
                messagebox.showerror("Could not save game session",str(exc),parent=root)
                return False
        target=data["project_path"]
        if not target:
            p=filedialog.asksaveasfilename(defaultextension=".s2a",initialfile=data["script"].stem+".s2a",
                                            filetypes=[("Speech4Games project","*.s2a")])
            if not p: return False
            target=Path(p)
        try:
            if target.resolve()==recovery_path.resolve(): raise ValueError("Choose a project path outside the automatic recovery file.")
            save_project(target,data,current(),locations["output"],backup=True)
            data["project_path"]=target
            data["saved_snapshot"]=current()
            data["output"]=locations["output"]
            data["saved_recognition"]=valid_evidence(data.get("recognition",{}),current())
            data["recovered"]=False
            update_summary()
            return True
        except (OSError,ValueError) as exc:
            messagebox.showerror("Could not save project",str(exc))
            return False

    def allow_replace():
        data=state["data"]
        if not data or not dirty(data): return True
        answer=messagebox.askyesnocancel("Unsaved changes","Save project changes before continuing?")
        if answer is None: return False
        if answer:return save_current()
        if game["doc"] is not None:
            from game_recovery import clear_recovery
            clear_recovery(game["path"])
        return True

    recovery_path=settings_path().with_name("recovery.s2a")
    last_recovery=None

    def open_project(relocate=False,recover=False):
        if state["busy"]:return
        if game["doc"] is not None:
            messagebox.showinfo("Game project is active","Close the game project first to open a standalone session.",parent=root)
            return
        if not allow_replace():return
        if recover:
            if not recovery_path.is_file():
                messagebox.showinfo("No recovery","No automatic recovery file exists.",parent=root)
                return
            p=str(recovery_path)
        else:
            p=filedialog.askopenfilename(filetypes=[("Speech4Games project","*.s2a *.bak")])
            if not p: return
        overrides={}
        if relocate:
            try:
                inputs=project_inputs(p)
                for key,types in (("script",[("HTML","*.html *.htm")]),("audio",[("WAV","*.wav")])):
                    if inputs.get(key):
                        chosen=filedialog.askopenfilename(parent=root,title=f"Locate unchanged {key} source",filetypes=types)
                        if not chosen:return
                        overrides[key]=chosen
            except (OSError,ValueError,TypeError) as exc:
                messagebox.showerror("Could not read project",str(exc),parent=root)
                return
        stop()
        state["generation"]+=1
        generation=state["generation"]
        state["busy"]=True
        status.set("Opening project and verifying source files…")
        update_buttons()
        previous=state["data"]
        def work():
            try:
                started=time.perf_counter()
                data=load_project(Path(p),overrides,previous)
                data["timing"]=f"Opened in {time.perf_counter()-started:.2f}s"+(" (reused audio analysis)" if data["pcm_reused"] else "")
                if overrides: data["recovered"]=True
                if recover or Path(p).suffix==".bak" or Path(p).resolve()==recovery_path.resolve():
                    data["project_path"]=None
                    data["recovered"]=True
                results.put((generation,data,None))
            except Exception as exc:
                results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def clear_session():
        nonlocal view
        stop()
        state["generation"]+=1
        state["data"]=None
        view=View.full(1)
        table.delete(*table.get_children())
        clear_filters()
        refresh()
        status.set("Select a script and recording, then Analyze.")

    def use_game(path,document):
        nonlocal syncing
        game.update(path=Path(path).resolve(),doc=document)
        game_label.set(document["name"])
        clear_session()
        settings=settings_values(document,game["path"])
        syncing=True
        try:
            values["script"].set("")
            values["audio"].set("")
            values["character"].set("")
        finally:syncing=False
        locations["output"]=settings["output"]
        root.title(f"Speech4Games 1.9.1 — {document['name']}")

    def create_game(path,document):
        if state["busy"] or not allow_replace():return
        try:
            save_game(path,document,create=True)
            use_game(path,document)
            game_manager()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot create game",str(exc),parent=root)

    def open_game(path=None):
        if state["busy"] or not allow_replace():return
        if path is None:
            p=filedialog.askopenfilename(parent=root,filetypes=[("Speech4Games game project","*.s4g")])
            if not p:return
            path=Path(p)
        try:
            document=load_game(path)
            use_game(path,document)
            game_manager()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot open game",str(exc),parent=root)

    def update_game(document):
        save_game(game["path"],document,expected=game["doc"])
        game["doc"]=document
        game_label.set(document["name"])
        root.title(f"Speech4Games 1.9.1 — {document['name']}")
        data=state["data"]
        if data and data.get("game_session_id"):
            data["game_session_name"]=get_session(document,data["game_session_id"])["name"]
            update_summary()

    def new_game_session():
        if state["busy"] or not allow_replace():return
        settings=settings_values(game["doc"],game["path"])
        script=filedialog.askopenfilename(parent=root,title="Choose the recording-session script sheet",
                       initialdir=settings["batches"] or (str(Path(settings["master"]).parent) if settings["master"] else None),
                       filetypes=[("AC HTML","*.html *.htm")])
        if not script:return
        audio=filedialog.askopenfilename(parent=root,title="Choose the session recording (Cancel for estimate only)",
                                        initialdir=settings["recordings"] or None,filetypes=[("PCM WAV","*.wav")])
        clear_session()
        values["script"].set(script)
        values["audio"].set(audio or "")
        values["character"].set("")
        locations["output"]=settings["output"]
        status.set("New game session. Analyze, review, then Save to store it inside the game project.")

    def open_game_session(key,relink=False):
        if state["busy"] or not allow_replace():return
        overrides={}
        if relink:
            entry=get_session(game["doc"],key)
            if not entry:return
            for source,types in (("script",[("AC HTML","*.html *.htm")]),("audio",[("PCM WAV","*.wav")])):
                if entry["session"]["inputs"].get(source):
                    p=filedialog.askopenfilename(parent=root,title=f"Locate unchanged {source}",filetypes=types)
                    if not p:return
                    overrides[source]=p
        stop()
        state["generation"]+=1
        generation=state["generation"]
        state["busy"]=True
        status.set("Opening game session and verifying source files…")
        update_buttons()
        previous=state["data"]
        path,document=game["path"],game["doc"]
        def work():
            try:
                started=time.perf_counter()
                data=open_session(path,document,key,previous,overrides)
                if overrides:data["recovered"]=True
                data["timing"]=f"Opened in {time.perf_counter()-started:.2f}s"
                results.put((generation,data,None))
            except Exception as exc:results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def game_manager():
        if state["busy"]:return
        from game_gui import show_game_manager
        stop()
        data=state["data"]
        show_game_manager(root,game["path"],game["doc"],
                          {"create":create_game,"new":new_game_dialog,"open":open_game,
                           "update":update_game,"new_session":new_game_session,"session":open_game_session,
                           "relink":lambda key:open_game_session(key,True)},
                          data.get("game_session_id") if data else None)

    def new_game_dialog():
        if state["busy"]:return
        from game_gui import show_game_manager
        show_game_manager(root,None,None,{"create":create_game,"new":new_game_dialog,"open":open_game})

    def close_game():
        if state["busy"] or not allow_replace():return
        game.update(path=None,doc=None)
        game_label.set("No game project")
        clear_session()
        root.title("Speech4Games 1.9.1 — Alignment & review")

    def close_active_session():
        if state["busy"] or not allow_replace():return
        clear_session()

    def recover_game_session():
        if state["busy"] or not game["doc"]:return
        from game_recovery import recovery_file,read_recovery,clear_recovery
        path=game["path"]
        if not recovery_file(path).is_file():
            messagebox.showinfo("No recovery","No recovery file for this game.",parent=root)
            return
        if state["data"] and dirty(state["data"]):
            messagebox.showinfo("Unsaved session","Save or close the current session before recovering.",parent=root)
            return
        try:
            document,key=read_recovery(path)
            if not messagebox.askyesno("Recover game session","Restore the unsaved session metadata from this game's recovery file? The previous game file will be backed up.",parent=root):return
            # Verify original source fingerprints before changing saved metadata.
            open_session(path,document,key,state["data"])
            update_game(document)
            clear_recovery(path)
            open_game_session(key)
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot recover",str(exc),parent=root)

    def autosave():
        nonlocal last_recovery
        data=state["data"]
        if data and not state["busy"] and drag["index"] is None and dirty(data):
            evidence=valid_evidence(data.get("recognition",{}),current())
            key=(id(data),current(),evidence,locations["output"],id(game["doc"]))
            if key!=last_recovery:
                try:
                    recovery_path.parent.mkdir(parents=True,exist_ok=True)
                    if game["doc"] is not None:
                        from game_recovery import write_recovery
                        write_recovery(game["path"],game["doc"],data,current(),locations["output"])
                    else:save_project(recovery_path,data,current(),locations["output"])
                    last_recovery=key
                except (OSError,ValueError) as exc:
                    status.set("Automatic recovery save failed: "+str(exc))
        root.after(30000,autosave)

    def selection(_event=None):
        nonlocal view
        data=state["data"]
        chosen=table.selection()
        if data and chosen:
            i=int(chosen[0])
            line=line_for(i)
            detail.set(f"{line.name}  ·  {line.character} — {line.text}")
            r=data["reviews"][i].region
            if drag["index"] is None:
                view=view.reveal(r.start,r.end)
        draw()
        update_buttons()

    def select_canvas(event):
        data=state["data"]
        if not data or state["busy"]: return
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
                    drag.update(index=i,edge=edge,original=current())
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
        point=view.at(event.x/max(1,canvas.winfo_width()))
        if snap_enabled.get() and not (event.state & 0x0001):
            point=snap_time(point,data["levels"],data["step"],edge=drag["edge"])
        start,end=drag_bounds(regions,i,drag["edge"],point,data["duration"])
        apply_region(i,start,end)

    def release_canvas(_event):
        if drag["index"] is not None:
            i=drag["index"]
            changed=current()
            state["data"]["history"].current=drag["original"]
            drag.update(index=None,edge=None,original=None)
            commit(changed,i)
            sync_reviews()
            refresh(i)

    def analyze():
        if state["busy"] or not allow_replace(): return
        stop()
        state["generation"]+=1
        snapshot={k:v.get().strip() for k,v in values.items()}
        generation=state["generation"]
        state["busy"]=True
        status.set("Analyzing recording…")
        update_buttons()
        previous=state["data"]
        def work():
            try:
                started=time.perf_counter()
                script=Path(snapshot["script"]).resolve()
                lines=read_script(script,snapshot["character"] or None)
                audio=Path(snapshot["audio"]).resolve() if snapshot["audio"] else None
                snapshot["script"]=str(script)
                snapshot["audio"]=str(audio) if audio else ""
                hashes={"script":fingerprint(script),"audio":fingerprint(audio) if audio else None}
                pcm,reused=cached_pcm(audio,hashes["audio"],previous) if audio else (None,False)
                levels,step,duration=(pcm.levels,pcm.step,pcm.duration) if pcm else ([],0.02,0)
                decoded=time.perf_counter()
                mode=snapshot["mode"]
                if mode=="Free takes" and not audio:
                    raise ValueError("Free takes mode requires a WAV recording.")
                if mode=="Free takes":
                    free=free_takes(levels,step,duration,float(snapshot["threshold"]),float(snapshot["gap"]),float(snapshot["leading"]),float(snapshot["trailing"]))
                    reviews=free.slots
                    summary="Free takes: audio detected without script assignments."
                elif not audio or mode=="Estimate only":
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
                original=free if mode=="Free takes" else Snapshot.initial(reviews)
                finished=time.perf_counter()
                timing=(f"Analyzed in {finished-started:.2f}s (input/audio {decoded-started:.2f}s, alignment {finished-decoded:.2f}s)"
                        + (" · reused audio analysis" if reused else ""))
                if fingerprint(script)!=hashes["script"] or (audio and fingerprint(audio)!=hashes["audio"]):
                    raise ValueError("Input changed during analysis. Analyze again.")
                data=dict(script=script,audio=audio,lines=lines,pcm=pcm,peaks=pcm.peaks if pcm else None,timing=timing,
                          duration=duration,levels=levels,step=step,summary=summary,
                          original=original,history=History(original),saved_snapshot=original,
                          project_path=None,inputs=snapshot,hashes=hashes)
                results.put((generation,data,None))
            except Exception as exc:
                results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll():
        nonlocal view,syncing
        try:
            while True:
                generation,data,error=results.get_nowait()
                state["busy"]=False
                if generation==state["generation"]:
                    if error:
                        status.set("Analysis failed: "+error)
                    else:
                        stop()
                        state["data"]=data
                        approved_only.set(True)
                        sync_reviews()
                        syncing=True
                        try:
                            for key,value in data["inputs"].items():
                                if key in values: values[key].set(value)
                        finally:
                            syncing=False
                        if "output" in data: locations["output"]=data["output"]
                        view=View.full(data["duration"])
                        clear_filters()
                        table.delete(*table.get_children())
                        refresh()
                update_buttons()
        except queue.Empty:
            pass
        root.after(100,poll)

    def play_index(i):
        data=state["data"]
        if not winsound or not data or not data["audio"] or state["busy"]: return
        region=data["reviews"][i].region
        try:
            winsound.PlaySound(None,0)
            preview_wav(data["audio"],preview_path,region)
            winsound.PlaySound(str(preview_path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            if playback["cursor_timer"] is not None:
                root.after_cancel(playback["cursor_timer"])
            playback["region"]=region
            playback["started"]=time.monotonic()
            tick_playhead()
            if table.exists(str(i)):
                table.selection_set(str(i))
                table.see(str(i))
            playback["timer"]=root.after(max(1,math.ceil((region.end-region.start+.15)*1000)),
                                         lambda: finish_clip(i))
        except (OSError,ValueError,RuntimeError,wave.Error) as exc:
            stop()
            messagebox.showerror("Preview failed",str(exc))

    def finish_clip(i):
        playback["timer"]=None
        if playback["loop"]:
            play_index(i)
        elif playback["sequence"]:
            advance(i)
        else:
            stop()

    def loop_selected():
        selected=table.selection()
        if selected:
            stop()
            playback["loop"]=True
            play_index(int(selected[0]))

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
        if not data or not selected or state["busy"]: return
        i=int(selected[0])
        region=data["reviews"][i].region
        stop()
        dialog=tk.Toplevel(root)
        dialog.title("Adjust region")
        dialog.transient(root)
        dialog.grab_set()
        ttk.Label(dialog,text=line_for(i).text,wraplength=460,padding=10).grid(row=0,column=0,columnspan=2)
        start=tk.StringVar(value=f"{region.start:.6f}")
        end=tk.StringVar(value=f"{region.end:.6f}")
        for row,(label,var) in enumerate((("Start (seconds)",start),("End (seconds)",end)),1):
            ttk.Label(dialog,text=label).grid(row=row,column=0,padx=10,pady=5)
            ttk.Entry(dialog,textvariable=var).grid(row=row,column=1,padx=10,pady=5)
        def apply():
            try:
                apply_region(i,float(start.get()),float(end.get()))
                dialog.destroy()
            except ValueError as exc:
                messagebox.showerror("Invalid boundary",str(exc),parent=dialog)
        ttk.Button(dialog,text="Apply",command=apply).grid(row=3,column=1,padx=10,pady=10)
        ttk.Button(dialog,text="Cancel",command=dialog.destroy).grid(row=3,column=0,padx=10,pady=10)
        dialog.bind("<Return>",lambda event:apply())
        dialog.bind("<Escape>",lambda event:dialog.destroy())

    def reset_regions():
        data=state["data"]
        if data and not state["busy"] and messagebox.askyesno("Reset project","Restore original regions, assignments and review states?"):
            commit(data["original"])

    def export_plan(title):
        data=state["data"]
        plan=current().plan_export(data["lines"], approved_only.get())
        if not plan.regions:
            messagebox.showinfo("Nothing to export",plan.summary,parent=root)
            return None
        if game["doc"] is not None:
            from script_revisions import incompatible_exports
            master=settings_values(game["doc"],game["path"])["master"]
            if master:
                try:
                    invalid=incompatible_exports(read_script(Path(master)),data["lines"],plan.regions)
                except (OSError,ValueError) as exc:
                    messagebox.showerror("Cannot verify current master script",str(exc),parent=root)
                    return None
                if invalid:
                    messagebox.showerror("Outdated dialogue",f"{len(invalid)} export line(s) no longer match the game master sheet. Re-record or use a current session before exporting. Examples: "+", ".join(invalid[:5]),parent=root)
                    return None
        warning=("\n\nThis export includes lines you have not approved."
                 if not plan.approved_only and (plan.unreviewed or plan.needs_review) else "")
        if not messagebox.askyesno(title,plan.summary+warning+"\n\nContinue?",parent=root):
            return None
        return plan

    def deliver_to_unity():
        data=state["data"]
        if state["busy"] or not data or not data["audio"] or not game["doc"]:
            messagebox.showinfo("Game session required","Open a recording session in a game project first.",parent=root)
            return
        settings=settings_values(game["doc"],game["path"])
        if not settings["master"] or not settings["speech"]:
            messagebox.showinfo("Configure AC delivery","Set a master script and Unity Speech folder in the game project.",parent=root)
            return
        plan=current().plan_export(data["lines"],True)
        if not plan.regions:
            messagebox.showinfo("No approved takes","Approve recordings first.",parent=root)
            return
        if not messagebox.askyesno("Deliver approved WAVs to Unity",
              f"Export {len(plan.regions)} approved takes at their exact AC Resources paths under:\n{settings['speech']}\n\n"
              "Lossless PCM extraction; byte-identical files are accepted. Different existing WAVs or competing audio formats stop the batch. Save the session and continue?",parent=root):return
        if not save_current():return
        stop()
        try:
            from delivery import deliver
            root.config(cursor="watch")
            root.update_idletasks()
            master=read_script(Path(settings["master"]))
            updated,written,identical=deliver(game["doc"],game["path"],data,current(),settings["speech"],master)
            try:update_game(updated)
            except (OSError,ValueError) as exc:
                raise RuntimeError(f"Audio delivery completed, but receipts could not be saved: {exc}. Re-run delivery to register identical files.") from exc
            status.set(f"Delivered {len(written)} WAVs; {len(identical)} byte-identical WAVs retained. Receipts saved.")
            messagebox.showinfo("Delivery complete",status.get(),parent=root)
        except (OSError,ValueError,RuntimeError,wave.Error) as exc:
            messagebox.showerror("Delivery failed",str(exc),parent=root)
        finally:root.config(cursor="")

    def export_audio():
        data=state["data"]
        if not data or not data["audio"] or state["busy"]: return
        stop()
        plan=export_plan("Review WAV export")
        if plan is None: return
        regions=plan.regions
        dialog=tk.Toplevel(root)
        dialog.title("WAV export options")
        dialog.transient(root)
        dialog.grab_set()
        ttk.Label(dialog,text=f"{len(regions)} recordings · source sample rate preserved",padding=10).grid(row=0,column=0,columnspan=2)
        mono=tk.BooleanVar(value=export_preferences["mono"]=="1")
        bits=tk.StringVar(value=export_preferences["bits"])
        fade=tk.StringVar(value=export_preferences["fade"])
        existing=tk.StringVar(value="fail")
        ttk.Checkbutton(dialog,text="Convert to mono (average channels)",variable=mono).grid(row=1,column=0,columnspan=2,sticky="w",padx=10)
        ttk.Label(dialog,text="Bit depth (0 = preserve)").grid(row=2,column=0,padx=10,pady=4,sticky="w")
        ttk.Combobox(dialog,textvariable=bits,values=("0","16","24","32"),state="readonly",width=12).grid(row=2,column=1,padx=10,pady=4)
        ttk.Label(dialog,text="Fade in/out (ms each)").grid(row=3,column=0,padx=10,pady=4,sticky="w")
        ttk.Entry(dialog,textvariable=fade,width=14).grid(row=3,column=1,padx=10,pady=4)
        ttk.Label(dialog,text="Existing files").grid(row=4,column=0,padx=10,pady=4,sticky="w")
        ttk.Combobox(dialog,textvariable=existing,values=("fail","skip","replace"),state="readonly",width=12).grid(row=4,column=1,padx=10,pady=4)
        ttk.Label(dialog,text="Preserve bit depth, stereo and 0 ms fade for lossless extraction. Replace overwrites existing WAVs.",wraplength=390,padding=10).grid(row=5,column=0,columnspan=2)
        def run():
            try:
                options=ExportOptions(mono.get(),int(bits.get()),float(fade.get()),existing.get())
            except ValueError as exc:
                messagebox.showerror("Invalid export settings",str(exc),parent=dialog)
                return
            folder=filedialog.askdirectory(parent=dialog,title="Choose WAV output folder",initialdir=locations["output"] or str(data["audio"].parent))
            if not folder: return
            if options.existing=="replace" and not messagebox.askyesno("Replace recordings",
                    "Existing matching WAV files will be overwritten without keeping backups. Continue?",parent=dialog):
                return
            dialog.destroy()
            export_preferences.update(mono="1" if options.mono else "0",bits=str(options.bits),
                                      fade=str(options.fade_ms),existing=options.existing)
            try:
                root.config(cursor="watch")
                root.update_idletasks()
                if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                    raise ValueError("Source files changed. Reanalyze before export.")
                result=export_processed(data["audio"],Path(folder),regions,options)
                locations["output"]=folder
                status.set(f"Exported {len(result.written)} WAV files ({len(result.replaced)} replaced); {len(result.skipped)} skipped.")
                messagebox.showinfo("Export complete",status.get())
            except (OSError,ValueError,RuntimeError,wave.Error) as exc:
                messagebox.showerror("WAV export failed",str(exc))
            finally:
                root.config(cursor="")
        ttk.Button(dialog,text="Export…",command=run).grid(row=6,column=1,padx=10,pady=10)
        ttk.Button(dialog,text="Cancel",command=dialog.destroy).grid(row=6,column=0,padx=10,pady=10)

    def export():
        data=state["data"]
        if not data: return
        stop()
        plan=export_plan("Review Audacity label export")
        if plan is None: return
        regions=plan.regions
        p=filedialog.asksaveasfilename(defaultextension=".txt",
            initialfile=data["script"].stem+"_labels.txt",filetypes=[("Audacity labels","*.txt")])
        if not p: return
        try:
            target=Path(p)
            if target.resolve()==data["script"].resolve() or (data["audio"] and target.resolve()==data["audio"].resolve()):
                raise ValueError("Output must not replace an input file.")
            if target.resolve()==data["project_path"] or (game["path"] and target.resolve()==game["path"].resolve()):
                raise ValueError("Labels cannot replace the project file.")
            if game["path"] and target.resolve() in (game["path"].with_suffix(".s4g.bak"),game["path"].with_suffix(".s4g.recovery")):
                raise ValueError("Labels cannot replace game recovery or backup files.")
            if fingerprint(data["script"])!=data["hashes"]["script"] or (data["audio"] and fingerprint(data["audio"])!=data["hashes"]["audio"]):
                raise ValueError("Source files changed. Reanalyze before export.")
            write_labels(target,regions,overwrite=True)
            status.set(f"Saved {len(regions)} labels to {target}")
        except (OSError,ValueError) as exc:
            messagebox.showerror("Export failed",str(exc))

    analyze_button=ttk.Button(mode_bar,text="Analyze",command=analyze,style="Accent.TButton")
    analyze_button.pack(side="right")
    preview_button=ttk.Button(controls,text="Play selected",command=preview,style="Accent.TButton")
    preview_button.pack(side="left")
    ttk.Button(controls,text="Stop",command=stop).pack(side="left",padx=4)
    sequence_button=ttk.Button(controls,text="Play onward",command=play_sequence)
    sequence_button.pack(side="left",padx=4)
    loop_button=ttk.Button(controls,text="Loop selected",command=loop_selected)
    loop_button.pack(side="left",padx=4)
    ttk.Separator(controls,orient="vertical").pack(side="left",fill="y",padx=8)
    wav_button=ttk.Button(controls,text="Export WAVs…",command=export_audio,style="Accent.TButton")
    wav_button.pack(side="right")
    export_button=ttk.Button(controls,text="Export labels…",command=export)
    export_button.pack(side="right",padx=5)
    ttk.Checkbutton(controls,text="Approved only",variable=approved_only).pack(side="right",padx=6)

    edit_button=ttk.Button(navigation,text="Edit boundaries…",command=edit_selected)
    edit_button.pack(side="left",padx=(0,3))
    reset_button=ttk.Button(navigation,text="Reset edits",command=reset_regions)
    reset_button.pack(side="left",padx=3)
    ttk.Button(navigation,text="Zoom +",command=lambda:zoom(2)).pack(side="left",padx=3)
    ttk.Button(navigation,text="Zoom −",command=lambda:zoom(.5)).pack(side="left",padx=3)
    ttk.Button(navigation,text="Fit",command=full_view).pack(side="left",padx=3)
    ttk.Button(navigation,text="Focus selected",command=focus_region).pack(side="left",padx=3)
    ttk.Checkbutton(navigation,text="Snap",variable=snap_enabled).pack(side="left",padx=3)
    horizontal.configure(command=scroll_view)

    open_button=ttk.Button(project_bar,text="Open game…",command=lambda:open_game())
    open_button.pack(side="left")
    save_button=ttk.Button(project_bar,text="Save",command=save_current)
    save_button.pack(side="left",padx=4)
    undo_button=ttk.Button(project_bar,text="Undo",command=undo)
    undo_button.pack(side="left",padx=4)
    redo_button=ttk.Button(project_bar,text="Redo",command=redo)
    redo_button.pack(side="left",padx=4)

    visible_count=tk.StringVar(value="0 regions")
    ttk.Label(review_bar,text="Dialogue review",style="Section.TLabel").pack(side="left")
    ttk.Combobox(review_bar,textvariable=review_filter,values=FILTERS,state="readonly",width=19).pack(side="left",padx=8)
    ttk.Label(review_bar,text="Search").pack(side="left",padx=(6,3))
    search_entry=ttk.Entry(review_bar,textvariable=review_search,width=24)
    search_entry.pack(side="left",fill="x",expand=True)
    ttk.Checkbutton(review_bar,text="Flagged only",variable=flagged_only,command=lambda:(stop(),refresh())).pack(side="left",padx=8)
    ttk.Label(review_bar,textvariable=visible_count,style="Muted.TLabel").pack(side="right")
    def clear_filters():
        flagged_only.set(False)
        if review_search.get():review_search.set("")
        if review_filter.get()!="All regions":review_filter.set("All regions")

    ttk.Button(review_bar,text="Clear",command=lambda:(clear_filters(),refresh())).pack(side="right",padx=5)
    def filters_changed(*_):
        stop()
        refresh()
    review_filter.trace_add("write",filters_changed)
    review_search.trace_add("write",filters_changed)

    approve_button=ttk.Button(review_actions,text="Approve & next",command=lambda:mark_selected("Approved",True),style="Accent.TButton")
    approve_button.pack(side="left")
    mark_button=ttk.Button(review_actions,text="Review status…",command=mark_selected)
    mark_button.pack(side="left",padx=4)
    assign_button=ttk.Button(review_actions,text="Assign…",command=assign_selected)
    assign_button.pack(side="left",padx=4)
    split_button=ttk.Button(review_actions,text="Split…",command=split_selected)
    split_button.pack(side="left",padx=4)
    swap_button=ttk.Button(review_actions,text="Swap…",command=swap_selected)
    swap_button.pack(side="left",padx=4)
    suggest_button=ttk.Button(review_actions,text="Suggested swap",command=lambda:swap_selected(True))
    suggest_button.pack(side="left",padx=4)
    ttk.Button(review_actions,text="Script coverage…",command=script_coverage).pack(side="right")
    def quality_manager():
        data=state["data"]
        if state["busy"] or not data or not data["audio"]:
            messagebox.showinfo("Recording required","Analyze a WAV or open a saved recording project first.",parent=root)
            return
        from quality_gui import show_quality
        stop()
        def go(i):
            clear_filters()
            refresh(i)
        show_quality(root,data,current,go,lambda i:commit(current().mark(i,"Needs review"),i))

    def production_manager():
        if game["doc"] is not None:
            game_manager()
            return
        from production_gui import show_production
        stop()
        show_production(root,values["script"].get(),locations["output"])
    def recognition_manager():
        data=state["data"]
        if state["busy"] or not data or not data["audio"]:
            messagebox.showinfo("Recording required","Analyze a WAV recording or open a saved project first.",parent=root)
            return
        from recognition_gui import show_recognition
        stop()
        show_recognition(root,data,current,
                         lambda a,b:commit(current().swap(a,b),a),
                         lambda i:commit(current().mark(i,"Needs review"),i),
                         selected_index(),on_change=update_summary,
                         apply_assignments=lambda snapshot,i:commit(snapshot,i))
    ttk.Button(project_bar,text="Game project…",command=game_manager).pack(side="right")
    ttk.Button(project_bar,text="Audio quality…",command=quality_manager).pack(side="right",padx=4)
    ttk.Button(project_bar,text="Verify speech…",command=recognition_manager).pack(side="right",padx=4)
    menu=tk.Menu(root)
    file_menu=tk.Menu(menu,tearoff=False)
    file_menu.add_command(label="New game project…",command=new_game_dialog)
    file_menu.add_command(label="Open game project…",command=open_game)
    file_menu.add_command(label="Game project manager…",command=game_manager)
    file_menu.add_separator()
    file_menu.add_command(label="Open standalone session…",command=open_project)
    file_menu.add_command(label="Open with relocated sources…",command=lambda:open_project(relocate=True))
    file_menu.add_command(label="Save project",command=save_current,accelerator="Ctrl+S")
    file_menu.add_command(label="Recover game session…",command=recover_game_session)
    file_menu.add_command(label="Close active session",command=close_active_session)
    file_menu.add_command(label="Close game project",command=close_game)
    file_menu.add_command(label="Open last standalone recovery…",command=lambda:open_project(recover=True))
    file_menu.add_separator()
    file_menu.add_command(label="Exit",command=lambda:close())
    menu.add_cascade(label="File",menu=file_menu)
    edit_menu=tk.Menu(menu,tearoff=False)
    edit_menu.add_command(label="Undo",command=undo)
    edit_menu.add_command(label="Redo",command=redo)
    edit_menu.add_command(label="Swap assignment…",command=swap_selected)
    edit_menu.add_command(label="Review status…",command=mark_selected)
    edit_menu.add_separator()
    edit_menu.add_command(label="Assign dialogue / alternative take…",command=assign_selected)
    edit_menu.add_command(label="Split selected region…",command=split_selected)
    edit_menu.add_command(label="Merge with next region…",command=merge_selected)
    edit_menu.add_command(label="Add unassigned region…",command=add_region)
    edit_menu.add_command(label="Remove selected region…",command=remove_selected)
    edit_menu.add_command(label="Script coverage…",command=script_coverage)
    menu.add_cascade(label="Edit",menu=edit_menu)
    tools_menu=tk.Menu(menu,tearoff=False)
    tools_menu.add_command(label="Production manager…",command=production_manager)
    tools_menu.add_command(label="Deliver approved WAVs to Unity…",command=deliver_to_unity)
    tools_menu.add_command(label="Local speech verification…",command=recognition_manager)
    tools_menu.add_command(label="Audio quality control…",command=quality_manager)
    menu.add_cascade(label="Tools",menu=tools_menu)
    help_menu=tk.Menu(menu,tearoff=False)
    help_menu.add_command(label="Quick guide",command=lambda:messagebox.showinfo("Quick guide","Analyze an HTML + WAV pair. Space previews; Enter approves and advances. Drag yellow handles or F2 to edit. Save projects with Ctrl+S. Export approved WAVs. Tools contains production and speech verification.",parent=root))
    help_menu.add_command(label="About",command=lambda:messagebox.showinfo("About","Speech4Games 1.9.1\nFrom recorded dialogue to game-ready audio.\n\nAlign · Verify · Edit · Export\n\nLocal voice-over production for game developers.\nAutomatic alignment, non-destructive editing, review,\noptional offline speech recognition, quality control and production tracking.\n\nAdventure Creator script support · MIT license",parent=root))
    menu.add_cascade(label="Help",menu=help_menu)
    root.configure(menu=menu)
    def change_theme(*_):
        apply_theme(root,theme_name.get())
        draw()
    theme_picker.bind("<<ComboboxSelected>>",change_theme)
    apply_theme(root,theme_name.get())
    for variable in values.values(): variable.trace_add("write",inputs_changed)
    table.bind("<<TreeviewSelect>>",selection)
    table.bind("<Double-1>",lambda e:preview())
    table.bind("<Return>",lambda e:(mark_selected("Approved",True),"break")[1])
    def toggle_playback():
        if playback["started"] is not None: stop()
        else: preview()
    table.bind("<space>",lambda e:(toggle_playback(),"break")[1])
    table.bind("<Key-s>",lambda e:(mark_selected("Needs review"),"break")[1])
    table.bind("<Control-z>",lambda e:(undo(),"break")[1])
    table.bind("<Control-Shift-Z>",lambda e:(redo(),"break")[1])
    root.bind("<Control-s>",lambda e:save_current())
    root.bind("<Control-f>",lambda e:(search_entry.focus_set(),search_entry.selection_range(0,"end"),"break")[2])
    table.bind("<F2>",lambda e:edit_selected())
    table.bind("<F3>",lambda e:(assign_selected(),"break")[1])
    table.bind("<F4>",lambda e:(split_selected(),"break")[1])
    canvas.bind("<Configure>",draw)
    canvas.bind("<Button-1>",select_canvas)
    canvas.bind("<B1-Motion>",drag_canvas)
    canvas.bind("<ButtonRelease-1>",release_canvas)
    canvas.bind("<MouseWheel>",wheel)
    canvas.bind("<Button-4>",wheel)
    canvas.bind("<Button-5>",wheel)
    def close():
        if state["busy"]:
            messagebox.showinfo("Operation in progress","Finish the current operation before closing.",parent=root)
            return
        if not allow_replace(): return
        stop()
        try:
            save_settings({**{k:v.get() for k,v in values.items()},**locations,**export_preferences,
                           "snap":"1" if snap_enabled.get() else "0","theme":theme_name.get(),
                           "advanced":"1" if advanced_open.get() else "0",
                           "last_game":str(game["path"]) if game["path"] else ""})
        except OSError as exc:
            messagebox.showwarning("Settings not saved",str(exc),parent=root)
        temp.cleanup()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    update_buttons()
    if smoke_test:
        try:
            root.update_idletasks()
            draw()
            theme_name.set("Light")
            change_theme()
            advanced_open.set(True)
            show_advanced()
            root.update_idletasks()
            theme_name.set("Dark")
            change_theme()
            root.update_idletasks()
            from production import script_html
            from speech2audacity import Line
            from game_project import new_game
            from game_gui import show_game_manager
            fixture=Path(temp.name)/"smoke"
            fixture.mkdir()
            sheet=fixture/"master.html"
            audio=fixture/"recording.wav"
            lines=[Line("1","Actor","Test line","Actor1","Resources/Speech/Actor1")]
            sheet.write_text(script_html(lines),encoding="utf-8")
            with wave.open(str(audio),"wb") as w:
                w.setparams((1,2,1000,0,"NONE","not compressed"))
                w.writeframes(b"\0\0"*200+b"\x00\x20"*600+b"\0\0"*200)
            path=fixture/"Test.s4g"
            doc=new_game("Synthetic test",path,{"master":str(sheet)})
            save_game(path,doc,create=True)
            use_game(path,doc)
            values["script"].set(str(sheet))
            values["audio"].set(str(audio))
            analyze()
            generation,data,error=results.get(timeout=20)
            if error:raise RuntimeError(error)
            assert generation==state["generation"]
            state["busy"]=False
            state["data"]=data
            view=View.full(data["duration"])
            sync_reviews()
            refresh(0)
            assert table.exists("0")
            commit(current().mark(0,"Approved"),0)
            assert current().states==("Approved",)
            undo()
            assert current().states==("Unreviewed",)
            redo()
            assert current().states==("Approved",)
            assert save_current()
            assert len(load_game(path)["sessions"])==1
            review_search.set("unmatched")
            assert not table.get_children()
            clear_filters()
            assert table.exists("0")
            manager=show_game_manager(root,path,game["doc"],{},data["game_session_id"])
            root.update_idletasks()
            manager.destroy()
            root.update_idletasks()
        finally:
            temp.cleanup()
            root.destroy()
        return
    root.after(100,poll)
    root.after(30000,autosave)
    if saved.get("last_game") and Path(saved["last_game"]).is_file():
        root.after(150,lambda:open_game(Path(saved["last_game"])))
    root.mainloop()
