"""Master-script revision preview and incremental recording sheet generation."""
from __future__ import annotations

from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox

from game_project import settings_values,language_targets,configure_game,set_language_target,overview
from speech2audacity import read_script
from script_revisions import (saved_revision,baseline_lines,compare_scripts,capture_revision,import_revision,
                              acknowledge,worklist,recording_entries)
from production import create_batches
from ui_theme import active_palette,configure_tags


def show_revisions(parent,path,doc,language,on_save):
    window=tk.Toplevel(parent)
    window.configure(background=active_palette(parent).background)
    window.title(f"Speech4Games — Script revisions ({language})")
    window.geometry("1130x730")
    window.minsize(890,560)
    window.transient(parent)
    window.grab_set()
    window.columnconfigure(0,weight=1)
    window.rowconfigure(3,weight=1)
    state={"doc":doc,"candidate":None,"changes":(),"items":(),"busy":False,"closed":False}
    results=queue.Queue()
    def target():
        if language=="Original":
            v=settings_values(state["doc"],path)
            return v["master"],v["speech"]
        t=language_targets(state["doc"],path)[language]
        return t["master"],t["speech"]
    master,speech=target()
    selected_path=tk.StringVar(value=master)
    status=tk.StringVar(value="Capture an initial master sheet, or compare an updated complete AC export.")
    filter_value=tk.StringVar(value="Pending work")
    include_assets=tk.BooleanVar(value=False)
    by_actor=tk.BooleanVar(value=True)
    size=tk.StringVar(value="100")
    details=tk.StringVar(value="Select a row to compare previous and current dialogue.")
    header=ttk.Frame(window,padding=10)
    header.grid(row=0,column=0,sticky="ew")
    header.columnconfigure(1,weight=1)
    ttk.Label(header,text="Master script",style="Section.TLabel").grid(row=0,column=0,sticky="w")
    ttk.Entry(header,textvariable=selected_path).grid(row=0,column=1,sticky="ew",padx=6)
    def browse():
        p=filedialog.askopenfilename(parent=window,filetypes=[("AC HTML","*.html *.htm")],
                                      initialdir=str(Path(selected_path.get()).parent) if selected_path.get() else None)
        if p:selected_path.set(p)
    ttk.Button(header,text="Browse…",command=browse).grid(row=0,column=2)
    tools=ttk.Frame(window,padding=(10,0))
    tools.grid(row=1,column=0,sticky="ew")
    preview_button=ttk.Button(tools,text="Compare / preview")
    preview_button.pack(side="left")
    apply_button=ttk.Button(tools,text="Capture / import revision",style="Accent.TButton")
    apply_button.pack(side="left",padx=5)
    refresh_button=ttk.Button(tools,text="Refresh pending work")
    refresh_button.pack(side="left",padx=5)
    ttk.Combobox(tools,textvariable=filter_value,values=("Pending work","Preview changes","Last imported changes"),
                 state="readonly",width=22).pack(side="right")
    ttk.Label(window,textvariable=status,wraplength=1080,padding=10).grid(row=2,column=0,sticky="ew")
    frame=ttk.Frame(window,padding=(10,0))
    frame.grid(row=3,column=0,sticky="nsew")
    frame.columnconfigure(0,weight=1)
    frame.rowconfigure(0,weight=1)
    table=ttk.Treeview(frame,columns=("id","actor","filename","reason","file","action"),show="headings",selectmode="extended")
    for key,label,width in (("id","ID",65),("actor","Character",100),("filename","Filename",135),
                            ("reason","Changes / reasons",285),("file","File",90),("action","Next step",170)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key in ("reason","action"))
    table.grid(row=0,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(frame,orient="vertical",command=table.yview)
    scroll.grid(row=0,column=1,sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    configure_tags(table)
    ttk.Label(window,textvariable=details,wraplength=1080,padding=10).grid(row=4,column=0,sticky="ew")
    bottom=ttk.Frame(window,padding=10)
    bottom.grid(row=5,column=0,sticky="ew")
    acknowledge_button=ttk.Button(bottom,text="Resolve selected changes…")
    acknowledge_button.pack(side="left")
    ttk.Checkbutton(bottom,text="Include asset checks",variable=include_assets).pack(side="left",padx=6)
    ttk.Checkbutton(bottom,text="By character",variable=by_actor).pack(side="left",padx=4)
    ttk.Label(bottom,text="Lines / sheet").pack(side="left",padx=4)
    ttk.Entry(bottom,textvariable=size,width=5).pack(side="left")
    batch_button=ttk.Button(bottom,text="Generate recording sheets…",style="Accent.TButton")
    batch_button.pack(side="right")
    visible={}
    def current_revision():return saved_revision(state["doc"],language)
    def buttons():
        busy=state["busy"]
        preview_button.configure(state="disabled" if busy else "normal")
        apply_button.configure(state="normal" if not busy and state["candidate"] else "disabled")
        refresh_button.configure(state="normal" if not busy and current_revision() else "disabled")
        acknowledge_button.configure(state="normal" if not busy and current_revision() and filter_value.get()=="Pending work" and table.selection() else "disabled")
        batch_button.configure(state="normal" if not busy and state["items"] else "disabled")
    def fill(*_):
        table.delete(*table.get_children())
        visible.clear()
        mode=filter_value.get()
        if mode=="Pending work":
            for i,item in enumerate(state["items"]):
                line=item.line
                iid=str(i)
                visible[iid]=item
                table.insert("","end",iid=iid,values=(line.id,line.character,line.name,"; ".join(item.reasons),item.file_status,item.action),
                             tags=("warn",))
        else:
            changes=state["changes"] if mode=="Preview changes" else (current_revision() or {}).get("last_changes",[])
            for i,c in enumerate(changes):
                # Serialized revision changes and live dataclass preview share the same fields.
                if not isinstance(c,dict):
                    from dataclasses import asdict
                    c=asdict(c)
                line=c["after"] or c["before"]
                iid=str(i)
                visible[iid]=c
                table.insert("","end",iid=iid,values=(c["id"],line["character"],line["name"],"; ".join(c["reasons"]),"—",
                             "Removed — keep existing assets" if c["after"] is None else "Review"),tags=("warn",))
        details.set("Select a row to inspect dialogue and resource paths.")
        buttons()
    def selection(_=None):
        chosen=table.selection()
        if chosen:
            item=visible.get(chosen[0])
            if isinstance(item,dict):
                a,b=item["before"],item["after"]
                def describe(v):
                    return f'{v["character"]}: {v["text"]}\n{v.get("resource_path") or v["name"]}' if v else "(not present)"
                details.set("Previous: "+describe(a)+"\nCurrent: "+describe(b))
            elif item:
                details.set(f"{item.line.character}: {item.line.text}\n{item.line.resource_path or item.line.name} · {item.approved} current saved approvals")
        buttons()
    def preview():
        try:
            p=Path(selected_path.get()).resolve()
            lines=tuple(read_script(p))
            prior=current_revision()
            if prior:
                changes=compare_scripts(baseline_lines(prior),lines)
            else:
                from script_revisions import index_lines
                index_lines(lines)
                changes=()
            state.update(candidate=(p,lines),changes=changes,items=())
            filter_value.set("Preview changes")
            if prior:
                added=sum("Added" in c.reasons for c in changes)
                removed=sum("Removed" in c.reasons for c in changes)
                status.set(f"Preview: {len(lines):,} lines · {added:,} added · {removed:,} removed · {len(changes)-added-removed:,} modified. Nothing saved yet.")
            else:status.set(f"Initial baseline: {len(lines):,} lines. This does not certify existing audio.")
            fill()
        except (OSError,ValueError) as exc:
            state.update(candidate=None,changes=())
            buttons()
            messagebox.showerror("Cannot compare script",str(exc),parent=window)
    def apply():
        if not state["candidate"]:return
        p,lines=state["candidate"]
        try:
            if Path(selected_path.get()).resolve()!=p or tuple(read_script(p))!=lines:
                raise ValueError("Sheet changed since preview. Compare again.")
            removed=sum("Removed" in c.reasons for c in state["changes"])
            warning=f"\n{removed:,} lines disappear from the new sheet. Verify that this is a complete export, not a filtered recording batch." if removed else ""
            if not messagebox.askyesno("Import master revision",
                "Use this complete master sheet as the new reference? Existing recordings and prior unresolved changes are retained."+warning,parent=window):return
            updated=import_revision(state["doc"],lines,language) if current_revision() else capture_revision(state["doc"],lines,language)
            if language=="Original":
                settings=settings_values(updated,path)
                settings["master"]=str(p)
                updated=configure_game(updated,path,updated["name"],settings)
            else:
                updated=set_language_target(updated,path,language,str(p),target()[1])
            on_save(updated)
            state.update(doc=updated,candidate=None,changes=(),items=())
            filter_value.set("Last imported changes")
            status.set(f"Saved revision {current_revision()['number']}. Refresh pending work to scan current files.")
            fill()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot import",str(exc),parent=window)
    def refresh():
        if state["busy"]:return
        state.update(busy=True,items=(),candidate=None)
        status.set("Reading current master sheet and checking saved takes / Unity files…")
        buttons()
        document=state["doc"]
        _,folder=target()
        def work():
            try:
                report=overview(document,path,bool(folder),language)
                items=worklist(document,report,language)
                results.put((items,None))
            except Exception as exc:results.put((None,str(exc)))
        threading.Thread(target=work,daemon=True).start()
    def poll():
        if state["closed"]:return
        try:
            while True:
                items,error=results.get_nowait()
                state["busy"]=False
                if error:
                    state["items"]=()
                    status.set("Refresh failed: "+error)
                else:
                    state["items"]=items
                    filter_value.set("Pending work")
                    count=len(recording_entries(items))
                    status.set(f"Revision {current_revision()['number']} · {len(items):,} open work items · {count:,} recording candidates. File presence alone never resolves a changed line.")
                fill()
        except queue.Empty:pass
        window.after(100,poll)
    def resolve():
        if state["busy"] or filter_value.get()!="Pending work":return
        ids=[visible[i].line.id for i in table.selection() if i in visible and visible[i].line.id in current_revision()["pending"]]
        if not ids:return
        if not messagebox.askyesno("Resolve script changes",
            f"Mark {len(ids)} script change(s) resolved? Confirm the current dialogue/audio is correct yourself. Missing file checks will still be reported.",parent=window):return
        try:
            updated=acknowledge(state["doc"],ids,language)
            on_save(updated)
            state["doc"]=updated
            refresh()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot resolve",str(exc),parent=window)
    def batches():
        if state["busy"] or not state["items"]:return
        try:
            # Re-read master before generating; no stale sheet can silently create work.
            master,folder=target()
            report=overview(state["doc"],path,bool(folder),language)
            items=worklist(state["doc"],report,language)
            entries=recording_entries(items,include_assets.get())
            if not entries:
                messagebox.showinfo("No recording candidates","No matching work needs a recording sheet.",parent=window);return
            max_lines=int(size.get())
            settings=settings_values(state["doc"],path)
            dest=filedialog.askdirectory(parent=window,initialdir=settings["batches"] or None,title="Choose an empty or new recording-batch folder")
            if not dest:return
            if not messagebox.askyesno("Generate recording sheets",f"Create sheets for {len(entries)} current lines? No audio will be modified.",parent=window):return
            paths=create_batches(dest,entries,max_lines,by_actor.get())
            messagebox.showinfo("Sheets created",f"{len(paths)} sheets · {len(entries)} lines.",parent=window)
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot generate sheets",str(exc),parent=window)
    def close():
        if state["busy"]:return
        state["closed"]=True
        window.destroy()
        parent.grab_set()
    preview_button.configure(command=preview)
    apply_button.configure(command=apply)
    refresh_button.configure(command=refresh)
    acknowledge_button.configure(command=resolve)
    batch_button.configure(command=batches)
    ttk.Button(window,text="Close",command=close).grid(row=6,column=0,sticky="e",padx=10,pady=5)
    filter_value.trace_add("write",fill)
    table.bind("<<TreeviewSelect>>",selection)
    window.protocol("WM_DELETE_WINDOW",close)
    buttons()
    window.after(100,poll)
    if current_revision():window.after(50,refresh)
    return window
