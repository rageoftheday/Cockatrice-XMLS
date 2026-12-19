import time, hashlib, subprocess, argparse, gzip, json, lzma, os, shutil, sys, tempfile, threading, queue, urllib.request, urllib.parse, zipfile
from pathlib import Path
from datetime import datetime
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

TOKENS='https://raw.githubusercontent.com/Cockatrice/Magic-Token/master/tokens.xml'
PRESETS={'Official Cockatrice': ('https://www.mtgjson.com/api/v5/AllPrintings.json.xz', TOKENS), 'RageOfTheDay': ('https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/mtg.xml','https://raw.githubusercontent.com/rageoftheday/Cockatrice-XMLS/refs/heads/main/tokens.xml.xz'), 'Ebbit': ('https://github.com/ebbit1q/mtgxml/releases/latest/download/mtg.xml.xz', TOKENS), 'Custom': ('','')}
ORACLE="https://api.scryfall.com/bulk-data/oracle-tags"
FILENAMES={"cards":"cards.xml","tokens":"tokens.xml","oracle":"oracle-tags.json"}
LIMIT=8*1024*1024*1024
HOME=Path.home()
CONFIG=(Path(os.getenv('APPDATA',HOME)) if sys.platform=='win32' else HOME/'Library/Application Support' if sys.platform=='darwin' else Path(os.getenv('XDG_CONFIG_HOME',HOME/'.config')))/'CockatriceUniversalImporter'/'settings.json'
def default_folder():
    if sys.platform=='win32': return Path(os.getenv('LOCALAPPDATA', HOME/'AppData/Local'))/'Cockatrice/Cockatrice'
    if sys.platform=='darwin': return HOME/'Library/Application Support/Cockatrice/Cockatrice'
    return Path(os.getenv('XDG_DATA_HOME', HOME/'.local/share'))/'Cockatrice/Cockatrice'
def candidates():
    paths=[default_folder(), HOME/'Library/Application Support/Cockatrice', HOME/'.var/app/io.github.Cockatrice.cockatrice/data/Cockatrice/Cockatrice']
    if sys.platform=='win32': paths.append(Path(os.getenv('APPDATA',HOME/'AppData/Roaming'))/'Cockatrice/Cockatrice')
    roots=[HOME/'Desktop',HOME/'Downloads',HOME/'Documents',Path.cwd(),Path(sys.argv[0]).resolve().parent,Path(sys.executable).parent]
    if sys.platform=='win32':
        import string
        roots.extend(Path(d+':/') for d in string.ascii_uppercase if Path(d+':/').is_dir())
    for root in roots:
        paths.extend([root/'CockatricePortable/data',root/'Cockatrice/data',root/'data'])
        try:
            paths.extend(p/'data' for p in root.iterdir() if 'cockatrice' in p.name.lower() and p.is_dir())
        except OSError: pass
    found=[]
    for p in paths:
        try:
            if p.is_dir() and (p==default_folder() or any((p/n).exists() for n in ('cards.xml','tokens.xml','customsets','settings','decks'))):
                v=str(p.resolve())
                if v not in found: found.append(v)
        except OSError: pass
    return found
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
        req=urllib.request.Request(source,headers={'User-Agent':'CockatriceUniversalImporter/1.0.0-rc5','Accept':'application/json, */*'})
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
                entries=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(('.xml','.json','.jsonl'))]
                preferred=[i for i in entries if Path(i.filename).name.lower() in ({'cards.xml','mtg.xml','allprintings.json'} if kind=='cards' else {'oracle-tags.json','oracle_tags.json'} if kind=='oracle' else {'tokens.xml'})]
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

def oracle_payload(path):
    with path.open(encoding='utf-8-sig') as f:
        try: return json.load(f)
        except json.JSONDecodeError:
            f.seek(0)
            try: return [json.loads(line) for line in f if line.strip()]
            except json.JSONDecodeError as exc: raise ValueError(f'Invalid Oracle JSON/JSONL: {exc}') from exc

def validate_oracle(data):
    records=data if isinstance(data,list) else next((data[k] for k in ('data','tags','oracle_tags') if isinstance(data.get(k),list)),None) if isinstance(data,dict) else None
    if not records or not all(isinstance(r,dict) for r in records): raise ValueError('Invalid or empty Oracle tags database; received '+(str(list(data.keys())[:20]) if isinstance(data,dict) else type(data).__name__))
    if not all(any(isinstance(r.get(k),str) and r[k].strip() for k in ('id','name','label','tag','slug')) for r in records): raise ValueError('Oracle tag records lack identifiers')
    return len(records)

