"""Production inventory window, separate from the active alignment session."""
from __future__ import annotations

from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from speech2audacity import read_script
from production import scan, write_report, create_batches, STATUSES
from timeline import load_settings, save_settings, settings_path


def show_production(parent,initial_script="",initial_directory=""):
    window=tk.Toplevel(parent)
    window.title("speech2audacity — Production manager")
    window.geometry("1150x740")
    window.minsize(850,550)
    window.columnconfigure(0,weight=1)
    window.rowconfigure(4,weight=1)
    prefs_path=settings_path().with_name("production.json")
    saved=load_settings(prefs_path)
    script=tk.StringVar(value=saved.get("master",initial_script))
    folder=tk.StringVar(value=saved.get("speech",initial_directory))
    recursive=tk.BooleanVar(value=saved.get("recursive","0")=="1")
    actor=tk.StringVar(value="All characters")
    state_filter=tk.StringVar(value="All statuses")
    search=tk.StringVar()
    summary=tk.StringVar(value="Select a full script sheet and a speech directory.")
    detail=tk.StringVar(value="File presence is not approval of spoken content.")
    state={"inventory":None,"busy":False,"generation":0,"closed":False}
    results=queue.Queue()

    form=ttk.Frame(window,padding=10)
    form.grid(row=0,column=0,sticky="ew")
    form.columnconfigure(1,weight=1)
    for i,(label,var) in enumerate((("Master AC script (HTML)",script),("Unity speech folder",folder))):
        ttk.Label(form,text=label).grid(row=i,column=0,sticky="w",pady=4)
        ttk.Entry(form,textvariable=var).grid(row=i,column=1,sticky="ew",padx=8)
        def browse(v=var,is_script=i==0):
            p=(filedialog.askopenfilename(parent=window,filetypes=[("HTML","*.html *.htm")])
               if is_script else filedialog.askdirectory(parent=window))
            if p: v.set(p)
        ttk.Button(form,text="Browse…",command=browse).grid(row=i,column=2)
    ttk.Checkbutton(form,text="Scan subfolders (nested matches require checking)",variable=recursive).grid(row=2,column=1,sticky="w")
    scan_button=ttk.Button(form,text="Scan / refresh")
    scan_button.grid(row=2,column=2,pady=4)
    ttk.Label(window,textvariable=summary,padding=(10,5),wraplength=1050).grid(row=1,column=0,sticky="ew")
    progress=ttk.Progressbar(window,mode="determinate",maximum=100)
    progress.grid(row=2,column=0,sticky="ew",padx=10,pady=4)
    filters=ttk.Frame(window,padding=10)
    filters.grid(row=3,column=0,sticky="ew")
    ttk.Label(filters,text="Character").pack(side="left")
    actors=ttk.Combobox(filters,textvariable=actor,state="readonly",values=("All characters",),width=24)
    actors.pack(side="left",padx=6)
    ttk.Combobox(filters,textvariable=state_filter,state="readonly",values=("All statuses",*STATUSES,"Orphan"),width=15).pack(side="left",padx=6)
    ttk.Label(filters,text="Search").pack(side="left",padx=(8,2))
    ttk.Entry(filters,textvariable=search,width=28).pack(side="left")
    batch_button=ttk.Button(filters,text="Create recording batches…")
    batch_button.pack(side="right")
    report_button=ttk.Button(filters,text="Export CSV…")
    report_button.pack(side="right",padx=6)
    pane=ttk.Panedwindow(window,orient="horizontal")
    pane.grid(row=4,column=0,sticky="nsew",padx=10)
    left=ttk.Frame(pane)
    right=ttk.Frame(pane)
    pane.add(left,weight=1)
    pane.add(right,weight=4)

    def tree_with_scroll(parent,columns):
        tree=ttk.Treeview(parent,columns=tuple(k for k,_,_ in columns),show="headings",selectmode="browse")
        for key,label,width in columns:
            tree.heading(key,text=label)
            tree.column(key,width=width,minwidth=45,stretch=key in ("actor","text","detail"))
        bar=ttk.Scrollbar(parent,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        return tree
    characters=tree_with_scroll(left,(("actor","Character",125),("done","Present / total",95)))
    table=tree_with_scroll(right,(("actor","Character",110),("name","Expected file",150),("status","Status",75),("text","Dialogue / file",230),("detail","Details",210)))
    for tag,color in (("Present","#176946"),("Missing","#9d3030"),("Check","#a76010"),("Duplicate","#a76010"),("Orphan","#77559a")):
        table.tag_configure(tag,foreground=color)
    ttk.Label(window,textvariable=detail,padding=10,wraplength=1050).grid(row=5,column=0,sticky="ew")

    def buttons():
        scan_button.configure(state="disabled" if state["busy"] else "normal")
        for button in (batch_button,report_button):
            button.configure(state="normal" if state["inventory"] is not None and not state["busy"] else "disabled")

    def invalidate(*_):
        state["generation"]+=1
        state["inventory"]=None
        table.delete(*table.get_children())
        characters.delete(*characters.get_children())
        progress["value"]=0
        summary.set("Inputs changed. Scan to refresh inventory.")
        buttons()

    def filtered():
        inv=state["inventory"]
        if inv is None: return []
        return inv.select(None if actor.get()=="All characters" else actor.get(),
                          None if state_filter.get()=="All statuses" else state_filter.get(),search.get())

    def refresh(*_):
        inv=state["inventory"]
        table.delete(*table.get_children())
        if inv is None:return
        entries=filtered()
        for i,e in enumerate(entries):
            table.insert("","end",iid=f"e{i}",values=(e.line.character,e.line.name,e.status,e.line.text,e.detail),tags=(e.status,))
        orphan_rows=[]
        if state_filter.get() in ("All statuses","Orphan") and actor.get()=="All characters":
            orphan_rows=[p for p in inv.orphans if search.get().strip().casefold() in str(p.relative_to(inv.root)).casefold()]
            for i,p in enumerate(orphan_rows):
                table.insert("","end",iid=f"o{i}",values=("",p.name,"Orphan",str(p.relative_to(inv.root)),"Not in supplied script"),tags=("Orphan",))
        state["visible"]=entries
        state["visible_orphans"]=orphan_rows
        detail.set(f"{len(entries)} dialogue rows and {len(orphan_rows)} orphan files shown. Select a row for details.")

    def show_inventory(inv):
        state["inventory"]=inv
        counts=inv.summary()
        total=len(inv.entries)
        pct=100*counts["Present"]/total
        progress["value"]=pct
        summary.set(f"{counts['Present']:,}/{total:,} matching WAVs present ({pct:.1f}%) · "
                    f"{counts['Missing']:,} missing · {counts['Check']:,} check · {counts['Duplicate']:,} duplicate · "
                    f"{len(inv.orphans):,} orphan files. Presence does not mean approved.")
        actors.configure(values=("All characters",*inv.characters))
        actor.set("All characters")
        state_filter.set("All statuses")
        characters.delete(*characters.get_children())
        characters.insert("","end",iid="all",values=("All characters",f"{counts['Present']}/{total}"))
        for i,name in enumerate(inv.characters):
            c=inv.summary(name)
            characters.insert("","end",iid=f"c{i}",values=(name,f"{c['Present']}/{sum(c.values())}"))
        refresh()
        buttons()

    def start_scan():
        if state["busy"]: return
        invalidate()
        gen=state["generation"]
        master=script.get().strip()
        directory=folder.get().strip()
        recurse=recursive.get()
        if not master or not directory:
            messagebox.showerror("Missing input","Select the master HTML and speech directory.",parent=window)
            return
        state["busy"]=True
        summary.set("Scanning script and audio files…")
        buttons()
        def work():
            try:
                inv=scan(read_script(Path(master)),Path(directory),recurse)
                results.put((gen,inv,None))
            except Exception as exc:
                results.put((gen,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll():
        if state["closed"]:return
        try:
            while True:
                gen,inv,error=results.get_nowait()
                state["busy"]=False
                if gen==state["generation"]:
                    if error: summary.set("Scan failed: "+error)
                    else: show_inventory(inv)
                buttons()
        except queue.Empty:pass
        window.after(100,poll)

    def character_selected(_event):
        selected=characters.selection()
        if selected:
            actor.set(characters.item(selected[0],"values")[0])

    def selected(_event):
        rows=table.selection()
        if not rows:return
        key=rows[0]
        if key.startswith("e"):
            e=state["visible"][int(key[1:])]
            detail.set(f"{e.line.character} — {e.line.text}\n{e.detail}"+
                       ("\n"+"; ".join(str(p) for p in e.files) if e.files else ""))
        else:
            detail.set(str(state["visible_orphans"][int(key[1:])]))

    def export_report():
        inv=state["inventory"]
        if inv is None:return
        p=filedialog.asksaveasfilename(parent=window,defaultextension=".csv",initialfile="voiceover_inventory.csv",filetypes=[("CSV","*.csv")])
        if not p:return
        try:
            write_report(p,inv)
            messagebox.showinfo("Report saved","Full inventory and orphan list exported.",parent=window)
        except (OSError,ValueError) as exc:messagebox.showerror("Export failed",str(exc),parent=window)

    def batches():
        inv=state["inventory"]
        if inv is None:return
        who=None if actor.get()=="All characters" else actor.get()
        entries=inv.select(who,"Missing",search.get())
        if not entries:
            messagebox.showinfo("No missing lines","No missing lines match the selected character and search.",parent=window)
            return
        dialog=tk.Toplevel(window)
        dialog.title("Create missing-dialogue recording batches")
        dialog.transient(window)
        dialog.grab_set()
        size=tk.StringVar(value="100")
        group=tk.BooleanVar(value=True)
        ttk.Label(dialog,text=f"{len(entries)} missing lines match the character and search filters.",padding=10,wraplength=430).pack()
        ttk.Label(dialog,text="Maximum lines per batch (1–400)").pack()
        ttk.Entry(dialog,textvariable=size,width=10).pack(pady=5)
        ttk.Checkbutton(dialog,text="Separate characters into batches",variable=group).pack()
        ttk.Label(dialog,text="Only Missing lines are included. Check and Duplicate lines need manual attention. Existing sheets are never overwritten.",wraplength=410,padding=10).pack()
        def run():
            try:
                max_lines=int(size.get())
                if not 1<=max_lines<=400: raise ValueError("Batch size must be 1–400.")
                out=filedialog.askdirectory(parent=dialog,title="Choose an empty recording-batch folder")
                if not out:return
                files=create_batches(out,entries,max_lines,group.get())
                dialog.destroy()
                messagebox.showinfo("Batches created",f"Created {len(files)} HTML script sheets. Each can be opened in the alignment editor.",parent=window)
            except (OSError,ValueError) as exc:messagebox.showerror("Batch creation failed",str(exc),parent=dialog)
        ttk.Button(dialog,text="Create…",command=run).pack(pady=10)

    scan_button.configure(command=start_scan)
    batch_button.configure(command=batches)
    report_button.configure(command=export_report)
    for var in (script,folder,recursive):var.trace_add("write",invalidate)
    for var in (actor,state_filter,search):var.trace_add("write",refresh)
    characters.bind("<<TreeviewSelect>>",character_selected)
    table.bind("<<TreeviewSelect>>",selected)
    def close():
        state["closed"]=True
        try:save_settings({"master":script.get(),"speech":folder.get(),"recursive":"1" if recursive.get() else "0"},prefs_path)
        except OSError:pass
        window.destroy()
    window.protocol("WM_DELETE_WINDOW",close)
    buttons()
    window.after(100,poll)
    return window
