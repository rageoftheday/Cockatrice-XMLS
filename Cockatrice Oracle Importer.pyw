import time, hashlib, subprocess, argparse, gzip, json, lzma, os, shutil, sys, tempfile, threading, queue, urllib.request, urllib.parse, zipfile
from pathlib import Path
from datetime import datetime
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

TOKENS='https://raw.githubusercontent.com/Cockatrice/Magic-Token/master/tokens.xml'
PRESETS={'Official Cockatrice': ('https://www.mtgjson.com/api/v5/AllPrintings.json.xz', TOKENS), 'RageOfTheDay': ('https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/mtg.xml','https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/tokens.xml.xz'), 'Ebbit': ('https://github.com/ebbit1q/mtgxml/releases/latest/download/mtg.xml.xz', TOKENS), 'Custom': ('','')}
LIMIT=8*1024*1024*1024
HOME=Path.home()
CONFIG=(Path(os.getenv('APPDATA',HOME)) if sys.platform=='win32' else HOME/'Library/Application Support' if sys.platform=='darwin' else Path(os.getenv('XDG_CONFIG_HOME',HOME/'.config')))/'CockatriceUniversalImporter'/'settings.json'
def candidates():
    paths=[Path(os.getenv('LOCALAPPDATA',HOME))/'Cockatrice/Cockatrice',Path(os.getenv('APPDATA',HOME))/'Cockatrice/Cockatrice',HOME/'Library/Application Support/Cockatrice/Cockatrice',HOME/'Library/Application Support/Cockatrice',HOME/'.local/share/Cockatrice/Cockatrice',HOME/'.var/app/io.github.Cockatrice.cockatrice/data/Cockatrice/Cockatrice',HOME/'Desktop/CockatricePortable/data',Path(sys.executable).parent/'data',Path.cwd()/'data']
    return list(dict.fromkeys(str(p) for p in paths if p.is_dir()))
def copy_limited(src,dst,report=lambda n:None):
    n=0
    while True:
        b=src.read(1024*1024)
        if not b: break
        n+=len(b)
        if n>LIMIT: raise ValueError('File exceeds 8 GiB safety limit')
        dst.write(b); report(n)
def fetch(source,dest,report):
    if urllib.parse.urlsplit(source).scheme=='https':
        req=urllib.request.Request(source,headers={'User-Agent':'CockatriceUniversalImporter/0.3'})
        with urllib.request.urlopen(req,timeout=45) as r, dest.open('wb') as w:
            if urllib.parse.urlsplit(r.geturl()).scheme!='https': raise ValueError('Insecure redirect')
            copy_limited(r,w,lambda n:report(n,int(r.headers.get('Content-Length') or 0)))
    elif Path(source).is_file():
        with open(source,'rb') as r,dest.open('wb') as w: copy_limited(r,w,lambda n:report(n,Path(source).stat().st_size))
    else: raise ValueError('Use an HTTPS URL or existing local file')
def unpack(src,dst,kind):
    with src.open('rb') as f: magic=f.read(6)
    with dst.open('wb') as w:
        if magic.startswith(b'\xfd7zXZ\x00'):
            with lzma.open(src,'rb') as r: copy_limited(r,w)
        elif magic.startswith(b'\x1f\x8b'):
            with gzip.open(src,'rb') as r: copy_limited(r,w)
        elif zipfile.is_zipfile(src):
            with zipfile.ZipFile(src) as z:
                entries=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(('.xml','.json'))]
                preferred=[i for i in entries if Path(i.filename).name.lower() in ({'cards.xml','mtg.xml','allprintings.json'} if kind=='cards' else {'tokens.xml'})]
                entries=preferred or entries
                if len(entries)!=1: raise ValueError('ZIP must contain one unambiguous XML database')
                with z.open(entries[0]) as r: copy_limited(r,w)
        else:
            with src.open('rb') as r: copy_limited(r,w)