def merge_tags(source, target, records, mapping, parents=True, log=print, audit=None, verbose=False):
    from collections import defaultdict
    byid={r['id']:r for r in records if r.get('id') and r.get('slug')}
    tags=defaultdict(set)
    for r in byid.values():
        if not isinstance(r.get('taggings'),list): raise ValueError('Invalid taggings')
        seen=set(); pending=[r['id']]
        while pending:
            tid=pending.pop()
            if tid in seen or tid not in byid: continue
            seen.add(tid)
            # Exported taggings already include the native direct associations.
            # Do not recursively expand the taxonomy in native-compatible mode.
        slugs={byid[t]['slug'] for t in seen}
        for item in r['taggings']:
            if item.get('oracle_id'): tags[item['oracle_id']].update(slugs)
    if not tags: raise ValueError('No Oracle tag associations')
    names=defaultdict(set); ids=defaultdict(set); editions=defaultdict(set)
    for r in mapping:
        oid=r.get('oracle_id'); name=r.get('name')
        if oid and name:
            names[name].add(oid)
            if r.get('id'): ids[r['id']].add(oid)
            if r.get('set') and r.get('collector_number'):
                editions[(r['set'].upper(),str(r['collector_number']))].add(oid)
        for face in r.get('card_faces') or []:
            foid=face.get('oracle_id') or oid
            if foid and face.get('name'): names[face['name']].add(foid)
    if not names: raise ValueError('Empty Oracle card mapping')
    validate(source,'cards')
    tree=ET.parse(source,parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    matched=tagged=skipped=0; unmatched=[]; no_tags=[]; added=removed=0; changes=[]
    for card in tree.getroot().findall('cards/card'):
        name=card.findtext('name') or ''; sets=card.findall('set')
        typ=card.findtext('prop/type') or ''
        if name.isdecimal() or typ.startswith('Token') or card.findtext('token')=='1':
            skipped+=1; continue
        candidates=names.get(name,set())
        printing=set().union(*(ids.get(e.get('uuid'),set()) for e in sets))
        edition=set().union(*(editions.get(((e.text or '').upper(),e.get('num')),set()) for e in sets))
        # Prefer exact printing evidence; never overwrite on conflicting evidence.
        evidence=printing or edition
        if len(evidence)==1:
            candidates=evidence
        elif evidence:
            candidates=candidates & evidence
        elif len(candidates)==1:
            # Name-only matches are unsafe for playtest and unknown-set variants.
            if any((e.text or '').upper() in {'CMB1','CMB2','UNK','UST','UNF'} for e in sets):
                candidates=set()
        if len(candidates)!=1:
            unmatched.append(name); continue
        matched+=1; values=tags.get(next(iter(candidates)),set()); prop=card.find('prop')
        if prop is None:
            if not values: continue
            prop=ET.SubElement(card,'prop')
        old=prop.find('tags')
        previous=set((old.text or '').split()) if old is not None else set()
        added+=len(values-previous); removed+=len(previous-values)
        if values!=previous: changes.append(dict(card=name, added=sorted(values-previous), removed=sorted(previous-values)))
        if not values: no_tags.append(name)
        if values:
            tagged+=1
            if old is None: old=ET.SubElement(prop,'tags')
            old.text=' '.join(sorted(values))
        elif old is not None: prop.remove(old)
    if not tagged: raise ValueError('No cards matched Oracle tags; existing database preserved')
    # Preserve the original XML prolog, including licensing comments.
    with source.open('rb') as f: prefix=f.read(65536)
    start=prefix.find(b'<cockatrice_carddatabase')
    if start<0: raise ValueError('Cannot preserve XML header')
    with target.open('wb') as f:
        f.write(prefix[:start]); tree.write(f,encoding='utf-8',xml_declaration=False)
    validate(target,'cards'); log(f'Oracle: {matched:,} cards matched; {tagged:,} tagged')
    log(f'Oracle audit: {skipped:,} tokens/counters skipped; {len(unmatched):,} unmatched; {len(no_tags):,} matched without tags; {added:,} added; {removed:,} removed')
    if audit is not None: audit.update(matched=matched, tagged=tagged, skipped=skipped, unmatched=unmatched, without_tags=no_tags, added=added, removed=removed, changes=changes)
    if verbose and unmatched: log('Unmatched cards: '+', '.join(unmatched))
    if verbose and no_tags: log('Matched without tags: '+', '.join(no_tags))

def oracle_mapping(tmp, log, progress):
    raw=tmp/'mapping.download'; payload=tmp/'mapping.json'
    log('Resolving Oracle card identifiers...')
    fetch('https://api.scryfall.com/bulk-data/default-cards',raw,lambda *a:None)
    meta=json.loads(raw.read_text(encoding='utf-8'))
    uri=meta.get('jsonl_download_uri') or meta.get('download_uri')
    if meta.get('type')!='default_cards' or not uri or urllib.parse.urlsplit(uri).scheme!='https': raise ValueError('Invalid Oracle card metadata')
    started=time.monotonic(); fetch(uri,raw,lambda n,total:progress('Oracle mapping',n,total,time.monotonic()-started))
    progress('Oracle mapping',0,0,0); unpack(raw,payload,'oracle')
    return stream_mapping(payload)

def stream_mapping(path):
    # Keep only one bulk record in memory at a time.
    with path.open(encoding='utf-8-sig') as f:
        first=f.read(4096).lstrip(); f.seek(0)
        if first.startswith('['):
            import ijson
            yield from ijson.items(f,'item',use_float=True)
        else:
            for line in f:
                if line.strip(): yield json.loads(line)

def install(folder,sources,log,progress=lambda *a:None,parents=True,audit=None,verbose=False):
    folder=Path(folder).expanduser().resolve()
    if not folder.is_dir(): raise ValueError('Select an existing Cockatrice data directory')
    with tempfile.TemporaryDirectory(prefix='.cui-',dir=folder) as tmp:
        tmp=Path(tmp); staged={}; tag_records=None
        for kind,source in sources.items():
            log(f'Downloading {kind}...'); raw=tmp/(kind+'.download'); xml=tmp/FILENAMES[kind]
            started=time.monotonic()
            fetch(source,raw,lambda n,total:progress(kind,n,total,time.monotonic()-started))
            progress(kind,0,0,0)
            log(f'Extracting and validating {kind}...')
            unpack(raw,xml,kind)
            if kind=='oracle':
                data=oracle_payload(xml)
                if isinstance(data,dict) and ('jsonl_download_uri' in data or 'download_uri' in data):
                    uri=data.get('jsonl_download_uri') or data.get('download_uri')
                    if not isinstance(uri,str) or urllib.parse.urlsplit(uri).scheme!='https': raise ValueError('Invalid Oracle tags download URI')
                    if data.get('type','oracle_tags').replace('-','_')!='oracle_tags': raise ValueError('Not Oracle tags metadata')
                    log('Resolving latest Oracle tags download...')
                    started=time.monotonic()
                    fetch(uri,raw,lambda n,total:progress(kind,n,total,time.monotonic()-started))
                    progress(kind,0,0,0); unpack(raw,xml,kind); data=oracle_payload(xml)
                # Normalize JSONL to a JSON array for the existing output format.
                if isinstance(data,dict) and any(k in data for k in ('label','slug')) and 'taggings' in data:
                    data=[data]
                count=validate_oracle(data)
                records=data if isinstance(data,list) else next(data[k] for k in ('data','tags','oracle_tags') if isinstance(data.get(k),list))
                with xml.open('w',encoding='utf-8',newline='\n') as f: json.dump(records,f,ensure_ascii=False,separators=(',',':')); f.write('\n')
                tag_records=records
                log(f'{kind}: {count:,} records validated'); continue
            with xml.open('rb') as f: probe=f.read(4096).lstrip(b'\xef\xbb\xbf \r\n\t')
            if probe.startswith(b'{'):
                if kind!='cards': raise ValueError('JSON conversion is only supported for cards')
                source_json=tmp/'AllPrintings.json'; xml.rename(source_json)
                log('Converting MTGJSON...'); convert(source_json,xml,log,verbose,source)
            count=validate(xml,kind); staged[kind]=xml
            log(f'{kind}: {count:,} records validated')
        if tag_records is not None:
            source=staged.get('cards',folder/'cards.xml')
            if not source.is_file(): raise ValueError('Oracle-only update requires existing cards.xml')
            merged=tmp/'merged.xml'
            merge_tags(source,merged,tag_records,oracle_mapping(tmp,log,progress),parents,log,audit,verbose)
            staged['cards']=merged
        for kind in list(staged):
            target=folder/FILENAMES[kind]
            if target.is_file() and digest(target)==digest(staged[kind]):
                del staged[kind]; log(f'{kind}: unchanged; keeping existing file')
        if not staged: log('Already up to date'); return
        backup=commit_files(folder, {FILENAMES[k]:v for k,v in staged.items()})
        log(f'Installed successfully. Backup: {backup}')

def commit_files(folder, replacements):
    backup=folder/'CUI-backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup.mkdir(parents=True)
    manifest={}
    for name in replacements:
        target=folder/name
        manifest[name]=target.is_file()
        if manifest[name]: shutil.copy2(target,backup/name)
    (backup/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
    changed=[]
    try:
        for name,source in replacements.items():
            target=folder/name
            if source is None: target.unlink(missing_ok=True)
            else: os.replace(source,target)
            changed.append(name)
    except Exception:
        for name in reversed(changed):
            if manifest[name]: shutil.copy2(backup/name,folder/name)
            else: (folder/name).unlink(missing_ok=True)
        raise
    return backup

def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def restore(folder,backup,log):
    folder=Path(folder).resolve(); backup=Path(backup).resolve()
    if backup.parent != (folder/'CUI-backups').resolve(): raise ValueError('Choose a backup belonging to this data folder')
    allowed={'cards.xml':'cards','tokens.xml':'tokens'}
    manifest_path=backup/'manifest.json'
    manifest=json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.is_file() else {n:True for n in allowed if (backup/n).is_file()}
    if not isinstance(manifest,dict) or not manifest or any(n not in allowed or type(v) is not bool for n,v in manifest.items()): raise ValueError('Invalid or empty backup manifest')
    with tempfile.TemporaryDirectory(prefix='.cui-restore-',dir=folder) as tmp:
        replacements={}
        for name,existed in manifest.items():
            if existed:
                validate(backup/name,allowed[name]); dest=Path(tmp)/name
                shutil.copy2(backup/name,dest); replacements[name]=dest
            else: replacements[name]=None
        saved=commit_files(folder,replacements)
    log(f'Restored successfully. Pre-restore backup: {saved}')

"""Experimental independent MTGJSON v5 converter; not Oracle-equivalent."""
import json, re, sqlite3, tempfile
import xml.etree.ElementTree as E
from datetime import datetime, timezone
from pathlib import Path

FORMAT_XML = '<formats>\n  <format formatName="Historic">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-historic" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-historic" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Commander">\n    <minDeckSize>100</minDeckSize>\n    <maxDeckSize>100</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-commander" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-commander" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Duel">\n    <minDeckSize>100</minDeckSize>\n    <maxDeckSize>100</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-duel" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-duel" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Brawl">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>60</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-brawl" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-brawl" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Vintage">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="1">restricted</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-vintage" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-vintage" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="StandardBrawl">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>60</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-standardbrawl" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-standardbrawl" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Modern">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-modern" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-modern" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Pauper">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-pauper" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-pauper" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Predh">\n    <minDeckSize>100</minDeckSize>\n    <maxDeckSize>100</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-predh" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-predh" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Pioneer">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-pioneer" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-pioneer" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Timeless">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-timeless" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-timeless" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="OldSchool">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-oldschool" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-oldschool" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="PauperCommander">\n    <minDeckSize>100</minDeckSize>\n    <maxDeckSize>100</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-paupercommander" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-paupercommander" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Future">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-future" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-future" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Penny">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-penny" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-penny" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Premodern">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-premodern" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-premodern" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Oathbreaker">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>60</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="1">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-oathbreaker" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-oathbreaker" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Standard">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-standard" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-standard" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n  <format formatName="Legacy">\n    <minDeckSize>60</minDeckSize>\n    <maxDeckSize>0</maxDeckSize>\n    <maxSideboardSize>15</maxSideboardSize>\n    <allowedCounts>\n      <count max="4">legal</count>\n      <count max="0">banned</count>\n    </allowedCounts>\n    <exceptions>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="type" match="regex" value="\\bBasic\\b[^—]+\\bLand\\b" />\n      </exception>\n      <exception>\n        <maxCopies>unlimited</maxCopies>\n        <cardCondition field="text" match="contains" value="A deck can have any number of" />\n      </exception>\n      <exception>\n        <maxCopies>9</maxCopies>\n        <cardCondition field="name" match="equals" value="Nazgûl" />\n        <cardCondition field="format-legacy" match="equals" value="legal" />\n      </exception>\n      <exception>\n        <maxCopies>7</maxCopies>\n        <cardCondition field="name" match="equals" value="Seven Dwarves" />\n        <cardCondition field="format-legacy" match="equals" value="legal" />\n      </exception>\n    </exceptions>\n  </format>\n</formats>\n    '
SET_PRIORITIES = {'PPCY': 30, 'EVG': 20, 'PTDMU': 30, 'RVR': 30, 'OANA': 20, 'MH3': 20, 'G03': 30, 'YONE': 40, 'DRB': 30, 'OHOP': 30, 'ATRC': 30, 'PWOR': 30, 'EVE': 10, 'H17': 40, 'PAKH': 30, 'HA4': 30, 'STLA': 30, 'MKM': 10, 'PTSP': 30, 'PVAN': 40, 'PLG21': 30, 'PUDS': 30, 'PRWK': 30, 'OLGC': 30, '6ED': 10, 'AMH2': 30, 'ZNE': 30, 'KHC': 20, 'LCI': 10, 'F17': 30, 'PH17': 40, 'ORI': 10, 'M14': 10, 'PF26': 30, 'PD2': 30, 'SOK': 10, 'A25': 30, 'V09': 30, 'PR23': 30, 'PSDC': 30, 'H09': 30, 'PW25': 30, 'AECL': 30, 'YWOE': 40, 'AKHM': 30, 'PLTR': 30, 'PDKA': 30, 'APC': 10, 'PCA': 30, '30A': 30, 'DOM': 10, 'PMPS11': 30, 'VOW': 10, 'MUL': 30, 'MCLB': 40, 'TK': 0, 'ANA': 20, 'M21': 10, 'PCSP': 30, 'MB1': 30, 'J20': 30, 'LRW': 10, 'F13': 30, 'GK1': 30, 'ME3': 30, 'PLC': 10, 'PXLN': 30, 'PIKO': 30, 'SCH': 30, 'VOC': 20, 'PJJT': 30, 'HBG': 40, 'MMQ': 10, 'G06': 30, 'WC03': 30, 'PL25': 30, 'YSNC': 40, 'CMD': 20, 'PPLS': 30, 'MBRO': 40, 'WWOE': 30, 'LEG': 10, 'V13': 30, 'JGP': 30, 'MDD': 10, 'SCG': 10, 'PISD': 30, '8ED': 10, 'J17': 30, 'PA1': 30, 'Q06': 30, 'TMC': 30, 'OC18': 30, 'CMB1': 40, 'LTR': 20, 'VMA': 30, 'ADSK': 30, 'BBD': 20, 'P05': 30, 'CMB2': 40, 'YOTJ': 40, 'PBFZ': 30, 'WHO': 20, 'PCY': 10, 'AFRA': 30, 'BRC': 20, 'POGW': 30, 'ATRK': 30, 'KHM': 10, 'PRTR': 30, 'SOS': 10, 'ULST': 40, 'PXTC': 30, 'SBRO': 30, 'ALA': 10, 'PMH2': 30, 'Q08': 30, 'PALP': 30, 'SVOW': 30, 'PKTK': 30, 'PNPH': 30, 'GNT': 30, 'J21': 20, 'PF23': 30, 'BIG': 10, 'ULG': 10, 'F14': 30, 'PMPS06': 30, 'ACMM': 30, 'HOU': 10, 'WOE': 10, 'P5DN': 30, 'PTMP': 30, 'F04': 30, 'SZNR': 30, 'Q05': 30, 'HHO': 40, 'ATLE': 30, 'IMA': 30, 'ME1': 30, 'PMKM': 30, 'WMKM': 30, 'PMOM': 30, 'P07': 30, 'FMOM': 30, 'C21': 20, 'PURL': 30, 'PJ21': 30, 'FTMC': 30, 'PGPX': 30, 'RFIN': 30, 'GN2': 30, 'PBBD': 30, 'G01': 30, 'P06': 30, 'PTHB': 30, 'SPE': 30, 'PMEI': 30, 'PWCS': 30, 'SDS': 30, 'FDC': 20, 'PM11': 30, 'PCEL': 30, 'J15': 30, 'PL21': 30, 'PF27': 30, 'ODY': 10, 'PAFR': 30, 'FJMP': 30, 'TMT': 10, 'P10': 30, 'MSNC': 40, 'UGL': 40, 'P30T': 30, 'P02': 20, 'ANB': 20, 'WMOM': 30, 'ATLA': 30, 'L12': 30, 'HOP': 30, 'FBB': 100, 'RIX': 10, 'PM10': 30, 'E01': 30, 'LEA': 10, 'GK2': 30, 'PHUK': 30, 'DD2': 20, 'PAPC': 30, 'PTSR': 30, 'PAL01': 30, 'DDN': 20, 'AA4': 30, 'BRB': 30, 'OC13': 30, '2XM': 30, 'OTJ': 10, 'PLGN': 30, 'PH19': 40, 'MSC': 20, 'H1R': 20, 'PS19': 30, 'PBIG': 30, 'PDFT': 30, 'PDIS': 30, 'Q02': 30, 'M11': 10, 'HML': 10, 'P10E': 30, 'MH1': 20, 'O90P': 30, 'P8ED': 30, 'PSNC': 30, 'AINR': 30, 'V16': 30, 'PH21': 40, 'DD1': 20, 'YSOS': 40, 'MP2': 30, 'F03': 30, 'GPT': 10, 'F08': 30, 'M3C': 20, 'EOS': 30, 'PSUS': 30, 'PAL99': 30, 'CP3': 20, 'ARN': 10, 'J13': 30, 'SMOM': 30, 'YNEO': 40, 'DDJ': 20, 'PAL05': 30, 'PLNY': 30, 'SUM': 10, 'PJUD': 30, 'PCON': 30, 'TSP': 10, 'SNC': 10, 'PSOI': 30, 'AA2': 30, 'PARL': 30, 'AZNR': 30, 'PCBB': 30, 'DCI': 30, 'DDP': 20, 'PDP15': 30, '9ED': 10, 'PSS3': 30, 'OC19': 30, 'WMC': 30, 'AMOM': 30, 'FIC': 20, 'PPP1': 30, 'PJSE': 30, 'HA7': 30, 'UND': 40, 'YDMU': 40, 'CSP': 10, 'PLS': 10, 'THP2': 30, 'PUNH': 30, 'WTH': 10, 'PBNG': 30, 'PPTK': 30, 'PAL04': 30, 'PCHK': 30, 'PMRD': 30, 'SOA': 30, 'OMB': 30, 'PTOR': 30, 'UMA': 30, 'CC2': 30, 'FJ22': 30, 'MBS': 10, 'L14': 30, 'ALCI': 30, 'PH20': 40, 'PDP14': 30, 'PAL06': 30, 'PMBS': 30, 'DDT': 20, 'CON': 10, 'OPC2': 30, 'HA5': 30, 'FRA': 10, 'XLN': 10, 'WFIN': 30, 'PHEL': 30, 'P9ED': 30, 'TDAG': 30, 'L13': 30, 'CHR': 30, 'ACR': 20, 'PDP13': 30, 'SMID': 30, 'PL24': 30, 'G00': 30, 'MACR': 40, 'DDK': 20, 'PDSK': 30, 'F16': 30, 'DTK': 10, 'ALL': 10, 'PDGM': 30, 'BRR': 30, 'PDOM': 30, 'F10': 30, 'PPRO': 30, 'ASTX': 30, 'MZNR': 40, 'M10': 10, 'PUST': 30, 'PHOU': 30, 'PELP': 30, 'E02': 30, 'ONE': 10, 'BCHR': 30, 'MD1': 30, 'FCLU': 30, 'PSOS': 30, 'PM14': 30, 'DFT': 10, 'ARC': 30, 'TD0': 30, 'WOT': 30, 'G18': 30, 'PWOE': 30, 'TBTH': 30, 'ME4': 30, 'ASPM': 30, 'J16': 30, 'GVL': 20, 'TMP': 10, 'PLCI': 30, 'MM2': 30, 'CN2': 20, 'M12': 10, 'PM12': 30, 'OC21': 30, 'PCLB': 30, 'SLC': 30, 'CNS': 20, 'BNG': 10, 'DVD': 20, 'WC99': 30, 'AVOW': 30, 'C19': 20, 'YEOE': 40, 'EXP': 30, 'PF20': 30, 'C14': 20, 'DST': 10, 'PTG': 40, 'WC97': 30, 'S99': 20, 'PUMA': 30, 'ROE': 10, 'PTC': 30, 'HOB': 10, 'FNM': 30, 'GS1': 20, 'TOR': 10, '5DN': 10, 'V10': 30, 'PONE': 30, 'PGRU': 30, 'OC17': 30, 'OC14': 30, 'SLU': 30, 'MRD': 10, 'P15A': 30, 'PFRF': 30, 'SIS': 30, 'ITP': 20, 'AEOE': 30, 'PECL': 30, 'SOM': 10, 'PSPM': 30, 'UNF': 40, 'MBC': 20, 'PMDA': 30, 'SNEO': 30, 'KTK': 10, 'P08': 30, 'MMH2': 40, 'NPH': 10, 'AMID': 30, 'OC16': 30, 'ONC': 20, 'PDP10': 30, 'PD3': 30, 'FFDN': 30, 'HA1': 30, 'AMKM': 30, 'PORI': 30, 'PSS2': 30, 'G10': 30, 'THS': 10, 'FTLA': 30, 'FBRO': 30, 'G02': 30, 'PW27': 30, 'M20': 10, 'DDR': 20, 'SLCI': 30, 'DDF': 20, 'MGB': 30, 'PH18': 40, '4BB': 100, 'OPCA': 30, 'DRK': 10, 'PWOS': 30, 'YDFT': 40, 'W16': 20, 'PZNR': 30, 'Q07': 30, 'YLCI': 40, 'SHM': 10, 'C15': 20, 'PKLD': 30, 'MKC': 20, 'G99': 30, 'OC15': 30, 'AJMP': 20, 'SLP': 30, 'PL22': 30, 'F02': 30, 'SOC': 20, 'GDY': 30, 'INV': 10, 'PW23': 30, 'AMSH': 30, 'SMSH': 30, 'CST': 30, 'TFTH': 30, 'OCMD': 30, 'V17': 30, 'MMID': 40, 'AA3': 30, 'YFRA': 40, 'DDL': 20, 'MPS': 30, 'PFIN': 30, 'PRNA': 30, 'PTSNC': 30, 'RTR': 10, '10E': 10, 'UGIN': 30, 'DSC': 20, 'THP3': 30, 'PJOU': 30, 'PW21': 30, 'WC04': 30, 'TPR': 30, 'F06': 30, 'PLG24': 30, 'AKH': 10, 'MLTR': 40, 'JVC': 20, 'GTC': 10, 'RAV': 10, 'PWAR': 30, 'NAC': 20, 'PSVC': 30, 'PNEM': 30, 'PZ1': 30, 'PDST': 30, 'AHOC': 30, 'SSTX': 30, 'DMC': 20, 'M13': 10, 'PMAT': 30, 'PSHM': 30, 'JUD': 10, 'G05': 30, 'ATDM': 30, 'YTDM': 40, 'FRC': 20, 'CLB': 20, 'ISD': 10, 'NCC': 20, 'P04': 30, 'M19': 10, 'MM3': 30, 'PSTH': 30, 'C17': 20, 'AKR': 30, 'AVR': 10, 'SLD': 30, 'EA1': 30, 'AFIC': 30, 'REX': 30, 'F11': 30, 'ARB': 10, 'PMIC': 30, 'PGPT': 30, 'CMA': 20, 'KLD': 10, 'PMH1': 30, 'POR': 20, 'PHPR': 30, 'PTBRO': 30, 'PRCQ': 30, 'WAR': 10, 'J14': 30, '5ED': 10, 'HA3': 30, 'ADFT': 30, 'BLB': 10, 'DPA': 30, 'PS15': 30, 'PMID': 30, 'PFUT': 30, 'S00': 20, 'FLTR': 30, 'CED': 30, 'SMH3': 30, 'LMAR': 30, 'PLG25': 30, 'YMID': 40, 'PINV': 30, 'MED': 30, 'PF25': 30, 'PS18': 30, 'CM1': 30, 'TDC': 20, 'J19': 30, 'G04': 30, 'PTLA': 30, 'DDC': 20, 'SKHM': 30, 'PM15': 30, 'DDS': 20, 'F01': 30, 'OVNT': 30, 'THP1': 30, 'ATQ': 10, 'SS3': 30, 'IKO': 10, 'PIDW': 30, 'PDTK': 30, 'PJAS': 30, 'JTLA': 30, 'PUNK': 40, 'NEC': 20, 'PJSC': 30, 'PNAT': 30, 'ME2': 30, 'BTD': 30, 'OARC': 30, 'PSS1': 30, 'PDMU': 30, 'PM21': 30, 'V15': 30, 'PELD': 30, 'JP1': 30, 'PIP': 20, 'PF19': 30, 'SPM': 10, 'AMH3': 30, 'TSB': 10, 'PMOA': 40, 'EOC': 20, 'Q03': 30, 'TD2': 20, 'AACR': 30, 'FIN': 10, 'J12': 30, 'RIN': 100, 'P22': 30, 'RQS': 30, 'AONE': 30, 'AHOB': 30, 'PMPS07': 30, 'MOC': 20, 'PFRA': 30, 'PLRW': 30, 'FEM': 10, 'P23': 30, 'ATMT': 30, 'PODY': 30, 'PSCG': 30, 'PHOP': 30, 'VIS': 10, 'SPG': 30, 'V12': 30, 'EA3': 30, 'P03': 30, 'DIS': 10, 'PPLC': 30, 'ATH': 30, 'DSK': 10, 'FCA': 30, 'PDP12': 30, 'ECL': 10, 'FWB': 10, 'DKA': 10, '40K': 20, 'ASNC': 30, 'G17': 30, 'ICE': 10, 'P30A': 30, 'PSPL': 30, 'DMR': 30, 'MONE': 40, 'THB': 10, 'PS14': 30, 'PTHS': 30, 'V11': 30, 'PNEO': 30, 'PLST': 30, 'OCLB': 30, 'PW22': 30, '4ED': 10, 'ALTR': 30, 'TLE': 30, 'PAVR': 30, 'ANEO': 30, 'P09': 30, 'PEVE': 30, 'NAU': 10, 'PMH3': 30, 'OCM1': 30, 'PEMN': 30, 'SUNF': 40, 'HOC': 30, 'PCMD': 30, 'ABLB': 30, 'NEO': 10, 'OE01': 30, 'DD3': 20, 'DBL': 20, 'G07': 30, 'PNCC': 30, 'ONS': 10, 'SCD': 20, 'PLTC': 30, 'FUT': 10, 'YBLB': 40, 'UNH': 40, 'CLU': 20, 'PW12': 30, 'PL23': 30, 'SIR': 30, 'PAL03': 30, 'LEB': 10, 'PWWK': 30, 'AOTJ': 30, 'BLC': 20, 'PW24': 30, 'STA': 30, 'PTDM': 30, 'ZEN': 10, 'YECL': 40, 'XANA': 30, 'L15': 30, 'MH2': 20, 'PMMQ': 30, 'JMP': 20, 'PMPS09': 30, 'PDTP': 30, 'MKHM': 40, 'OUNK': 40, 'CEI': 30, 'SLX': 30, 'PDRC': 30, 'G11': 30, 'PSDG': 30, 'PBOK': 30, 'F07': 30, 'P30H': 30, 'PS17': 30, 'PEOE': 30, 'OC20': 30, 'EA2': 30, 'OAFC': 30, '2ED': 10, 'PAL02': 30, 'PRAV': 30, 'BOT': 30, 'PHTR': 40, 'CMM': 30, 'ADMU': 30, '2X2': 30, 'PLG20': 30, 'KLR': 30, 'PARB': 30, 'PVOW': 30, 'PMPS08': 30, 'FDMU': 30, 'CM2': 20, 'SS1': 30, 'MPR': 30, 'ASOS': 30, 'PZ2': 30, 'MDMU': 40, 'STX': 10, 'PTKDF': 30, 'CP2': 20, 'ALTC': 30, 'GN3': 30, 'YDSK': 40, 'Q04': 30, 'DDH': 20, 'PULG': 30, 'PSTX': 30, 'DDD': 20, 'PAST': 30, 'PEXO': 30, 'MIC': 20, 'PM13': 30, 'PALA': 30, 'PR2': 30, '7ED': 10, 'STH': 10, 'PZA': 30, 'PGRN': 30, 'FDN': 10, 'UST': 40, 'ZNC': 20, 'DDG': 20, 'DDE': 20, 'AA1': 30, 'PL26': 30, 'DKM': 30, 'AFC': 20, 'CP1': 20, 'PSOK': 30, 'MVOW': 40, 'TRK': 10, 'HA6': 30, 'PBLB': 30, 'M15': 10, 'MSTX': 40, 'G09': 30, 'WONE': 30, 'C18': 20, 'AMH1': 30, 'PS11': 100, 'DDM': 20, 'F12': 30, '3ED': 10, 'P2HG': 30, 'L17': 30, 'AFDN': 30, 'OM1': 10, 'WC98': 30, 'PSS4': 30, 'UDS': 10, 'PBRO': 30, 'PPC1': 30, 'AFR': 10, 'PM19': 30, 'J22': 20, 'L16': 30, 'PTK': 20, 'YBRO': 40, 'PIO': 30, 'MOR': 10, 'V14': 30, 'PRW2': 30, 'P30M': 30, 'ABRO': 30, 'ACLB': 30, 'PM20': 30, 'MMA': 30, 'PEWK': 30, 'J18': 30, 'PRED': 30, 'FONE': 30, 'PSAL': 100, 'PUSG': 30, 'PONS': 30, 'PRM': 30, 'OVOC': 30, 'H2R': 20, 'SOI': 10, 'PCMR': 30, 'DGM': 10, 'F09': 30, 'AAFR': 30, 'ECC': 20, 'PMPS10': 30, 'LGN': 10, 'PAER': 30, 'OTP': 30, 'CMR': 20, 'PW11': 30, 'C20': 20, 'EXO': 10, 'AWOE': 30, 'W17': 20, 'MB2': 30, 'PAL00': 30, 'C16': 20, 'EMA': 30, 'PSS5': 30, 'EMN': 10, 'MSH': 10, 'RNA': 10, 'LCC': 20, 'PROE': 30, 'PH22': 40, 'JOU': 10, 'DMU': 10, 'F15': 30, 'NEM': 10, 'PF24': 30, 'POTJ': 30, 'USG': 10, 'WC02': 30, 'DDU': 20, 'ELD': 10, 'C13': 20, 'MOM': 10, 'PW26': 30, 'PRIX': 30, 'PSSC': 30, 'CC1': 30, 'EOE': 10, 'F05': 30, 'PH23': 40, 'PMPS': 30, 'OTC': 20, 'SLZ': 30, 'PFDN': 30, 'Q01': 30, 'WC01': 30, 'MID': 10, 'BRO': 10, 'DDI': 20, 'PLGM': 30, 'MAT': 10, 'PANA': 30, 'DDO': 20, 'OLEP': 30, 'J25': 20, 'REN': 100, 'CHK': 10, 'DDQ': 20, 'AFIN': 30, 'SS2': 30, 'TSR': 30, 'PKHM': 30, 'MNEO': 40, 'MAR': 30, 'BFZ': 10, 'WWK': 10, 'MDC': 20, 'FMSC': 30, 'PC2': 30, 'MAFR': 40, 'TLA': 10, 'GRN': 10, 'PCNS': 30, 'PZEN': 30, 'MIR': 10, 'FJ25': 30, 'PLG22': 30, 'BOK': 10, 'WC00': 30, 'PGTC': 30, 'PSOM': 30, 'TDM': 10, 'YMKM': 40, 'OAFR': 30, 'LTC': 20, 'DRC': 20, 'PS16': 30, 'AER': 10, 'OGW': 10, 'PCMP': 30, 'TRC': 20, 'ZNR': 10, 'FRF': 10, 'G08': 30, 'F18': 30, 'WDMU': 30, 'P11': 30, 'INR': 30, 'PMOR': 30, 'UNK': 40, 'HA2': 30, 'WOC': 20, 'OMIC': 30, 'CUST': 200, 'KHCUST': 200, 'CTOK': 200, 'TMDD': 30, 'TNAU': 30}
SET_TYPES = {'PPCY': 'Promo', 'EVG': 'Duel Deck', 'PTDMU': 'Token', 'RVR': 'Masters', 'OANA': 'Starter', 'MH3': 'Draft Innovation', 'G03': 'Promo', 'YONE': 'Alchemy', 'DRB': 'From the Vault', 'OHOP': 'Planechase', 'ATRC': 'Memorabilia', 'PWOR': 'Promo', 'EVE': 'Expansion', 'H17': 'Funny', 'PAKH': 'Promo', 'HA4': 'Box', 'STLA': 'Token', 'MKM': 'Expansion', 'PTSP': 'Promo', 'PVAN': 'Vanguard', 'PLG21': 'Promo', 'PUDS': 'Promo', 'PRWK': 'Promo', 'OLGC': 'Memorabilia', '6ED': 'Core', 'AMH2': 'Memorabilia', 'ZNE': 'Masterpiece', 'KHC': 'Commander', 'LCI': 'Expansion', 'F17': 'Promo', 'PH17': 'Funny', 'ORI': 'Core', 'M14': 'Core', 'PF26': 'Promo', 'PD2': 'Premium Deck', 'SOK': 'Expansion', 'A25': 'Masters', 'V09': 'From the Vault', 'PR23': 'Promo', 'PSDC': 'Promo', 'H09': 'Premium Deck', 'PW25': 'Promo', 'AECL': 'Memorabilia', 'YWOE': 'Alchemy', 'AKHM': 'Memorabilia', 'PLTR': 'Promo', 'PDKA': 'Promo', 'APC': 'Expansion', 'PCA': 'Planechase', '30A': 'Memorabilia', 'DOM': 'Expansion', 'PMPS11': 'Promo', 'VOW': 'Expansion', 'MUL': 'Masterpiece', 'MCLB': 'Minigame', 'TK': 'Tokens', 'ANA': 'Starter', 'M21': 'Core', 'PCSP': 'Promo', 'MB1': 'Masters', 'J20': 'Promo', 'LRW': 'Expansion', 'F13': 'Promo', 'GK1': 'Box', 'ME3': 'Masters', 'PLC': 'Expansion', 'PXLN': 'Promo', 'PIKO': 'Promo', 'SCH': 'Promo', 'VOC': 'Commander', 'PJJT': 'Promo', 'HBG': 'Alchemy', 'MMQ': 'Expansion', 'G06': 'Promo', 'WC03': 'Memorabilia', 'PL25': 'Promo', 'YSNC': 'Alchemy', 'CMD': 'Commander', 'PPLS': 'Promo', 'MBRO': 'Minigame', 'WWOE': 'Token', 'LEG': 'Expansion', 'V13': 'From the Vault', 'JGP': 'Promo', 'MDD': 'Expansion', 'SCG': 'Expansion', 'PISD': 'Promo', '8ED': 'Core', 'J17': 'Promo', 'PA1': 'Box', 'Q06': 'Box', 'TMC': 'Eternal', 'OC18': 'Memorabilia', 'CMB1': 'Funny', 'LTR': 'Draft Innovation', 'VMA': 'Masters', 'ADSK': 'Memorabilia', 'BBD': 'Draft Innovation', 'P05': 'Promo', 'CMB2': 'Funny', 'YOTJ': 'Alchemy', 'PBFZ': 'Promo', 'WHO': 'Commander', 'PCY': 'Expansion', 'AFRA': 'Memorabilia', 'BRC': 'Commander', 'POGW': 'Promo', 'ATRK': 'Memorabilia', 'KHM': 'Expansion', 'PRTR': 'Promo', 'SOS': 'Expansion', 'ULST': 'Funny', 'PXTC': 'Promo', 'SBRO': 'Token', 'ALA': 'Expansion', 'PMH2': 'Promo', 'Q08': 'Box', 'PALP': 'Promo', 'SVOW': 'Token', 'PKTK': 'Promo', 'PNPH': 'Promo', 'GNT': 'Box', 'J21': 'Draft Innovation', 'PF23': 'Promo', 'BIG': 'Expansion', 'ULG': 'Expansion', 'F14': 'Promo', 'PMPS06': 'Promo', 'ACMM': 'Memorabilia', 'HOU': 'Expansion', 'WOE': 'Expansion', 'P5DN': 'Promo', 'PTMP': 'Promo', 'F04': 'Promo', 'SZNR': 'Token', 'Q05': 'Box', 'HHO': 'Funny', 'ATLE': 'Memorabilia', 'IMA': 'Masters', 'ME1': 'Masters', 'PMKM': 'Promo', 'WMKM': 'Token', 'PMOM': 'Promo', 'P07': 'Promo', 'FMOM': 'Memorabilia', 'C21': 'Commander', 'PURL': 'Promo', 'PJ21': 'Promo', 'FTMC': 'Memorabilia', 'PGPX': 'Promo', 'RFIN': 'Promo', 'GN2': 'Box', 'PBBD': 'Promo', 'G01': 'Promo', 'P06': 'Promo', 'PTHB': 'Promo', 'SPE': 'Eternal', 'PMEI': 'Promo', 'PWCS': 'Promo', 'SDS': 'Masterpiece', 'FDC': 'Commander', 'PM11': 'Promo', 'PCEL': 'Memorabilia', 'J15': 'Promo', 'PL21': 'Promo', 'PF27': 'Promo', 'ODY': 'Expansion', 'PAFR': 'Promo', 'FJMP': 'Memorabilia', 'TMT': 'Expansion', 'P10': 'Promo', 'MSNC': 'Minigame', 'UGL': 'Funny', 'P30T': 'Promo', 'P02': 'Starter', 'ANB': 'Starter', 'WMOM': 'Token', 'ATLA': 'Memorabilia', 'L12': 'Token', 'HOP': 'Planechase', 'FBB': 'Core', 'RIX': 'Expansion', 'PM10': 'Promo', 'E01': 'Archenemy', 'LEA': 'Core', 'GK2': 'Box', 'PHUK': 'Box', 'DD2': 'Duel Deck', 'PAPC': 'Promo', 'PTSR': 'Promo', 'PAL01': 'Promo', 'DDN': 'Duel Deck', 'AA4': 'Box', 'BRB': 'Box', 'OC13': 'Memorabilia', '2XM': 'Masters', 'OTJ': 'Expansion', 'PLGN': 'Promo', 'PH19': 'Funny', 'MSC': 'Commander', 'H1R': 'Draft Innovation', 'PS19': 'Promo', 'PBIG': 'Promo', 'PDFT': 'Promo', 'PDIS': 'Promo', 'Q02': 'Box', 'M11': 'Core', 'HML': 'Expansion', 'P10E': 'Promo', 'MH1': 'Draft Innovation', 'O90P': 'Memorabilia', 'P8ED': 'Promo', 'PSNC': 'Promo', 'AINR': 'Memorabilia', 'V16': 'From the Vault', 'PH21': 'Funny', 'DD1': 'Duel Deck', 'YSOS': 'Alchemy', 'MP2': 'Masterpiece', 'F03': 'Promo', 'GPT': 'Expansion', 'F08': 'Promo', 'M3C': 'Commander', 'EOS': 'Masterpiece', 'PSUS': 'Promo', 'PAL99': 'Promo', 'CP3': 'Starter', 'ARN': 'Expansion', 'J13': 'Promo', 'SMOM': 'Token', 'YNEO': 'Alchemy', 'DDJ': 'Duel Deck', 'PAL05': 'Promo', 'PLNY': 'Promo', 'SUM': 'Core', 'PJUD': 'Promo', 'PCON': 'Promo', 'TSP': 'Expansion', 'SNC': 'Expansion', 'PSOI': 'Promo', 'AA2': 'Box', 'PARL': 'Promo', 'AZNR': 'Memorabilia', 'PCBB': 'Promo', 'DCI': 'Promo', 'DDP': 'Duel Deck', 'PDP15': 'Promo', '9ED': 'Core', 'PSS3': 'Promo', 'OC19': 'Memorabilia', 'WMC': 'Promo', 'AMOM': 'Memorabilia', 'FIC': 'Commander', 'PPP1': 'Promo', 'PJSE': 'Promo', 'HA7': 'Box', 'UND': 'Funny', 'YDMU': 'Alchemy', 'CSP': 'Expansion', 'PLS': 'Expansion', 'THP2': 'Memorabilia', 'PUNH': 'Promo', 'WTH': 'Expansion', 'PBNG': 'Promo', 'PPTK': 'Promo', 'PAL04': 'Promo', 'PCHK': 'Promo', 'PMRD': 'Promo', 'SOA': 'Masterpiece', 'OMB': 'Masterpiece', 'PTOR': 'Promo', 'UMA': 'Masters', 'CC2': 'Arsenal', 'FJ22': 'Memorabilia', 'MBS': 'Expansion', 'L14': 'Token', 'ALCI': 'Memorabilia', 'PH20': 'Funny', 'PDP14': 'Promo', 'PAL06': 'Promo', 'PMBS': 'Promo', 'DDT': 'Duel Deck', 'CON': 'Expansion', 'OPC2': 'Planechase', 'HA5': 'Box', 'FRA': 'Expansion', 'XLN': 'Expansion', 'WFIN': 'Token', 'PHEL': 'Memorabilia', 'P9ED': 'Promo', 'TDAG': 'Memorabilia', 'L13': 'Token', 'CHR': 'Masters', 'ACR': 'Draft Innovation', 'PDP13': 'Promo', 'SMID': 'Token', 'PL24': 'Promo', 'G00': 'Promo', 'MACR': 'Minigame', 'DDK': 'Duel Deck', 'PDSK': 'Promo', 'F16': 'Promo', 'DTK': 'Expansion', 'ALL': 'Expansion', 'PDGM': 'Promo', 'BRR': 'Masterpiece', 'PDOM': 'Promo', 'F10': 'Promo', 'PPRO': 'Promo', 'ASTX': 'Memorabilia', 'MZNR': 'Minigame', 'M10': 'Core', 'PUST': 'Promo', 'PHOU': 'Promo', 'PELP': 'Promo', 'E02': 'Box', 'ONE': 'Expansion', 'BCHR': 'Masters', 'MD1': 'Box', 'FCLU': 'Memorabilia', 'PSOS': 'Promo', 'PM14': 'Promo', 'DFT': 'Expansion', 'ARC': 'Archenemy', 'TD0': 'Box', 'WOT': 'Masterpiece', 'G18': 'Box', 'PWOE': 'Promo', 'TBTH': 'Memorabilia', 'ME4': 'Masters', 'ASPM': 'Memorabilia', 'J16': 'Promo', 'GVL': 'Duel Deck', 'TMP': 'Expansion', 'PLCI': 'Promo', 'MM2': 'Masters', 'CN2': 'Draft Innovation', 'M12': 'Core', 'PM12': 'Promo', 'OC21': 'Memorabilia', 'PCLB': 'Promo', 'SLC': 'Box', 'CNS': 'Draft Innovation', 'BNG': 'Expansion', 'DVD': 'Duel Deck', 'WC99': 'Memorabilia', 'AVOW': 'Memorabilia', 'C19': 'Commander', 'YEOE': 'Alchemy', 'EXP': 'Masterpiece', 'PF20': 'Promo', 'C14': 'Commander', 'DST': 'Expansion', 'PTG': 'Funny', 'WC97': 'Memorabilia', 'S99': 'Starter', 'PUMA': 'Masterpiece', 'ROE': 'Expansion', 'PTC': 'Memorabilia', 'HOB': 'Expansion', 'FNM': 'Promo', 'GS1': 'Duel Deck', 'TOR': 'Expansion', '5DN': 'Expansion', 'V10': 'From the Vault', 'PONE': 'Promo', 'PGRU': 'Promo', 'OC17': 'Memorabilia', 'OC14': 'Memorabilia', 'SLU': 'Box', 'MRD': 'Expansion', 'P15A': 'Promo', 'PFRF': 'Promo', 'SIS': 'Masters', 'ITP': 'Starter', 'AEOE': 'Memorabilia', 'PECL': 'Promo', 'SOM': 'Expansion', 'PSPM': 'Promo', 'UNF': 'Funny', 'MBC': 'Draft Innovation', 'PMDA': 'Promo', 'SNEO': 'Token', 'KTK': 'Expansion', 'P08': 'Promo', 'MMH2': 'Minigame', 'NPH': 'Expansion', 'AMID': 'Memorabilia', 'OC16': 'Memorabilia', 'ONC': 'Commander', 'PDP10': 'Promo', 'PD3': 'Premium Deck', 'FFDN': 'Memorabilia', 'HA1': 'Box', 'AMKM': 'Memorabilia', 'PORI': 'Promo', 'PSS2': 'Promo', 'G10': 'Promo', 'THS': 'Expansion', 'FTLA': 'Memorabilia', 'FBRO': 'Memorabilia', 'G02': 'Promo', 'PW27': 'Promo', 'M20': 'Core', 'DDR': 'Duel Deck', 'SLCI': 'Token', 'DDF': 'Duel Deck', 'MGB': 'Box', 'PH18': 'Funny', '4BB': 'Core', 'OPCA': 'Planechase', 'DRK': 'Expansion', 'PWOS': 'Promo', 'YDFT': 'Alchemy', 'W16': 'Starter', 'PZNR': 'Promo', 'Q07': 'Box', 'YLCI': 'Alchemy', 'SHM': 'Expansion', 'C15': 'Commander', 'PKLD': 'Promo', 'MKC': 'Commander', 'G99': 'Promo', 'OC15': 'Memorabilia', 'AJMP': 'Starter', 'SLP': 'Promo', 'PL22': 'Promo', 'F02': 'Promo', 'SOC': 'Commander', 'GDY': 'Promo', 'INV': 'Expansion', 'PW23': 'Promo', 'AMSH': 'Memorabilia', 'SMSH': 'Token', 'CST': 'Box', 'TFTH': 'Memorabilia', 'OCMD': 'Memorabilia', 'V17': 'From the Vault', 'MMID': 'Minigame', 'AA3': 'Box', 'YFRA': 'Alchemy', 'DDL': 'Duel Deck', 'MPS': 'Masterpiece', 'PFIN': 'Promo', 'PRNA': 'Promo', 'PTSNC': 'Promo', 'RTR': 'Expansion', '10E': 'Core', 'UGIN': 'Promo', 'DSC': 'Commander', 'THP3': 'Memorabilia', 'PJOU': 'Promo', 'PW21': 'Promo', 'WC04': 'Memorabilia', 'TPR': 'Masters', 'F06': 'Promo', 'PLG24': 'Promo', 'AKH': 'Expansion', 'MLTR': 'Minigame', 'JVC': 'Duel Deck', 'GTC': 'Expansion', 'RAV': 'Expansion', 'PWAR': 'Promo', 'NAC': 'Commander', 'PSVC': 'Promo', 'PNEM': 'Promo', 'PZ1': 'Treasure Chest', 'PDST': 'Promo', 'AHOC': 'Memorabilia', 'SSTX': 'Token', 'DMC': 'Commander', 'M13': 'Core', 'PMAT': 'Promo', 'PSHM': 'Promo', 'JUD': 'Expansion', 'G05': 'Promo', 'ATDM': 'Memorabilia', 'YTDM': 'Alchemy', 'FRC': 'Commander', 'CLB': 'Draft Innovation', 'ISD': 'Expansion', 'NCC': 'Commander', 'P04': 'Promo', 'M19': 'Core', 'MM3': 'Masters', 'PSTH': 'Promo', 'C17': 'Commander', 'AKR': 'Masters', 'AVR': 'Expansion', 'SLD': 'Box', 'EA1': 'Box', 'AFIC': 'Memorabilia', 'REX': 'Eternal', 'F11': 'Promo', 'ARB': 'Expansion', 'PMIC': 'Memorabilia', 'PGPT': 'Promo', 'CMA': 'Commander', 'KLD': 'Expansion', 'PMH1': 'Promo', 'POR': 'Starter', 'PHPR': 'Promo', 'PTBRO': 'Token', 'PRCQ': 'Promo', 'WAR': 'Expansion', 'J14': 'Promo', '5ED': 'Core', 'HA3': 'Box', 'ADFT': 'Memorabilia', 'BLB': 'Expansion', 'DPA': 'Box', 'PS15': 'Promo', 'PMID': 'Promo', 'PFUT': 'Promo', 'S00': 'Starter', 'FLTR': 'Memorabilia', 'CED': 'Memorabilia', 'SMH3': 'Token', 'LMAR': 'Promo', 'PLG25': 'Promo', 'YMID': 'Alchemy', 'PINV': 'Promo', 'MED': 'Masterpiece', 'PF25': 'Promo', 'PS18': 'Promo', 'CM1': 'Arsenal', 'TDC': 'Commander', 'J19': 'Promo', 'G04': 'Promo', 'PTLA': 'Promo', 'DDC': 'Duel Deck', 'SKHM': 'Token', 'PM15': 'Promo', 'DDS': 'Duel Deck', 'F01': 'Promo', 'OVNT': 'Memorabilia', 'THP1': 'Memorabilia', 'ATQ': 'Expansion', 'SS3': 'Spellbook', 'IKO': 'Expansion', 'PIDW': 'Promo', 'PDTK': 'Promo', 'PJAS': 'Promo', 'JTLA': 'Memorabilia', 'PUNK': 'Funny', 'NEC': 'Commander', 'PJSC': 'Promo', 'PNAT': 'Promo', 'ME2': 'Masters', 'BTD': 'Box', 'OARC': 'Archenemy', 'PSS1': 'Promo', 'PDMU': 'Promo', 'PM21': 'Promo', 'V15': 'From the Vault', 'PELD': 'Promo', 'JP1': 'Promo', 'PIP': 'Commander', 'PF19': 'Promo', 'SPM': 'Expansion', 'AMH3': 'Memorabilia', 'TSB': 'Expansion', 'PMOA': 'Vanguard', 'EOC': 'Commander', 'Q03': 'Box', 'TD2': 'Duel Deck', 'AACR': 'Memorabilia', 'FIN': 'Expansion', 'J12': 'Promo', 'RIN': 'Masters', 'P22': 'Promo', 'RQS': 'Box', 'AONE': 'Memorabilia', 'AHOB': 'Memorabilia', 'PMPS07': 'Promo', 'MOC': 'Commander', 'PFRA': 'Promo', 'PLRW': 'Promo', 'FEM': 'Expansion', 'P23': 'Promo', 'ATMT': 'Memorabilia', 'PODY': 'Promo', 'PSCG': 'Promo', 'PHOP': 'Promo', 'VIS': 'Expansion', 'SPG': 'Masterpiece', 'V12': 'From the Vault', 'EA3': 'Box', 'P03': 'Promo', 'DIS': 'Expansion', 'PPLC': 'Promo', 'ATH': 'Box', 'DSK': 'Expansion', 'FCA': 'Masterpiece', 'PDP12': 'Promo', 'ECL': 'Expansion', 'FWB': 'Core', 'DKA': 'Expansion', '40K': 'Commander', 'ASNC': 'Memorabilia', 'G17': 'Box', 'ICE': 'Expansion', 'P30A': 'Promo', 'PSPL': 'Promo', 'DMR': 'Masters', 'MONE': 'Minigame', 'THB': 'Expansion', 'PS14': 'Promo', 'PTHS': 'Promo', 'V11': 'From the Vault', 'PNEO': 'Promo', 'PLST': 'Masters', 'OCLB': 'Memorabilia', 'PW22': 'Promo', '4ED': 'Core', 'ALTR': 'Memorabilia', 'TLE': 'Eternal', 'PAVR': 'Promo', 'ANEO': 'Memorabilia', 'P09': 'Promo', 'PEVE': 'Promo', 'NAU': 'Expansion', 'PMH3': 'Promo', 'OCM1': 'Memorabilia', 'PEMN': 'Promo', 'SUNF': 'Funny', 'HOC': 'Eternal', 'PCMD': 'Memorabilia', 'ABLB': 'Memorabilia', 'NEO': 'Expansion', 'OE01': 'Archenemy', 'DD3': 'Duel Deck', 'DBL': 'Draft Innovation', 'G07': 'Promo', 'PNCC': 'Promo', 'ONS': 'Expansion', 'SCD': 'Commander', 'PLTC': 'Promo', 'FUT': 'Expansion', 'YBLB': 'Alchemy', 'UNH': 'Funny', 'CLU': 'Draft Innovation', 'PW12': 'Promo', 'PL23': 'Promo', 'SIR': 'Masters', 'PAL03': 'Promo', 'LEB': 'Core', 'PWWK': 'Promo', 'AOTJ': 'Memorabilia', 'BLC': 'Commander', 'PW24': 'Promo', 'STA': 'Masterpiece', 'PTDM': 'Promo', 'ZEN': 'Expansion', 'YECL': 'Alchemy', 'XANA': 'Memorabilia', 'L15': 'Token', 'MH2': 'Draft Innovation', 'PMMQ': 'Promo', 'JMP': 'Draft Innovation', 'PMPS09': 'Promo', 'PDTP': 'Promo', 'MKHM': 'Minigame', 'OUNK': 'Funny', 'CEI': 'Memorabilia', 'SLX': 'Masters', 'PDRC': 'Promo', 'G11': 'Promo', 'PSDG': 'Box', 'PBOK': 'Promo', 'F07': 'Promo', 'P30H': 'Promo', 'PS17': 'Promo', 'PEOE': 'Promo', 'OC20': 'Memorabilia', 'EA2': 'Box', 'OAFC': 'Memorabilia', '2ED': 'Core', 'PAL02': 'Promo', 'PRAV': 'Promo', 'BOT': 'Eternal', 'PHTR': 'Funny', 'CMM': 'Masters', 'ADMU': 'Memorabilia', '2X2': 'Masters', 'PLG20': 'Promo', 'KLR': 'Masters', 'PARB': 'Promo', 'PVOW': 'Promo', 'PMPS08': 'Promo', 'FDMU': 'Memorabilia', 'CM2': 'Commander', 'SS1': 'Spellbook', 'MPR': 'Promo', 'ASOS': 'Memorabilia', 'PZ2': 'Treasure Chest', 'MDMU': 'Minigame', 'STX': 'Expansion', 'PTKDF': 'Promo', 'CP2': 'Starter', 'ALTC': 'Memorabilia', 'GN3': 'Box', 'YDSK': 'Alchemy', 'Q04': 'Box', 'DDH': 'Duel Deck', 'PULG': 'Promo', 'PSTX': 'Promo', 'DDD': 'Duel Deck', 'PAST': 'Box', 'PEXO': 'Promo', 'MIC': 'Commander', 'PM13': 'Promo', 'PALA': 'Promo', 'PR2': 'Promo', '7ED': 'Core', 'STH': 'Expansion', 'PZA': 'Masterpiece', 'PGRN': 'Promo', 'FDN': 'Core', 'UST': 'Funny', 'ZNC': 'Commander', 'DDG': 'Duel Deck', 'DDE': 'Duel Deck', 'AA1': 'Box', 'PL26': 'Promo', 'DKM': 'Box', 'AFC': 'Commander', 'CP1': 'Starter', 'PSOK': 'Promo', 'MVOW': 'Minigame', 'TRK': 'Expansion', 'HA6': 'Box', 'PBLB': 'Promo', 'M15': 'Core', 'MSTX': 'Minigame', 'G09': 'Promo', 'WONE': 'Token', 'C18': 'Commander', 'AMH1': 'Memorabilia', 'PS11': 'Box', 'DDM': 'Duel Deck', 'F12': 'Promo', '3ED': 'Core', 'P2HG': 'Promo', 'L17': 'Token', 'AFDN': 'Memorabilia', 'OM1': 'Expansion', 'WC98': 'Memorabilia', 'PSS4': 'Promo', 'UDS': 'Expansion', 'PBRO': 'Promo', 'PPC1': 'Memorabilia', 'AFR': 'Expansion', 'PM19': 'Promo', 'J22': 'Draft Innovation', 'L16': 'Token', 'PTK': 'Starter', 'YBRO': 'Alchemy', 'PIO': 'Masters', 'MOR': 'Expansion', 'V14': 'From the Vault', 'PRW2': 'Promo', 'P30M': 'Promo', 'ABRO': 'Memorabilia', 'ACLB': 'Memorabilia', 'PM20': 'Promo', 'MMA': 'Masters', 'PEWK': 'Promo', 'J18': 'Promo', 'PRED': 'Promo', 'FONE': 'Memorabilia', 'PSAL': 'Box', 'PUSG': 'Promo', 'PONS': 'Promo', 'PRM': 'Promo', 'OVOC': 'Memorabilia', 'H2R': 'Draft Innovation', 'SOI': 'Expansion', 'PCMR': 'Promo', 'DGM': 'Expansion', 'F09': 'Promo', 'AAFR': 'Memorabilia', 'ECC': 'Commander', 'PMPS10': 'Promo', 'LGN': 'Expansion', 'PAER': 'Promo', 'OTP': 'Masterpiece', 'CMR': 'Draft Innovation', 'PW11': 'Promo', 'C20': 'Commander', 'EXO': 'Expansion', 'AWOE': 'Memorabilia', 'W17': 'Starter', 'MB2': 'Masters', 'PAL00': 'Promo', 'C16': 'Commander', 'EMA': 'Masters', 'PSS5': 'Promo', 'EMN': 'Expansion', 'MSH': 'Expansion', 'RNA': 'Expansion', 'LCC': 'Commander', 'PROE': 'Promo', 'PH22': 'Funny', 'JOU': 'Expansion', 'DMU': 'Expansion', 'F15': 'Promo', 'NEM': 'Expansion', 'PF24': 'Promo', 'POTJ': 'Promo', 'USG': 'Expansion', 'WC02': 'Memorabilia', 'DDU': 'Duel Deck', 'ELD': 'Expansion', 'C13': 'Commander', 'MOM': 'Expansion', 'PW26': 'Promo', 'PRIX': 'Promo', 'PSSC': 'Memorabilia', 'CC1': 'Arsenal', 'EOE': 'Expansion', 'F05': 'Promo', 'PH23': 'Funny', 'PMPS': 'Promo', 'OTC': 'Commander', 'SLZ': 'Box', 'PFDN': 'Promo', 'Q01': 'Box', 'WC01': 'Memorabilia', 'MID': 'Expansion', 'BRO': 'Expansion', 'DDI': 'Duel Deck', 'PLGM': 'Promo', 'MAT': 'Expansion', 'PANA': 'Promo', 'DDO': 'Duel Deck', 'OLEP': 'Memorabilia', 'J25': 'Draft Innovation', 'REN': 'Masters', 'CHK': 'Expansion', 'DDQ': 'Duel Deck', 'AFIN': 'Memorabilia', 'SS2': 'Spellbook', 'TSR': 'Masters', 'PKHM': 'Promo', 'MNEO': 'Minigame', 'MAR': 'Masterpiece', 'BFZ': 'Expansion', 'WWK': 'Expansion', 'MDC': 'Commander', 'FMSC': 'Memorabilia', 'PC2': 'Planechase', 'MAFR': 'Minigame', 'TLA': 'Expansion', 'GRN': 'Expansion', 'PCNS': 'Promo', 'PZEN': 'Promo', 'MIR': 'Expansion', 'FJ25': 'Memorabilia', 'PLG22': 'Promo', 'BOK': 'Expansion', 'WC00': 'Memorabilia', 'PGTC': 'Promo', 'PSOM': 'Promo', 'TDM': 'Expansion', 'YMKM': 'Alchemy', 'OAFR': 'Memorabilia', 'LTC': 'Commander', 'DRC': 'Commander', 'PS16': 'Promo', 'AER': 'Expansion', 'OGW': 'Expansion', 'PCMP': 'Promo', 'TRC': 'Commander', 'ZNR': 'Expansion', 'FRF': 'Expansion', 'G08': 'Promo', 'F18': 'Promo', 'WDMU': 'Token', 'P11': 'Promo', 'INR': 'Masters', 'PMOR': 'Promo', 'UNK': 'Funny', 'HA2': 'Box', 'WOC': 'Commander', 'OMIC': 'Memorabilia', 'CLANDS': 'Custom', 'CUST': 'Custom', 'DCE': 'CUSTOM', 'KHCUST': 'Custom', 'CTOK': 'Custom', 'TMDD': 'Token', 'TNAU': 'Token'}

def convert(source, target, log=print, verbose=False, source_url=None):
    import ijson
    with open(source,"rb") as meta_file:
        meta=next(ijson.items(meta_file,"meta"),{})
    def node(parent, key, value):
        if value is not None and value != '': E.SubElement(parent,key).text=str(value)
    def colors(values): return ''.join(c for c in 'WUBRG' if c in values)
    def mana(c): return c.get('manaCost','').replace('{','').replace('}','')
    def name(c): return c.get('faceName') or c['name'] if c.get('layout') in ('transform','modal_dfc','meld','double_faced_token','reversible_card','flip') else c['name']
    def build(c, parts):
        n=name(c); layout=c.get('layout','normal'); e=E.Element('card'); node(e,'name',n)
        node(e,'text','\n\n---\n\n'.join(x.get('text','') for x in parts)); p=E.SubElement(e,'prop')
        types=list(dict.fromkeys(t for x in parts for t in x.get('types',[])))
        main=next((t for t in ('Creature','Planeswalker','Battle','Land','Artifact','Enchantment','Instant','Sorcery') if t in types),types[0] if types else '')
        for k,v in {'layout':layout,'side':'back' if c.get('side') in ('b','c') and len(parts)==1 else 'front','type':' // '.join(dict.fromkeys(x.get('type','') for x in parts)), 'maintype':main,'manacost':' // '.join(mana(x) for x in parts),'cmc':c.get('faceManaValue',c.get('manaValue',0)) if len(parts)==1 else c.get('manaValue',0),'colors':colors([t for x in parts for t in x.get('colors',[])]),'coloridentity':colors(c.get('colorIdentity',[])),'pt':str(c['power'])+'/'+str(c['toughness']) if 'power' in c and 'toughness' in c else '', 'loyalty':c.get('loyalty'),'defense':c.get('defense')}.items(): node(p,k,v)
        for k,v in c.get('legalities',{}).items():
            if re.fullmatch('[a-z0-9-]+',k) and v.lower() in ('legal','restricted','banned'): node(p,'format-'+k,v.lower())
        if layout in ('transform','modal_dfc','flip','meld'):
            for other in c['name'].split(' // '):
                if other!=n: node(e,'related',other)
        node(e,'tablerow',0 if main=='Land' else 2 if main=='Creature' else 3 if main in ('Instant','Sorcery') else 1)
        return e
    with tempfile.TemporaryDirectory(dir=Path(target).parent) as tmp:
        db=sqlite3.connect(str(Path(tmp)/'cards.db'))
        try:
            db.executescript('CREATE TABLE cards(name TEXT PRIMARY KEY, xml TEXT, date TEXT); CREATE TABLE prints(name TEXT, code TEXT, xml TEXT, UNIQUE(name,code,xml));')
            sets=E.Element('sets'); count=0
            with open(source,'rb') as f:
                for code,s in ijson.kvitems(f,'data',use_float=True):
                    if not isinstance(s,dict) or not isinstance(s.get('cards'),list): raise ValueError('Invalid MTGJSON set')
                    code=s.get('code',code); date=s.get('releaseDate',''); se=E.SubElement(sets,'set')
                    for k,v in [('name',code),('longname',s.get('name',code)),('settype',SET_TYPES.get(code,s.get('type','').replace('_',' ').title())),('releasedate',date),('priority',SET_PRIORITIES.get(code, {'core':10,'expansion':10,'commander':20,'draft_innovation':20,'duel_deck':20,'starter':20,'funny':40,'alchemy':40}.get(s.get('type'),30)))]: node(se,k,v)
                    groups={}
                    for c in s['cards']:
                        if c.get('language','English')!='English' or not c.get('name'): continue
                        layout=c.get('layout','normal'); ids=c.get('identifiers',{}); sid=ids.get('scryfallId','')
                        key=(name(c),sid or c.get('number','')) if layout in ('split','adventure','aftermath','room') else (name(c),c.get('uuid',c.get('number','')))
                        groups.setdefault(key,[]).append(c)
                    for (n,_),parts in groups.items():
                        parts.sort(key=lambda x:x.get('side','a')); c=parts[0]; e=build(c,parts); n=name(c)
                        db.execute('INSERT INTO cards VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET xml=excluded.xml,date=excluded.date WHERE excluded.date>=cards.date',(n,E.tostring(e,encoding='unicode'),date))
                        ids=c.get('identifiers',{}); attrs={k:str(v) for k,v in [('uuid',ids.get('scryfallId')),('muid',ids.get('multiverseId')),('num',c.get('number')),('rarity',c.get('rarity')),('artist',c.get('artist')),('flavorName',c.get('flavorName'))] if v is not None and v!=''}
                        pe=E.Element('set',attrs);pe.text=code
                        db.execute('INSERT OR IGNORE INTO prints VALUES(?,?,?)',(n,code,E.tostring(pe,encoding='unicode')))
                    count+=1; db.commit()
                    if verbose: log(f'Converted set {code} ({count})')
                    elif count % 100 == 0: log(f'Converted {count:,} sets...')
            log(f'MTGJSON conversion: {count:,} sets processed')
            if not count or not db.execute('SELECT count(*) FROM cards').fetchone()[0]: raise ValueError('No MTGJSON cards found')
            with open(target,'wb') as out:
                out.write(b'<?xml version="1.0" encoding="utf-8"?>\n<cockatrice_carddatabase version="4">\n'); info=E.Element('info');node(info,'author','CUI experimental converter');node(info,'createdAt',meta.get('date'));node(info,'sourceUrl',source_url or '');node(info,'sourceVersion',meta.get('version'));out.write(E.tostring(info,encoding='utf-8'));out.write(FORMAT_XML.encode('utf-8'));out.write(E.tostring(sets,encoding='utf-8'));out.write(b'<cards>\n')
                for n,x in db.execute('SELECT name,xml FROM cards ORDER BY name'):
                    e=E.fromstring(x); pos=next((i for i,v in enumerate(e) if v.tag not in ('name','text','prop')),len(e))
                    for (px,) in db.execute('SELECT xml FROM prints WHERE name=? ORDER BY code,xml',(n,)):
                        e.insert(pos,E.fromstring(px));pos+=1
                    out.write(E.tostring(e,encoding='utf-8')+b'\n')
                out.write(b'</cards></cockatrice_carddatabase>')
        finally: db.close()


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--quick',action='store_true'); args=parser.parse_args()
    try: cfg=json.loads(CONFIG.read_text(encoding='utf-8'))
    except (OSError,ValueError): cfg={}
    root=tk.Tk(); root.title('Cockatrice Universal Importer 1.0.0-rc5'); root.geometry('900x740'); root.minsize(720,560)
    frame=ttk.Frame(root,padding=18); frame.pack(fill='both',expand=True); frame.columnconfigure(1,weight=1)
    provider=tk.StringVar(value=cfg.get('provider','Official Cockatrice')); urls=PRESETS.get(provider.get(),PRESETS['Custom']); cards=tk.StringVar(value=cfg.get('cards',urls[0])); tokens=tk.StringVar(value=cfg.get('tokens',urls[1])); dirs=candidates(); folder=tk.StringVar(value=cfg.get('folder') if cfg.get('folder') and Path(cfg['folder']).is_dir() else (dirs[0] if dirs else str(default_folder()))); usecards=tk.BooleanVar(value=cfg.get('usecards',True)); usetokens=tk.BooleanVar(value=cfg.get('usetokens',True)); remember=tk.BooleanVar(value=True); oracle=tk.StringVar(value=cfg.get('oracle',ORACLE)); useoracle=tk.BooleanVar(value=cfg.get('useoracle',True))
    style=ttk.Style(root); style.theme_use('clam')
    theme=tk.StringVar(value=cfg.get('theme','Dark'))
    header=ttk.Frame(frame); header.grid(row=0,column=0,columnspan=3,sticky='ew',pady=(0,18)); header.columnconfigure(0,weight=1)
    ttk.Label(header,text='Cockatrice Universal Importer',font=('TkDefaultFont',21,'bold')).grid(row=0,column=0,sticky='w')
    ttk.Label(header,text='Database manager  •  1.0.0 RC5',style='Muted.TLabel').grid(row=1,column=0,sticky='w')
    themebox=ttk.Combobox(header,textvariable=theme,values=['Dark','Light'],state='readonly',width=9); themebox.grid(row=0,column=1,rowspan=2)
    ttk.Label(frame,text='DATABASE PROVIDER',style='Muted.TLabel').grid(row=1,column=0,columnspan=3,sticky='w')
    providers=ttk.Frame(frame); providers.grid(row=2,column=0,columnspan=3,sticky='ew',pady=(5,12))
    def choose_provider():
        cards.set(PRESETS[provider.get()][0]); tokens.set(PRESETS[provider.get()][1])
    for i,name in enumerate(PRESETS):
        providers.columnconfigure(i,weight=1); ttk.Radiobutton(providers,text=name,variable=provider,value=name,command=choose_provider,style='Provider.TRadiobutton').grid(row=0,column=i,sticky='ew',padx=3)
    ttk.Label(frame,text='DATABASE SOURCES',style='Muted.TLabel').grid(row=3,column=0,columnspan=3,sticky='w')
    sourcepanel=ttk.Frame(frame); sourcepanel.grid(row=4,column=0,columnspan=3,sticky='ew',pady=(4,12)); sourcepanel.columnconfigure(1,weight=1)
    for row,label,var,flag in [(0,'Cards',cards,usecards),(1,'Tokens',tokens,usetokens),(2,'Oracle Tags',oracle,useoracle)]:
        ttk.Checkbutton(sourcepanel,text=label,variable=flag).grid(row=row,column=0,sticky='w',padx=(0,12))
        ttk.Entry(sourcepanel,textvariable=var).grid(row=row,column=1,sticky='ew',pady=4)
        ttk.Button(sourcepanel,text='Local file',command=lambda v=var:(lambda p:v.set(p) if p else None)(filedialog.askopenfilename())).grid(row=row,column=2,padx=(8,0))
    ttk.Label(frame,text='Data folder').grid(row=5,column=0,sticky='nw')
    pathframe=ttk.Frame(frame); pathframe.grid(row=5,column=1,columnspan=2,sticky='ew'); pathframe.columnconfigure(0,weight=1)
    foldercombo=ttk.Combobox(pathframe,textvariable=folder,values=dirs); foldercombo.grid(row=0,column=0,columnspan=3,sticky='ew')
    pathstatus=tk.StringVar()
    def check_path(*args):
        p=Path(folder.get()).expanduser()
        pathstatus.set('Database detected' if folder.get().strip() and (p/'cards.xml').is_file() else 'Existing folder — no cards.xml' if folder.get().strip() and p.is_dir() else 'Folder not found — select or create a folder')
    def detect():
        found=candidates(); foldercombo.configure(values=found)
        if not found: messagebox.showinfo('Auto Detect','No known Cockatrice data folder found. Use Browse or Reset Default.'); return
        if len(found)==1: folder.set(found[0]); return
        folder.set(folder.get() if folder.get() in found else found[0]); messagebox.showinfo('Auto Detect',f'{len(found)} folders found. Choose your installation from the data folder dropdown.')
    def reset_path(): folder.set(str(default_folder()))
    browsebtn=ttk.Button(pathframe,text='Browse',command=lambda:(lambda p:folder.set(p) if p else None)(filedialog.askdirectory())); browsebtn.grid(row=1,column=0,sticky='w')
    detectbtn=ttk.Button(pathframe,text='Auto Detect',command=detect); detectbtn.grid(row=1,column=1)
    resetbtn=ttk.Button(pathframe,text='Reset Default',command=reset_path); resetbtn.grid(row=1,column=2)
    ttk.Label(pathframe,textvariable=pathstatus).grid(row=2,column=0,columnspan=3,sticky='w'); folder.trace_add('write',check_path); check_path()
    ttk.Checkbutton(frame,text='Save as my default for next launch',variable=remember).grid(row=6,column=1,sticky='w',pady=8)
    parents=tk.BooleanVar(value=cfg.get("parents",True))
    meter=ttk.Progressbar(frame,mode='determinate',maximum=100);meter.grid(row=9,column=0,columnspan=3,sticky='ew')
    detail=tk.StringVar(value='Ready');ttk.Label(frame,textvariable=detail).grid(row=10,column=0,columnspan=3,sticky='w')
    logframe=ttk.Frame(frame); logframe.grid(row=8,column=0,columnspan=3,sticky='nsew',pady=8); logframe.columnconfigure(0,weight=1); logframe.rowconfigure(1,weight=1)
    showlog=tk.BooleanVar(value=True)
    def toggle_log():
        if showlog.get(): status.grid(); scroll.grid(); frame.rowconfigure(8,weight=1)
        else: status.grid_remove(); scroll.grid_remove(); frame.rowconfigure(8,weight=0)
    ttk.Checkbutton(logframe,text='Activity log',variable=showlog,command=toggle_log).grid(row=0,column=0,sticky='w')
    status=tk.Text(logframe,height=7,wrap='word',state='disabled',relief='flat',padx=12,pady=10); status.grid(row=1,column=0,sticky='nsew'); scroll=ttk.Scrollbar(logframe,command=status.yview); scroll.grid(row=1,column=1,sticky='ns'); status.configure(yscrollcommand=scroll.set); frame.rowconfigure(8,weight=1)
    def apply_theme(*_):
        dark=theme.get()=='Dark'; bg='#111827' if dark else '#f1f5f9'; panel='#1e293b' if dark else '#ffffff'; fg='#e5edf8' if dark else '#172033'; muted='#a3b5cb' if dark else '#52647a'; accent='#2563eb'
        root.configure(bg=bg); style.configure('.',background=bg,foreground=fg,font=('TkDefaultFont',10)); style.configure('Muted.TLabel',foreground=muted); style.configure('TButton',background=panel,foreground=fg,padding=8); style.map('TButton',background=[('active',accent)],foreground=[('active','#ffffff'),('disabled',muted)]); style.configure('Accent.TButton',background=accent,foreground='#ffffff',padding=10); style.configure('Provider.TRadiobutton',background=panel,padding=10); style.configure('TEntry',fieldbackground=panel,foreground=fg,insertcolor=fg); style.configure('TCombobox',fieldbackground=panel,background=panel,foreground=fg); style.map('TCombobox',fieldbackground=[('readonly',panel)],foreground=[('readonly',fg)]); style.configure('Horizontal.TProgressbar',background=accent,troughcolor=panel,bordercolor=panel,lightcolor=accent,darkcolor=accent); status.configure(bg=panel,fg=fg,insertbackground=fg)
    theme.trace_add('write',apply_theme); apply_theme()
    q=queue.Queue(); busy=False; last_audit={}
    verbose=tk.BooleanVar(value=cfg.get('verbose',False))
    ttk.Checkbutton(frame,text='Detailed logging',variable=verbose).grid(row=7,column=0,sticky='w')
    def export_audit():
        if not last_audit: return
        path=filedialog.asksaveasfilename(defaultextension='.json',initialfile='Cockatrice-Oracle-Audit.json',filetypes=[('JSON report','*.json')])
        if path:
            try: Path(path).write_text(json.dumps(last_audit,ensure_ascii=False,indent=2),encoding='utf-8')
            except OSError as e: messagebox.showerror('Export failed',str(e))
    exportbtn=ttk.Button(frame,text='Export Audit Report',command=export_audit,state='disabled'); exportbtn.grid(row=7,column=2,sticky='ew')
    def start(quick=False):
        nonlocal busy
        if busy:return
        if quick:
            try:
                saved=json.loads(CONFIG.read_text(encoding='utf-8')); parents.set(saved.get("parents",True))
                for key,var in [('provider',provider),('cards',cards),('tokens',tokens),('folder',folder),('usecards',usecards),('usetokens',usetokens),('oracle',oracle),('useoracle',useoracle)]: var.set(saved.get(key,ORACLE if key=='oracle' else True) if key in ('oracle','useoracle') else saved[key])
            except (OSError,ValueError,KeyError): detail.set('Save a default before using Quick Update');return
        sources={k:v.get().strip() for k,v,f in [('cards',cards,usecards),('tokens',tokens,usetokens),('oracle',oracle,useoracle)] if f.get()}
        if not sources or not all(sources.values()) or not folder.get().strip(): messagebox.showerror('Missing settings','Select a folder and supply each enabled database URL.');return
        if not messagebox.askokcancel('Confirm import',f'Close Cockatrice before continuing. Replace selected databases in:\n{folder.get()}?'):return
        try:
            destpath=Path(folder.get()).expanduser()
            if not destpath.exists():
                if not messagebox.askyesno('Create folder',f'Create data folder?\n{destpath}'): return
                destpath.mkdir(parents=True,exist_ok=True)
            if not destpath.is_dir(): raise ValueError('Data path is not a directory')
        except (OSError,ValueError) as e: messagebox.showerror('Invalid folder',str(e)); return
        if remember.get():
            CONFIG.parent.mkdir(parents=True,exist_ok=True); CONFIG.write_text(json.dumps(dict(provider=provider.get(),cards=cards.get(),tokens=tokens.get(),folder=folder.get(),usecards=usecards.get(),usetokens=usetokens.get(),oracle=oracle.get(),useoracle=useoracle.get(),parents=parents.get(),verbose=verbose.get(),theme=theme.get()),indent=2),encoding='utf-8')
        dest=folder.get(); include_parents=parents.get(); detailed=verbose.get(); busy=True; last_audit.clear(); exportbtn.config(state='disabled'); status.config(state='normal'); status.delete('1.0','end'); status.config(state='disabled'); lock(True); detail.set('Starting import...');meter['value']=0
        q.put(('log',f'Provider: {provider.get()}'))
        def work():
            try:
                audit={}; install(dest,sources,lambda s:q.put(('log',s)),lambda *a:q.put(('progress',a)),include_parents,audit,detailed);q.put(('audit',audit));q.put(('done','Import complete'))
            except Exception as e:q.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll():
        nonlocal busy
        while not q.empty():
            kind,msg=q.get()
            if kind=='audit':
                last_audit.update(msg); continue
            if kind=='progress':
                name,n,total,elapsed=msg
                if not n: meter.config(mode='indeterminate');meter.start(15);detail.set(f'{name}: processing...');continue
                meter.stop();meter.config(mode='determinate');meter['value']=100*n/total if total else 0
                speed=n/max(elapsed,0.001);eta=f'{max(0,total-n)/speed:.0f}s' if total else 'unknown'
                detail.set(f'{name}: {f"{100*n/total:.1f}% | " if total else ""}{n/1048576:.1f} MiB | {speed/1048576:.1f} MiB/s | elapsed {elapsed:.0f}s | remaining {eta}');continue
            status.config(state='normal');status.insert('end',('ERROR: ' if kind=='error' else '')+msg+'\n');status.see('end');status.config(state='disabled')
            if kind!='log':
                busy=False;lock(False);exportbtn.config(state='normal' if last_audit else 'disabled');meter.stop();meter.config(mode='determinate');meter['value']=100 if kind=='done' else 0;detail.set(msg)
        root.after(100,poll)
    button=ttk.Button(frame,text='Download & Install',command=start,style='Accent.TButton');button.grid(row=7,column=1,sticky='ew',pady=6)
    def lock(active):
        for w in (button,quickbtn,restorebtn,openbtn,foldercombo,browsebtn,detectbtn,resetbtn): w.config(state='disabled' if active else 'normal')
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
    actions=ttk.Frame(frame);actions.grid(row=11,column=0,columnspan=3,sticky='ew',pady=8)
    quickbtn=ttk.Button(actions,text='Quick Update',command=lambda:start(True));quickbtn.pack(side='left',expand=True,fill='x')
    restorebtn=ttk.Button(actions,text='Restore Backup',command=restore_click);restorebtn.pack(side='left',expand=True,fill='x')
    openbtn=ttk.Button(actions,text='Open Cockatrice',command=open_cockatrice);openbtn.pack(side='left',expand=True,fill='x')
    root.protocol('WM_DELETE_WINDOW',lambda:messagebox.showwarning('Import running','Wait until the import finishes.') if busy else root.destroy());root.after(100,poll)
    if args.quick:root.after(300,lambda:start(True))
    root.mainloop()
if __name__=='__main__':main()
