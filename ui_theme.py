"""Shared lightweight Tk/ttk presentation and review filters."""
from __future__ import annotations

from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk


@dataclass(frozen=True)
class Palette:
    background: str
    surface: str
    field: str
    text: str
    muted: str
    border: str
    hover: str
    selected: str
    selected_text: str
    accent: str
    accent_hover: str
    accent_text: str
    good: str
    warning: str
    danger: str
    orphan: str
    stripe: str


PALETTES={
    "Dark":Palette("#171d26","#212a36","#151b24","#e4eaf2","#9eafc3","#394657",
                   "#344255","#37516f","#ffffff","#3b72b5","#4c85c8","#ffffff",
                   "#8ad4a9","#f3c477","#ffa1a1","#cfb1f5","#1b2430"),
    "Light":Palette("#f1f4f8","#ffffff","#ffffff","#233247","#536579","#c8d3df",
                    "#e3ebf5","#d4e5fa","#142c49","#245ea5","#3474bd","#ffffff",
                    "#176946","#955600","#a12c2c","#77559a","#f2f6fb"),
}
FILTERS=("All regions","Awaiting review","Approved","Rejected / missing","Unassigned","Alternative takes")


def palette_for(name):
    return PALETTES.get(name,PALETTES["Dark"])


def active_palette(widget):
    return palette_for(getattr(widget._root(),"_s4g_theme","Dark"))


def review_matches(state,assignment_count,unassigned,flags,query,filename,dialogue,character,mode="All regions",flagged=False):
    if flagged and (state=="Approved" or not (flags or state in ("Needs review","Missing"))):
        return False
    if mode=="Awaiting review" and state not in ("Unreviewed","Needs review"):return False
    if mode=="Approved" and state!="Approved":return False
    if mode=="Rejected / missing" and state!="Missing":return False
    if mode=="Unassigned" and not unassigned:return False
    if mode=="Alternative takes" and (unassigned or assignment_count<=1):return False
    words=query.casefold().split()
    haystack=" ".join((filename,dialogue,character)).casefold()
    return all(word in haystack for word in words)