def validate(path,kind):
    # Reject DTDs/entities before parsing, including UTF-16/32 encodings.
    with path.open('rb') as f:
        tail=b''
        while chunk:=f.read(1024*1024):
            probe=tail+chunk.replace(b'\x00',b'').upper()
            if b'<!DOCTYPE' in probe or b'<!ENTITY' in probe: raise ValueError('DTD/entity declarations are not supported')
            tail=probe[-32:]
    count=tokens=0; stack=[]
    for event,e in ET.iterparse(path,events=('start','end')):
        if event=='start':
            if not stack and e.tag!='cockatrice_carddatabase': raise ValueError('Not a Cockatrice XML database')
            stack.append(e)
        else:
            if e.tag=='card' and len(stack)==3 and stack[-2].tag=='cards':
                if not e.findtext('name'): raise ValueError('Card missing name')
                count+=1
                if e.findtext('token')=='1' or e.findtext('prop/token')=='1': tokens+=1
                stack[-2].remove(e)
            stack.pop()
    if not count: raise ValueError('Empty database')
    if kind=='cards' and tokens>count/2: raise ValueError('Token database selected as cards')
    if kind=='tokens' and tokens<=count/2: raise ValueError('Database is not predominantly token records')
    return count

def install(folder,sources,log,progress=lambda *a:None):
    folder=Path(folder).expanduser().resolve()
    if not folder.is_dir(): raise ValueError('Select an existing Cockatrice data directory')
    with tempfile.TemporaryDirectory(prefix='.cui-',dir=folder) as tmp:
        tmp=Path(tmp); staged={}
        for kind,source in sources.items():
            log(f'Downloading {kind}...'); raw=tmp/(kind+'.download'); xml=tmp/(kind+'.xml')
            started=time.monotonic()
            fetch(source,raw,lambda n,total:progress(kind,n,total,time.monotonic()-started))
            progress(kind,0,0,0)
            log(f'Extracting and validating {kind}...')
            unpack(raw,xml,kind)
            with xml.open('rb') as f: probe=f.read(4096).lstrip(b'\xef\xbb\xbf \r\n\t')
            if probe.startswith(b'{'):
                if kind!='cards': raise ValueError('JSON conversion is only supported for cards')
                from converter import convert
                source_json=tmp/'AllPrintings.json'; xml.rename(source_json)
                log('Converting MTGJSON (experimental)...'); convert(source_json,xml,log)
            count=validate(xml,kind); staged[kind]=xml
            log(f'{kind}: {count:,} records validated')
        for kind in list(staged):
            target=folder/(kind+'.xml')
            if target.is_file() and digest(target)==digest(staged[kind]):
                del staged[kind]; log(f'{kind}: unchanged; keeping existing file')
        if not staged: log('Already up to date'); return
        backup=folder/'CUI-backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f'); backup.mkdir(parents=True)
        for kind in staged:
            target=folder/(kind+'.xml')
            if target.exists(): shutil.copy2(target,backup/target.name)
        changed=[]
        try:
            for kind,xml in staged.items():
                target=folder/(kind+'.xml'); os.replace(xml,target); changed.append(target)
        except Exception:
            for target in changed:
                old=backup/target.name
                if old.exists(): shutil.copy2(old,target)
                else: target.unlink(missing_ok=True)
            raise
        log(f'Installed successfully. Backup: {backup}')

