"""Modal local ASR review. No modifications until a user confirms a finding."""
from __future__ import annotations

from pathlib import Path
import queue
import threading
import tkinter as tk
from ui_theme import configure_tags, active_palette
from tkinter import filedialog,messagebox,ttk

from recognition import LocalWhisper, compare, transcribe_slots, normalize
from speech_assignment import ScriptMatcher, apply_suggestions, projected_coverage
from project import fingerprint, valid_evidence, store_transcripts
from timeline import load_settings,save_settings,settings_path


def show_recognition(parent,data,get_snapshot,apply_swap,mark_review,selected_index=None,on_change=None,apply_assignments=None):
    window=tk.Toplevel(parent)
    window.configure(background=active_palette(parent).background)
    window.title("Speech4Games — Local speech verification & assignment")
    window.geometry("1100x710")
    window.minsize(800,500)
    window.transient(parent)
    window.grab_set()
    window.columnconfigure(0,weight=1)
    window.rowconfigure(3,weight=1)
    prefs_path=settings_path().with_name("recognition.json")
    saved=load_settings(prefs_path)
    model=tk.StringVar(value=saved.get("model",""))
    device=tk.StringVar(value=saved.get("device","cpu"))
    language=tk.StringVar(value=saved.get("language","en"))
    scope=tk.StringVar(value="All unapproved")
    mode=tk.StringVar(value="Find script assignments" if any(a<0 for a in get_snapshot().assignments) else "Verify assigned lines")
    matcher=ScriptMatcher(data["lines"])
    status=tk.StringVar(value="Choose a local model. Recognition is optional and never approves recordings.")
    detail=tk.StringVar(value="Transcripts and scores are review hints, not proof of correct dialogue.")
    state={"busy":False,"closed":False,"snapshot":None,"transcripts":{},"findings":{},
           "cancel":None,"source_verified":False,"assignments":{}}
    results=queue.Queue()

    form=ttk.Frame(window,padding=10)
    form.grid(row=0,column=0,sticky="ew")
    form.columnconfigure(1,weight=1)
    ttk.Label(form,text="Local Whisper model folder").grid(row=0,column=0,sticky="w")
    ttk.Entry(form,textvariable=model).grid(row=0,column=1,sticky="ew",padx=6)
    def browse():
        p=filedialog.askdirectory(parent=window)
        if p:model.set(p)
    ttk.Button(form,text="Browse…",command=browse).grid(row=0,column=2)
    settings=ttk.Frame(form)
    settings.grid(row=1,column=0,columnspan=3,sticky="ew",pady=8)
    ttk.Label(settings,text="Device").pack(side="left")
    ttk.Combobox(settings,textvariable=device,values=("cpu","cuda"),state="readonly",width=8).pack(side="left",padx=6)
    ttk.Label(settings,text="Language code (blank = detect)").pack(side="left")
    ttk.Entry(settings,textvariable=language,width=8).pack(side="left",padx=6)
    ttk.Label(settings,text="Scope").pack(side="left")
    ttk.Combobox(settings,textvariable=scope,values=("All unapproved","All non-missing","Selected + neighbors"),state="readonly",width=24).pack(side="left",padx=6)
    ttk.Label(settings,text="Mode").pack(side="left",padx=(8,0))
    mode_picker=ttk.Combobox(settings,textvariable=mode,values=("Verify assigned lines","Find script assignments"),state="readonly",width=23)
    mode_picker.pack(side="left",padx=5)
    ttk.Label(window,textvariable=status,padding=(10,5),wraplength=1050).grid(row=1,column=0,sticky="ew")
    progress=ttk.Progressbar(window,mode="determinate")
    progress.grid(row=2,column=0,sticky="ew",padx=10)
    frame=ttk.Frame(window,padding=10)
    frame.grid(row=3,column=0,sticky="nsew")
    frame.rowconfigure(0,weight=1)
    frame.columnconfigure(0,weight=1)
    table=ttk.Treeview(frame,columns=("name","expected","heard","score","finding"),show="headings",selectmode="browse")
    for key,label,width in (("name","Expected filename",145),("expected","Script dialogue",270),
                             ("heard","Recognized speech",270),("score","Similarity",80),("finding","Finding",140)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key in ("expected","heard"))
    table.grid(row=0,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(frame,orient="vertical",command=table.yview)
    scroll.grid(row=0,column=1,sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    configure_tags(table)
    ttk.Label(window,textvariable=detail,padding=10,wraplength=1050).grid(row=4,column=0,sticky="ew")
    controls=ttk.Frame(window,padding=10)
    controls.grid(row=5,column=0,sticky="ew")

    def selection():
        chosen=table.selection()
        return state["findings"].get(int(chosen[0])) if chosen else None

    def buttons():
        f=selection()
        enabled=not state["busy"] and state["source_verified"] and f is not None
        start_button.configure(state="disabled" if state["busy"] else "normal")
        reuse_button.configure(state="normal" if not state["busy"] and valid_evidence(data.get("recognition",{}),get_snapshot()) else "disabled")
        mode_picker.configure(state="disabled" if state["busy"] else "readonly")
        finding=state["assignments"].get(f.index) if f is not None else None
        assignment_mode=mode.get()=="Find script assignments"
        assign_button.configure(state="normal" if assignment_mode and enabled and finding and finding.proposed is not None and apply_assignments else "disabled")
        batch_button.configure(state="normal" if assignment_mode and not state["busy"] and state["source_verified"] and apply_assignments and any(x.proposed is not None for x in state["assignments"].values()) else "disabled")
        cancel_button.configure(state="normal" if state["busy"] else "disabled")
        swap_button.configure(state="normal" if enabled and not assignment_mode and f.partner is not None else "disabled")
        review_button.configure(state="normal" if enabled and get_snapshot().states[f.index] not in ("Approved","Missing") else "disabled")

    def refresh(keep=None):
        snap=get_snapshot()
        findings=compare(snap,data["lines"],state["transcripts"])
        assignment_mode=mode.get()=="Find script assignments"
        matches=matcher.findings(snap,state["transcripts"]) if assignment_mode and state["source_verified"] else ()
        state["assignments"]={m.index:m for m in matches}
        state["findings"]={f.index:f for f in findings}
        table.delete(*table.get_children())
        for f in findings:
            line=snap.line(data["lines"],f.index)
            match=state["assignments"].get(f.index)
            if match:
                best=match.candidates[0] if match.candidates else None
                score=f"{100*best.score:.0f}%" if best else "—"
                label=match.status
                if match.proposed is not None:label+=" → "+data["lines"][match.proposed].name
                table.insert("","end",iid=str(f.index),values=(line.name,f.expected,f.transcript or "(none)",score,label),tags=("warn",) if match.status!="Current assignment matches" else ())
            else:
                table.insert("","end",iid=str(f.index),values=(line.name,f.expected,f.transcript or "(none)",
                             f"{100*f.score:.0f}%",f.status),tags=("warn",) if f.status!="Text matches" else ())
        if keep is not None and table.exists(str(keep)):
            table.selection_set(str(keep))
            table.see(str(keep))
        status.set(f"{len(findings)} regions checked · {sum(f.status!='Text matches' for f in findings)} need attention · "
                   f"{sum(f.partner is not None for f in findings)//2} reciprocal swap suggestions. Manual approval is still required.")
        if assignment_mode and state["source_verified"]:
            missing,alternatives=projected_coverage(snap,data["lines"],matches)
            status.set(f"{sum(m.proposed is not None for m in matches)} clear assignment suggestions · {sum(m.status=='Ambiguous' for m in matches)} ambiguous · after accepting all: {len(missing)} lines without active takes, {len(alternatives)} with alternatives. No automatic approvals.")
        show_detail()

    def show_detail(_event=None):
        f=selection()
        if f is None:detail.set("Select a result to inspect it.")
        else:
            text=f"Expected: {f.expected}\nRecognized: {f.transcript or '(none)'}"
            match=state["assignments"].get(f.index)
            if match:
                for candidate in match.candidates:
                    line=data["lines"][candidate.index]
                    text+=f"\n{candidate.score:.0%} text match: {line.name} — {line.character}: {line.text}"
                text+="\nSimilarity is not recognition confidence; listen before approving."
            elif f.partner is not None:
                other=state["findings"][f.partner]
                text+=f"\nPossible swap with {get_snapshot().line(data['lines'],f.partner).name}: expected {other.expected}; heard {other.transcript}"
            detail.set(text)
        buttons()

    def start(reuse=False):
        if state["busy"]:return
        if not reuse and not model.get().strip():
            messagebox.showerror("Model required","Install faster-whisper and download a local model first. See README.",parent=window)
            return
        snap=get_snapshot()
        mode=scope.get()
        indices=[i for i,s in enumerate(snap.states) if s!="Missing" and (mode!="All unapproved" or s!="Approved")]
        if mode=="Selected + neighbors":
            if selected_index is None:
                messagebox.showerror("Select a region","Select a region in the alignment editor before opening this scope.",parent=window)
                return
            indices=[i for i in indices if abs(i-selected_index)<=8]
        evidence=valid_evidence(data.get("recognition",{}),snap) if reuse else {}
        if reuse:indices=[int(k) for k in evidence]
        if not indices:
            messagebox.showinfo("Nothing to check","No eligible recordings or saved transcripts for this scope.",parent=window)
            return
        config=(model.get().strip(),device.get(),language.get().strip())
        saved_transcripts={int(k):v["text"] for k,v in valid_evidence(data.get("recognition",{}),snap).items()}
        state.update(busy=True,snapshot=snap,transcripts={},findings={},assignments={},source_verified=False,cancel=threading.Event())
        table.delete(*table.get_children())
        progress.configure(maximum=len(indices),value=0)
        status.set("Verifying source files and loading local model…")
        buttons()
        def work():
            try:
                if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                    raise ValueError("Source files changed. Reanalyze first.")
                if reuse:
                    transcripts={int(k):v["text"] for k,v in evidence.items()}
                else:
                    backend=LocalWhisper(config[0],config[1])
                    transcripts=transcribe_slots(data["audio"],snap,indices,backend,config[2],state["cancel"],
                                                 lambda i,n:results.put(("progress",n,len(indices))))
                # Precompute matching off the UI thread, including retained evidence.
                for heard in {**saved_transcripts,**transcripts}.values():
                    if state["cancel"].is_set():break
                    matcher.rank(normalize(heard))
                if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                    raise ValueError("Source files changed during recognition.")
                results.put(("done",transcripts,state["cancel"].is_set()))
            except Exception as exc:
                results.put(("error",str(exc),None))
        threading.Thread(target=work,daemon=True).start()

    def cancel():
        if state["busy"]:
            state["cancel"].set()
            status.set("Cancellation requested. The current model load or clip must finish first.")

    def poll():
        if state["closed"]:return
        try:
            while True:
                kind,a,b=results.get_nowait()
                if kind=="progress":
                    progress["value"]=a
                    if not state["cancel"].is_set():status.set(f"Recognized {a}/{b} regions locally…")
                else:
                    state["busy"]=False
                    if kind=="error":
                        status.set("Recognition failed: "+a)
                        messagebox.showerror("Recognition failed",a,parent=window)
                    else:
                        state["transcripts"]=a
                        state["source_verified"]=get_snapshot()==state["snapshot"]
                        if not state["source_verified"]:
                            status.set("Review changed; run verification again.")
                        else:
                            data["recognition"]=store_transcripts(data.get("recognition",{}),get_snapshot(),a)
                            state["transcripts"]={int(k):v["text"] for k,v in data["recognition"].items()}
                            if on_change: on_change()
                            refresh()
                            if b:status.set(status.get()+" Cancelled; partial results retained.")
                    buttons()
        except queue.Empty:pass
        window.after(100,poll)

    def still_valid():
        if state["busy"] or not state["source_verified"] or get_snapshot()!=state["snapshot"]:
            messagebox.showwarning("Stale results","Review changed. Run verification again.",parent=window)
            return False
        try:
            if fingerprint(data["audio"])!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
                raise ValueError("Source files changed. Reanalyze first.")
        except (OSError,ValueError) as exc:
            messagebox.showerror("Source changed",str(exc),parent=window)
            state["source_verified"]=False
            buttons()
            return False
        return True

    def swap():
        f=selection()
        if f is None or f.partner is None or not still_valid():return
        other=state["findings"][f.partner]
        if messagebox.askyesno("Confirm possible swap",
              f"Exchange these assignments?\n\nExpected: {f.expected}\nHeard: {f.transcript}\n\n"
              f"Expected: {other.expected}\nHeard: {other.transcript}\n\n"
              "Listen to both clips before approving. Both will become Unreviewed.",parent=window):
            apply_swap(f.index,f.partner)
            state["snapshot"]=get_snapshot()
            refresh(f.index)

    def mark():
        f=selection()
        if f is None or not still_valid():return
        if get_snapshot().states[f.index] in ("Approved","Missing"):return
        mark_review(f.index)
        state["snapshot"]=get_snapshot()
        refresh(f.index)

    def assign(batch=False):
        if not apply_assignments or not still_valid():return
        f=selection()
        matches=[m for m in state["assignments"].values() if m.proposed is not None] if batch else [
            m for m in state["assignments"].values() if f and m.index==f.index and m.proposed is not None]
        if not matches:return
        examples="\n".join(f"{m.index+1}: {data['lines'][m.proposed].name} — {data['lines'][m.proposed].text}" for m in matches[:5])
        if not messagebox.askyesno("Confirm assignment suggestions",
              f"Apply {len(matches)} text-based assignment(s)?\n\n{examples}\n\n"
              "Alternative takes may be created. Existing approved/rejected regions remain untouched. Listen and approve separately.",parent=window):return
        try:
            snap=get_snapshot()
            updated=apply_suggestions(snap,data["lines"],state["transcripts"],[m.index for m in matches],matcher)
            apply_assignments(updated,matches[0].index)
            state["snapshot"]=get_snapshot()
            refresh(matches[0].index)
        except ValueError as exc:messagebox.showerror("Cannot assign",str(exc),parent=window)

    start_button=ttk.Button(controls,text="Recognize locally",command=start)
    start_button.pack(side="left")
    reuse_button=ttk.Button(controls,text="Use saved transcripts",command=lambda:start(True))
    reuse_button.pack(side="left",padx=4)
    cancel_button=ttk.Button(controls,text="Cancel run",command=cancel)
    cancel_button.pack(side="left",padx=5)
    swap_button=ttk.Button(controls,text="Apply suggested swap…",command=swap)
    swap_button.pack(side="left",padx=5)
    review_button=ttk.Button(controls,text="Mark needs review",command=mark)
    review_button.pack(side="left",padx=5)
    assignment_controls=ttk.Frame(window,padding=(10,0,10,8))
    assignment_controls.grid(row=6,column=0,sticky="ew")
    assign_button=ttk.Button(assignment_controls,text="Assign selected…",command=assign)
    assign_button.pack(side="left",padx=4)
    batch_button=ttk.Button(assignment_controls,text="Apply clear matches…",command=lambda:assign(True))
    batch_button.pack(side="left",padx=4)
    def close():
        if state["busy"]:
            cancel()
            return
        state["closed"]=True
        try:save_settings({"model":model.get(),"device":device.get(),"language":language.get()},prefs_path)
        except OSError:pass
        window.destroy()
    ttk.Button(controls,text="Close",command=close).pack(side="right")
    table.bind("<<TreeviewSelect>>",show_detail)
    mode_picker.bind("<<ComboboxSelected>>",lambda e:refresh())
    window.protocol("WM_DELETE_WINDOW",close)
    previous=valid_evidence(data.get("recognition",{}),get_snapshot())
    if previous:
        state["snapshot"]=get_snapshot()
        state["transcripts"]={int(k):v["text"] for k,v in previous.items()}
        # Saved evidence is viewable; require a fresh run before applying suggestions.
        refresh()
        status.set(status.get()+" Saved evidence; use saved transcripts to recheck source hashes before applying corrections.")
    buttons()
    window.after(100,poll)
    return window