def apply_theme(root,name):
    name=name if name in PALETTES else "Dark"
    root._s4g_theme=name
    p=palette_for(name)
    style=ttk.Style(root)
    style.theme_use("clam")
    style.configure(".",background=p.background,foreground=p.text,fieldbackground=p.field,
                    bordercolor=p.border,lightcolor=p.border,darkcolor=p.border,
                    selectbackground=p.selected,selectforeground=p.selected_text,
                    troughcolor=p.field,focuscolor=p.accent)
    style.configure("TFrame",background=p.background)
    style.configure("Panel.TFrame",background=p.surface)
    style.configure("TLabel",background=p.background,foreground=p.text)
    style.configure("Panel.TLabel",background=p.surface,foreground=p.text)
    style.configure("Title.TLabel",font=("TkDefaultFont",17,"bold"),foreground=p.text)
    style.configure("Section.TLabel",font=("TkDefaultFont",10,"bold"),foreground=p.text)
    style.configure("Muted.TLabel",foreground=p.muted)
    style.configure("Status.TLabel",background=p.surface,foreground=p.muted,padding=(10,6))
    style.configure("TButton",background=p.surface,foreground=p.text,padding=(8,5),borderwidth=1)
    style.map("TButton",background=[("disabled",p.background),("pressed",p.selected),("active",p.hover)],
              foreground=[("disabled",p.muted),("!disabled",p.text)])
    style.configure("Accent.TButton",background=p.accent,foreground=p.accent_text,padding=(10,5),borderwidth=1)
    style.map("Accent.TButton",background=[("disabled",p.surface),("pressed",p.selected),("active",p.accent_hover)],
              foreground=[("disabled",p.muted),("!disabled",p.accent_text)])
    style.configure("TEntry",fieldbackground=p.field,foreground=p.text,insertcolor=p.text,padding=4)
    style.configure("TCombobox",fieldbackground=p.field,background=p.surface,foreground=p.text,
                    arrowcolor=p.text,padding=3)
    style.map("TCombobox",fieldbackground=[("readonly",p.field)],foreground=[("readonly",p.text)],
              selectbackground=[("readonly",p.field)],selectforeground=[("readonly",p.text)])
    for kind in ("TCheckbutton","TRadiobutton"):
        style.configure(kind,background=p.background,foreground=p.text,indicatorbackground=p.field,
                        indicatorforeground=p.text,padding=3)
        style.map(kind,background=[("active",p.background)],foreground=[("disabled",p.muted)],
                  indicatorbackground=[("selected",p.accent)])
    style.configure("TLabelframe",background=p.background,bordercolor=p.border)
    style.configure("TLabelframe.Label",background=p.background,foreground=p.muted)
    style.configure("Treeview",background=p.field,fieldbackground=p.field,foreground=p.text,
                    borderwidth=0,rowheight=29)
    style.map("Treeview",background=[("selected",p.selected)],foreground=[("selected",p.selected_text)])
    style.configure("Treeview.Heading",background=p.surface,foreground=p.text,padding=(6,6),relief="flat")
    style.map("Treeview.Heading",background=[("active",p.hover)])
    style.configure("TScrollbar",background=p.surface,troughcolor=p.field,arrowcolor=p.text,bordercolor=p.border)
    style.configure("Horizontal.TProgressbar",background=p.accent,troughcolor=p.field,bordercolor=p.border)
    style.configure("TPanedwindow",background=p.background)
    # Classic Tk controls and future dialogs. OS-native file/message dialogs
    # retain their platform appearance.
    for pattern,value in (
        ("*Toplevel.background",p.background),("*Listbox.background",p.field),
        ("*Listbox.foreground",p.text),("*Listbox.selectBackground",p.selected),
        ("*Listbox.selectForeground",p.selected_text),("*Menu.background",p.surface),
        ("*Menu.foreground",p.text),("*Menu.activeBackground",p.selected),
        ("*Menu.activeForeground",p.selected_text),("*TCombobox*Listbox.background",p.field),
        ("*TCombobox*Listbox.foreground",p.text),("*TCombobox*Listbox.selectBackground",p.selected),
        ("*TCombobox*Listbox.selectForeground",p.selected_text)):
        root.option_add(pattern,value,80)
    root.configure(background=p.background)

    def visit(widget):
        if isinstance(widget,tk.Toplevel):
            widget.configure(background=p.background)
        elif isinstance(widget,tk.Listbox):
            widget.configure(background=p.field,foreground=p.text,selectbackground=p.selected,
                             selectforeground=p.selected_text)
        elif isinstance(widget,tk.Menu):
            widget.configure(background=p.surface,foreground=p.text,activebackground=p.selected,
                             activeforeground=p.selected_text)
        elif isinstance(widget,ttk.Treeview):
            configure_tags(widget,p)
        for child in widget.winfo_children():visit(child)
    visit(root)
    return p


def configure_tags(tree,p=None):
    p=p or active_palette(tree)
    for tag,color in (("flag",p.warning),("warn",p.warning),("approved",p.good),("missing",p.danger),
                      ("Present",p.good),("Missing",p.danger),("Check",p.warning),("Duplicate",p.warning),
                      ("Orphan",p.orphan)):
        tree.tag_configure(tag,foreground=color)
    tree.tag_configure("stripe",background=p.stripe)


def time_label(seconds):
    seconds=max(0.,seconds)
    if seconds>=3600:
        hours=int(seconds//3600)
        minutes=int(seconds//60)%60
        return f"{hours}:{minutes:02d}:{seconds%60:05.2f}"
    if seconds>=60:
        return f"{int(seconds//60)}:{seconds%60:05.2f}"
    return f"{seconds:.2f}"