def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def restore(folder,backup,log):
    folder=Path(folder).resolve(); backup=Path(backup).resolve()
    if backup.parent != (folder/'CUI-backups').resolve(): raise ValueError('Choose a backup belonging to this data folder')
    sources={k:str(backup/(k+'.xml')) for k in ('cards','tokens') if (backup/(k+'.xml')).is_file()}
    if not sources: raise ValueError('No database files in backup')
    install(folder,sources,log)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--quick',action='store_true'); args=parser.parse_args()
    try: cfg=json.loads(CONFIG.read_text(encoding='utf-8'))
    except (OSError,ValueError): cfg={}
    root=tk.Tk(); root.title('Cockatrice Universal Importer 0.3'); root.geometry('850x680'); root.minsize(650,480)
    frame=ttk.Frame(root,padding=18); frame.pack(fill='both',expand=True); frame.columnconfigure(1,weight=1)
    provider=tk.StringVar(value=cfg.get('provider','Official Cockatrice')); urls=PRESETS.get(provider.get(),PRESETS['Custom']); cards=tk.StringVar(value=cfg.get('cards',urls[0])); tokens=tk.StringVar(value=cfg.get('tokens',urls[1])); dirs=candidates(); folder=tk.StringVar(value=cfg.get('folder',dirs[0] if dirs else '')); usecards=tk.BooleanVar(value=cfg.get('usecards',True)); usetokens=tk.BooleanVar(value=cfg.get('usetokens',True)); remember=tk.BooleanVar(value=True)
    ttk.Label(frame,text='Cockatrice Universal Importer',font=('TkDefaultFont',18,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,15))
    ttk.Label(frame,text='Provider').grid(row=1,column=0,sticky='w'); combo=ttk.Combobox(frame,textvariable=provider,values=list(PRESETS),state='readonly'); combo.grid(row=1,column=1,sticky='ew'); combo.bind('<<ComboboxSelected>>',lambda e:(cards.set(PRESETS[provider.get()][0]),tokens.set(PRESETS[provider.get()][1])))
    for row,label,var,flag in [(2,'Cards',cards,usecards),(3,'Tokens',tokens,usetokens)]:
        ttk.Checkbutton(frame,text=label,variable=flag).grid(row=row,column=0,sticky='w',pady=6); ttk.Entry(frame,textvariable=var).grid(row=row,column=1,sticky='ew'); ttk.Button(frame,text='Local file',command=lambda v=var: (lambda p:v.set(p) if p else None)(filedialog.askopenfilename())).grid(row=row,column=2,padx=5)
    ttk.Label(frame,text='Data folder').grid(row=4,column=0,sticky='w'); ttk.Combobox(frame,textvariable=folder,values=dirs).grid(row=4,column=1,sticky='ew'); ttk.Button(frame,text='Browse',command=lambda:(lambda p:folder.set(p) if p else None)(filedialog.askdirectory())).grid(row=4,column=2)
    ttk.Checkbutton(frame,text='Save as my default for next launch',variable=remember).grid(row=5,column=1,sticky='w',pady=8)
    meter=ttk.Progressbar(frame,mode='determinate',maximum=100);meter.grid(row=8,column=0,columnspan=3,sticky='ew')
    detail=tk.StringVar(value='Ready');ttk.Label(frame,textvariable=detail).grid(row=9,column=0,columnspan=3,sticky='w')
    status=tk.Text(frame,height=10,wrap='word',state='disabled'); status.grid(row=7,column=0,columnspan=3,sticky='nsew',pady=8); frame.rowconfigure(7,weight=1)
    q=queue.Queue(); busy=False
    def start(quick=False):
        nonlocal busy
        if busy:return
        if quick:
            try:
                saved=json.loads(CONFIG.read_text(encoding='utf-8'))
                for key,var in [('provider',provider),('cards',cards),('tokens',tokens),('folder',folder),('usecards',usecards),('usetokens',usetokens)]: var.set(saved[key])
            except (OSError,ValueError,KeyError): detail.set('Save a default before using Quick Update');return
        sources={k:v.get().strip() for k,v,f in [('cards',cards,usecards),('tokens',tokens,usetokens)] if f.get()}
        if not sources or not all(sources.values()) or not folder.get().strip(): messagebox.showerror('Missing settings','Select a folder and supply each enabled database URL.');return
        if 'cards' in sources and (provider.get()=='Official Cockatrice' or 'allprintings' in sources['cards'].lower()):
            if not messagebox.askyesno('Experimental converter','MTGJSON conversion is experimental and not yet verified against Oracle. Use a test folder first. Continue?'):return
        if not messagebox.askokcancel('Confirm import',f'Close Cockatrice before continuing. Replace selected databases in:\n{folder.get()}?'):return
        if remember.get():
            CONFIG.parent.mkdir(parents=True,exist_ok=True); CONFIG.write_text(json.dumps(dict(provider=provider.get(),cards=cards.get(),tokens=tokens.get(),folder=folder.get(),usecards=usecards.get(),usetokens=usetokens.get()),indent=2),encoding='utf-8')
        dest=folder.get(); busy=True; lock(True); detail.set('Starting import...');meter['value']=0
        q.put(('log',f'Provider: {provider.get()}'))
        def work():
            try: install(dest,sources,lambda s:q.put(('log',s)),lambda *a:q.put(('progress',a)));q.put(('done','Import complete'))
            except Exception as e:q.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll():
        nonlocal busy
        while not q.empty():
            kind,msg=q.get()
            if kind=='progress':
                name,n,total,elapsed=msg
                if not n: meter.config(mode='indeterminate');meter.start(15);detail.set(f'{name}: processing...');continue
                meter.stop();meter.config(mode='determinate');meter['value']=100*n/total if total else 0
                speed=n/max(elapsed,0.001);eta=f'{max(0,total-n)/speed:.0f}s' if total else 'unknown'
                detail.set(f'{name}: {n/1048576:.1f} MiB | {speed/1048576:.1f} MiB/s | elapsed {elapsed:.0f}s | remaining {eta}');continue
            status.config(state='normal');status.insert('end',msg+'\n');status.see('end');status.config(state='disabled')
            if kind!='log':
                busy=False;lock(False);meter.stop();meter.config(mode='determinate');meter['value']=100 if kind=='done' else 0;detail.set(msg)
        root.after(100,poll)
    button=ttk.Button(frame,text='Download & Install',command=start);button.grid(row=6,column=1,sticky='ew',pady=6)
    def lock(active):
        for w in (button,quickbtn,restorebtn,openbtn): w.config(state='disabled' if active else 'normal')
    def restore_click():
        nonlocal busy
        if busy:return
        dest=folder.get(); chosen=filedialog.askdirectory(initialdir=str(Path(dest)/'CUI-backups'),title='Choose backup folder')
        if not chosen or not messagebox.askokcancel('Restore','Close Cockatrice first. Restore selected backup?'):return
        busy=True;lock(True)
        def work():
            try:restore(dest,chosen,lambda s:q.put(('log',s)));q.put(('done','Backup restored'))
            except Exception as e:q.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def open_cockatrice():
        try:
            if sys.platform=='darwin': subprocess.Popen(['open','-a','Cockatrice'])
            else:
                exe=shutil.which('cockatrice') or next((str(p) for p in [Path(folder.get()).parent/'cockatrice.exe',Path(os.getenv('ProgramFiles','C:/Program Files'))/'Cockatrice/cockatrice.exe',Path(os.getenv('ProgramFiles(x86)','C:/Program Files (x86)'))/'Cockatrice/cockatrice.exe'] if p.is_file()),None)
                if not exe: exe=filedialog.askopenfilename(title='Select Cockatrice executable')
                if exe: subprocess.Popen([exe],cwd=str(Path(exe).parent),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError as e: detail.set(str(e))
    actions=ttk.Frame(frame);actions.grid(row=10,column=0,columnspan=3,sticky='ew',pady=8)
    quickbtn=ttk.Button(actions,text='Quick Update',command=lambda:start(True));quickbtn.pack(side='left',expand=True,fill='x')
    restorebtn=ttk.Button(actions,text='Restore Backup',command=restore_click);restorebtn.pack(side='left',expand=True,fill='x')
    openbtn=ttk.Button(actions,text='Open Cockatrice',command=open_cockatrice);openbtn.pack(side='left',expand=True,fill='x')
    root.protocol('WM_DELETE_WINDOW',lambda:messagebox.showwarning('Import running','Wait until the import finishes.') if busy else root.destroy());root.after(100,poll)
    if args.quick:root.after(300,start)
    root.mainloop()
if __name__=='__main__':main()
