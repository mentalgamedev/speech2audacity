"""Persistent game project hub. All UI actions run on the Tk thread."""
from __future__ import annotations

from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog

from game_project import (FIELDS,new_game,configure_game,settings_values,overview,
                          rename_session,remove_session,language_targets,set_language_target,remove_language_target)
from production import write_report
from ui_theme import configure_tags,active_palette


def show_game_manager(parent,path,doc,actions,active_id=None):
    window=tk.Toplevel(parent)
    window.configure(background=active_palette(parent).background)
    window.title("Speech4Games — Game project")
    window.geometry("1180x760")
    window.minsize(890,600)
    window.transient(parent)
    window.grab_set()
    window.columnconfigure(0,weight=1)
    window.rowconfigure(4,weight=1)
    local={"doc":doc,"busy":False,"closed":False,"overview":None,"generation":0}
    results=queue.Queue()
    name=tk.StringVar(value=doc["name"] if doc else "New game project")
    initial=settings_values(doc,path) if doc else {}
    values={k:tk.StringVar(value=initial.get(k,"")) for k in FIELDS}
    status=tk.StringVar(value="Create or open a game project." if not doc else "Save sessions in this game project; scan the optional Unity speech directory.")
    query=tk.StringVar()
    missing_only=tk.BooleanVar(value=False)
    target=tk.StringVar(value="Original")

    header=ttk.Frame(window,padding=10)
    header.grid(row=0,column=0,sticky="ew")
    ttk.Label(header,text="Game project",style="Title.TLabel").pack(side="left")
    ttk.Button(header,text="New…",command=lambda:transition("new")).pack(side="right")
    ttk.Button(header,text="Open .s4g…",command=lambda:transition("open")).pack(side="right",padx=5)

    form=ttk.LabelFrame(window,text="Game settings",padding=8)
    form.grid(row=1,column=0,sticky="ew",padx=10)
    form.columnconfigure(1,weight=1)
    ttk.Label(form,text="Game name").grid(row=0,column=0,sticky="w")
    ttk.Entry(form,textvariable=name).grid(row=0,column=1,sticky="ew",padx=6,pady=2)
    labels={"master":"Master AC script (optional)","unity":"Unity project directory (optional)",
            "speech":"Unity speech folder (optional)","recordings":"Raw recordings folder",
            "output":"Default WAV output folder","batches":"Recording sheets folder"}
    for i,k in enumerate(FIELDS,1):
        ttk.Label(form,text=labels[k]).grid(row=i,column=0,sticky="w")
        ttk.Entry(form,textvariable=values[k]).grid(row=i,column=1,sticky="ew",padx=6,pady=2)
        def browse(key=k):
            start=values[key].get()
            if key=="master":
                p=filedialog.askopenfilename(parent=window,filetypes=[("AC HTML","*.html *.htm")],
                                              initialdir=str(Path(start).parent) if start else None)
            else:
                p=filedialog.askdirectory(parent=window,initialdir=start or values["unity"].get() or None)
            if p:values[key].set(p)
        ttk.Button(form,text="Browse…",command=browse).grid(row=i,column=2,pady=1)

    controls=ttk.Frame(window,padding=10)
    controls.grid(row=2,column=0,sticky="ew")
    settings_button=ttk.Button(controls,text="Save project settings" if doc else "Create game project…",style="Accent.TButton")
    settings_button.pack(side="left")
    overview_button=ttk.Button(controls,text="Refresh coverage")
    overview_button.pack(side="left",padx=5)
    verify_button=ttk.Button(controls,text="Verify entire Unity project",style="Accent.TButton")
    verify_button.pack(side="left",padx=5)
    language_button=ttk.Button(controls,text="Languages…",command=lambda:edit_languages())
    language_button.pack(side="left",padx=4)
    target_picker=ttk.Combobox(controls,textvariable=target,values=("Original",*language_targets(doc,path)) if doc else ("Original",),state="readonly",width=14)
    target_picker.pack(side="left",padx=4)
    revision_button=ttk.Button(header,text="Script revisions…",command=lambda:revisions())
    revision_button.pack(side="right",padx=5)
    preferred_button=ttk.Button(header,text="Resolve takes…",command=lambda:choose_preferred())
    preferred_button.pack(side="right",padx=5)
    report_button=ttk.Button(controls,text="Export inventory CSV…")
    report_button.pack(side="right")
    ttk.Label(window,textvariable=status,wraplength=1080,padding=(10,5)).grid(row=3,column=0,sticky="ew")

    pane=ttk.Panedwindow(window,orient="horizontal")
    pane.grid(row=4,column=0,sticky="nsew",padx=10,pady=5)
    left=ttk.Frame(pane)
    right=ttk.Frame(pane)
    pane.add(left,weight=1)
    pane.add(right,weight=3)
    ttk.Label(left,text="Recording sessions",style="Section.TLabel").pack(anchor="w",pady=4)
    sessions=ttk.Treeview(left,columns=("name","regions","approved"),show="headings",selectmode="browse",height=9)
    for k,label,w in (("name","Session",185),("regions","Regions",65),("approved","Approved",75)):
        sessions.heading(k,text=label)
        sessions.column(k,width=w)
    sessions.pack(fill="both",expand=True)
    configure_tags(sessions)
    session_buttons=ttk.Frame(left,padding=(0,5))
    session_buttons.pack(fill="x")
    new_button=ttk.Button(session_buttons,text="New session…",command=lambda:transition("new_session"))
    new_button.pack(side="left")
    open_button=ttk.Button(session_buttons,text="Open selected",command=lambda:transition("session",selected()))
    open_button.pack(side="left",padx=4)
    rename_button=ttk.Button(left,text="Rename selected…")
    rename_button.pack(fill="x",pady=2)
    relink_button=ttk.Button(left,text="Relink selected sources…",command=lambda:transition("relink",selected()))
    relink_button.pack(fill="x",pady=2)
    remove_button=ttk.Button(left,text="Remove selected…")
    remove_button.pack(fill="x",pady=2)

    searchbar=ttk.Frame(right)
    searchbar.pack(fill="x",pady=4)
    ttk.Label(searchbar,text="Game dialogue coverage",style="Section.TLabel").pack(side="left")
    ttk.Entry(searchbar,textvariable=query,width=19).pack(side="right")
    ttk.Checkbutton(searchbar,text="Missing files only",variable=missing_only,command=lambda:fill_coverage()).pack(side="right",padx=4)
    table=ttk.Treeview(right,columns=("name","character","recorded","approved","file","detail"),show="headings")
    for k,label,w in (("name","Filename",135),("character","Character",90),("recorded","Takes",55),
                      ("approved","Approved",65),("file","Unity files",90),("detail","Details",230)):
        table.heading(k,text=label)
        table.column(k,width=w,stretch=k in ("name","detail"))
    table.pack(fill="both",expand=True)
    configure_tags(table)
    ttk.Button(window,text="Close",command=lambda:close()).grid(row=5,column=0,sticky="e",padx=10,pady=8)

    def selected():
        chosen=sessions.selection()
        return chosen[0] if chosen else None

    def fill_sessions():
        keep=selected()
        sessions.delete(*sessions.get_children())
        if local["doc"]:
            for entry in local["doc"]["sessions"]:
                s=entry["session"]["current"]
                label=entry["name"]+(" (active)" if entry["id"]==active_id else "")
                sessions.insert("","end",iid=entry["id"],values=(label,len(s["slots"]),s["states"].count("Approved")))
            if keep and sessions.exists(keep):sessions.selection_set(keep)

    def fill_coverage(*_):
        table.delete(*table.get_children())
        report=local["overview"]
        if report is None:return
        translated=target.get()!="Original"
        entries={e.line.name.casefold():e for e in report.inventory.entries} if report.inventory else {}
        for i,row in enumerate(report.rows):
            line=row.line
            if query.get().strip().casefold() not in " ".join((line.name,line.character,line.text)).casefold():continue
            file=entries.get(line.name.casefold())
            status_text=file.status if file else "Not scanned"
            if missing_only.get() and status_text!="Missing":continue
            details=[]
            if report.pending and line.id in report.pending:details.append("Pending script changes: "+", ".join(report.pending[line.id]))
            if row.outdated:details.append(f"{row.outdated} mismatched saved take(s)")
            if row.approved>1:details.append("Multiple session approvals; choose preferred session manually")
            if file:
                details.append(file.detail)
                if file.verification:details.append(file.verification)
                if file.expected:details.append("Expected: "+file.expected)
                if file.files:details.append("Found: "+"; ".join(str(p.relative_to(report.inventory.root)) for p in file.files))
            table.insert("","end",iid=str(i),values=(line.name,line.character,"—" if translated else row.recorded,"—" if translated else row.approved,status_text,"; ".join(details)),
                         tags=(status_text,) if file else ())

    def buttons(*_):
        busy=local["busy"]
        has=local["doc"] is not None
        chosen=bool(selected())
        target_picker.configure(state="readonly" if has and not busy else "disabled")
        for widget in (overview_button,verify_button,new_button,language_button,revision_button):
            widget.configure(state="normal" if has and not busy else "disabled")
        preferred_button.configure(state="normal" if has and not busy and target.get()=="Original" and local["overview"] is not None else "disabled")
        for widget in (open_button,rename_button,remove_button,relink_button):
            widget.configure(state="normal" if has and chosen and not busy else "disabled")
        report_button.configure(state="normal" if not busy and local["overview"] and local["overview"].inventory else "disabled")
        settings_button.configure(state="disabled" if busy else "normal")

    def changed():
        local["generation"]+=1
        local["overview"]=None
        fill_coverage()
        buttons()

    def save_settings_action():
        if local["busy"]:return
        settings={k:v.get().strip() for k,v in values.items()}
        if not local["doc"]:
            p=filedialog.asksaveasfilename(parent=window,defaultextension=".s4g",initialfile=name.get()+".s4g",filetypes=[("Game project","*.s4g")])
            if not p:return
            try:new=new_game(name.get(),Path(p),settings)
            except ValueError as exc:
                messagebox.showerror("Invalid project",str(exc),parent=window);return
            close()
            actions["create"](Path(p),new)
            return
        try:
            new=configure_game(local["doc"],path,name.get(),settings)
            actions["update"](new)
            local["doc"]=new
            changed()
            status.set("Game settings saved. Refresh coverage to inspect the new references.")
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot save",str(exc),parent=window)

    def choose_preferred():
        if local["busy"] or target.get()!="Original" or not local["overview"]:return
        selected_rows=table.selection()
        if len(selected_rows)!=1:
            messagebox.showinfo("Select dialogue","Select a single coverage row with competing approvals.",parent=window)
            return
        from delivery import approved_candidates,select_preferred
        line=local["overview"].rows[int(selected_rows[0])].line
        candidates=approved_candidates(local["doc"],line)
        if len(candidates)<2:
            messagebox.showinfo("No competing approvals","This line has fewer than two current approved takes.",parent=window)
            return
        if any(k==active_id for k,_,_,_ in candidates):
            messagebox.showinfo("Active session","Save and close the active session before changing its stored approval. Use File > Close active session.",parent=window)
            return
        dialog=tk.Toplevel(window)
        dialog.title("Choose preferred approved take")
        dialog.transient(window)
        dialog.grab_set()
        ttk.Label(dialog,text=line.text,wraplength=620,padding=10).pack(fill="x")
        listing=tk.Listbox(dialog,width=90,height=8,exportselection=False)
        listing.pack(padx=10,pady=5,fill="both",expand=True)
        for k,i,r,h in candidates:
            entry=next(e for e in local["doc"]["sessions"] if e["id"]==k)
            listing.insert("end",f"{entry['name']} · region {i+1} · {r.start:.3f}–{r.end:.3f}s")
        def done():
            dialog.destroy()
            window.grab_set()
        def apply():
            choice=listing.curselection()
            if not choice:return
            k,i,_,_=candidates[choice[0]]
            if not messagebox.askyesno("Keep approval","Keep this existing approved take and mark the other approved takes Needs review? No audio will change.",parent=dialog):return
            try:
                updated=select_preferred(local["doc"],line,k,i)
                actions["update"](updated)
                local["doc"]=updated
                changed()
                fill_sessions()
                done()
                status.set("Preferred take saved. Refresh coverage.")
            except (OSError,ValueError) as exc:messagebox.showerror("Cannot resolve takes",str(exc),parent=dialog)
        ttk.Button(dialog,text="Keep selected approval",command=apply,style="Accent.TButton").pack(pady=5)
        ttk.Button(dialog,text="Cancel",command=done).pack(pady=5)
        dialog.protocol("WM_DELETE_WINDOW",done)

    def revisions():
        if local["busy"] or not local["doc"]:return
        from revision_gui import show_revisions
        def save_updated(updated):
            actions["update"](updated)
            local["doc"]=updated
            if target.get()=="Original":
                values["master"].set(settings_values(updated,path)["master"])
            changed()
            status.set("Script revision saved. Refresh coverage to view current work.")
        show_revisions(window,path,local["doc"],target.get(),save_updated)

    def edit_languages():
        if local["busy"] or not local["doc"]:return
        dialog=tk.Toplevel(window)
        dialog.configure(background=active_palette(window).background)
        dialog.title("Language verification targets")
        dialog.transient(window)
        dialog.grab_set()
        ttk.Label(dialog,text="Each language needs its own exported AC master sheet and actual speech folder. No original-language fallback is assumed.",wraplength=620,padding=10).pack(fill="x")
        listing=ttk.Treeview(dialog,columns=("language","sheet","folder"),show="headings",height=6)
        for key,label,width in (("language","Language",100),("sheet","Master sheet",240),("folder","Speech folder",240)):
            listing.heading(key,text=label)
            listing.column(key,width=width)
        listing.pack(fill="both",expand=True,padx=10)
        form=ttk.Frame(dialog,padding=10)
        form.pack(fill="x")
        form.columnconfigure(1,weight=1)
        fields={k:tk.StringVar() for k in ("name","master","speech")}
        for i,(k,label) in enumerate((("name","Language"),("master","Master HTML"),("speech","Speech folder"))):
            ttk.Label(form,text=label).grid(row=i,column=0,sticky="w")
            ttk.Entry(form,textvariable=fields[k],width=60).grid(row=i,column=1,sticky="ew",pady=3)
            if k!="name":
                def browse(key=k):
                    p=filedialog.askopenfilename(parent=dialog,filetypes=[("AC HTML","*.html *.htm")]) if key=="master" else filedialog.askdirectory(parent=dialog)
                    if p:fields[key].set(p)
                ttk.Button(form,text="Browse…",command=browse).grid(row=i,column=2)
        def fill():
            listing.delete(*listing.get_children())
            for label,t in language_targets(local["doc"],path).items():
                listing.insert("","end",iid=label,values=(label,t["master"],t["speech"]))
        def select(_=None):
            chosen=listing.selection()
            if chosen:
                label=chosen[0]
                t=language_targets(local["doc"],path)[label]
                fields["name"].set(label)
                for k,v in t.items():fields[k].set(v)
        def apply(remove=False):
            try:
                if remove:
                    chosen=listing.selection()
                    if not chosen:return
                    if not messagebox.askyesno("Remove language target","Remove this reference? No files will be deleted.",parent=dialog):return
                    updated=remove_language_target(local["doc"],chosen[0])
                else:
                    updated=set_language_target(local["doc"],path,*(fields[k].get() for k in ("name","master","speech")))
                actions["update"](updated)
                local["doc"]=updated
                target_picker.configure(values=("Original",*language_targets(updated,path)))
                if target.get()!="Original" and target.get() not in language_targets(updated,path):target.set("Original")
                changed()
                fill()
                status.set("Language targets saved. Select one to verify its entire sheet.")
            except (OSError,ValueError) as exc:messagebox.showerror("Language target",str(exc),parent=dialog)
        buttons_row=ttk.Frame(dialog,padding=10)
        buttons_row.pack(fill="x")
        ttk.Button(buttons_row,text="Add / update",command=apply,style="Accent.TButton").pack(side="left")
        ttk.Button(buttons_row,text="Remove selected",command=lambda:apply(True)).pack(side="left",padx=5)
        def done():
            dialog.destroy()
            window.grab_set()
        ttk.Button(buttons_row,text="Done",command=done).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW",done)
        listing.bind("<<TreeviewSelect>>",select)
        fill()

    def scan_action(verify):
        if local["busy"] or not local["doc"]:return
        # Always scan the persisted settings, not unsaved entry fields.
        if name.get().strip()!=local["doc"]["name"] or any(values[k].get().strip()!=settings_values(local["doc"],path)[k] for k in FIELDS):
            messagebox.showinfo("Save settings","Save the changed game settings before scanning.",parent=window)
            return
        generation=local["generation"]
        document=local["doc"]
        selected_language=target.get()
        local["busy"]=True
        status.set("Scanning master dialogue and Unity speech files…" if verify else "Reading saved session coverage…")
        buttons()
        def work():
            try:results.put((generation,overview(document,path,verify,selected_language),None))
            except Exception as exc:results.put((generation,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll():
        if local["closed"]:return
        try:
            while True:
                generation,report,error=results.get_nowait()
                local["busy"]=False
                if generation!=local["generation"]:continue
                if error:
                    local["overview"]=None
                    status.set("Scan failed: "+error)
                    messagebox.showerror("Scan failed",error,parent=window)
                else:
                    local["overview"]=report
                    n=len(report.rows)
                    recorded=sum(bool(r.recorded) for r in report.rows)
                    approved=sum(r.approved==1 for r in report.rows)
                    summary=f"{report.basis} · {n:,} lines"
                    if target.get()=="Original":summary+=f" · {recorded:,} with saved takes · {approved:,} with one saved approval"
                    if report.inventory:
                        counts=report.inventory.summary()
                        found=n-counts["Missing"]
                        summary+=f"\nUnity: {found:,} filename matches · {counts['Present']:,} accepted path/filename matches · {counts['Missing']:,} missing · {counts['Check']+counts['Duplicate']:,} need attention · {len(report.inventory.orphans):,} unmatched files"
                        verified=sum(e.verification=="Verified export" for e in report.inventory.entries)
                        if target.get()=="Original":summary+=f" · {verified:,} checksum-verified current exports"
                    if report.revision_message:summary+="\n"+report.revision_message
                    if report.unavailable:summary+=f"\n{len(report.unavailable)} session(s) have no available recording path."
                    if report.conflicts:summary+=f"\n{len(report.conflicts)} conflicting filenames in saved sheets."
                    status.set(summary)
                fill_coverage()
                buttons()
        except queue.Empty:pass
        window.after(100,poll)

    def export():
        report=local["overview"]
        if not report or not report.inventory:return
        p=filedialog.asksaveasfilename(parent=window,defaultextension=".csv",initialfile="voiceover_inventory.csv",filetypes=[("CSV","*.csv")])
        if p:
            try:write_report(p,report.inventory)
            except OSError as exc:messagebox.showerror("Export failed",str(exc),parent=window)

    def rename():
        key=selected()
        if not key:return
        old=next(e["name"] for e in local["doc"]["sessions"] if e["id"]==key)
        label=simpledialog.askstring("Rename session","Session name:",initialvalue=old,parent=window)
        if not label:return
        try:
            new=rename_session(local["doc"],key,label)
            actions["update"](new)
            local["doc"]=new
            fill_sessions()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot rename",str(exc),parent=window)

    def remove():
        key=selected()
        if not key:return
        if key==active_id:
            messagebox.showinfo("Active session","Switch to another session or create a new one before removing this session.",parent=window);return
        if not messagebox.askyesno("Remove session","Remove its metadata from this game project? Original HTML and WAV files will remain untouched.",parent=window):return
        try:
            new=remove_session(local["doc"],key)
            actions["update"](new)
            local["doc"]=new
            changed()
            fill_sessions()
        except (OSError,ValueError) as exc:messagebox.showerror("Cannot remove",str(exc),parent=window)

    def close():
        if local["busy"]:
            messagebox.showinfo("Scan in progress","The current read-only scan must finish before closing.",parent=window)
            return False
        local["closed"]=True
        window.destroy()
        return True

    def transition(action,*args):
        if action in ("session","relink") and not args[0]:return
        if close():actions[action](*args)

    settings_button.configure(command=save_settings_action)
    overview_button.configure(command=lambda:scan_action(False))
    verify_button.configure(command=lambda:scan_action(True))
    report_button.configure(command=export)
    rename_button.configure(command=rename)
    remove_button.configure(command=remove)
    sessions.bind("<<TreeviewSelect>>",buttons)
    sessions.bind("<Double-1>",lambda e:transition("session",selected()))
    query.trace_add("write",fill_coverage)
    target_picker.bind("<<ComboboxSelected>>",lambda e:(changed(),status.set("Target selected. Verify to scan its own speech folder.")))
    window.protocol("WM_DELETE_WINDOW",close)
    fill_sessions()
    buttons()
    window.after(100,poll)
    return window
