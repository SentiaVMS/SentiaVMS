# Converte file .media (container proprietario: header 24B <type,len,ts_ms,..>; 0/1=HEVC, 3=G.711 mu-law 8kHz) in MP4
# Uso: media2mp4.py uscita.mp4 file1.media [file2.media ...]
import sys,struct,subprocess,os,tempfile
if len(sys.argv)<3: raise SystemExit('uso: media2mp4.py uscita.mp4 file.media [...]')
out=sys.argv[1]; files=sys.argv[2:]
# cartella temporanea tolta alla fine: dentro c'e' tutto il video e l'audio grezzi
with tempfile.TemporaryDirectory() as tmp:
    vh=os.path.join(tmp,'v.hevc'); au=os.path.join(tmp,'a.ul')
    vts=[];ats=[]
    with open(vh,'wb') as V, open(au,'wb') as A:
        for f in files:
            with open(f,'rb') as F:   # un record alla volta: niente file intero in memoria
                while True:
                    h=F.read(24)
                    if len(h)<24: break
                    t,l,ts,_,_=struct.unpack('<IIQII',h); p=F.read(l)
                    if t in(0,1): V.write(p); vts.append(ts)
                    elif t==3: A.write(p); ats.append(ts)
                    if len(p)<l: break
    if len(vts)<2 or vts[-1]<=vts[0]: raise SystemExit('nessun video utilizzabile nei file')
    fps=(len(vts)-1)/((vts[-1]-vts[0])/1000)
    off=(ats[0]-vts[0])/1000 if ats else 0
    print(f'{len(vts)} frame, {fps:.3f} fps, {(vts[-1]-vts[0])/1000:.1f}s, '+(f'audio offset {off:.3f}s' if ats else 'senza audio'))
    cmd=['ffmpeg','-y','-loglevel','error','-r',f'{fps:.4f}','-f','hevc','-i',vh]
    if ats: cmd+=['-itsoffset',f'{off:.3f}','-f','mulaw','-ar','8000','-ac','1','-i',au]
    cmd+=['-map','0:v']+(['-map','1:a'] if ats else [])+['-c:v','copy','-tag:v','hvc1']
    if ats: cmd+=['-c:a','aac','-b:a','64k']
    cmd+=['-movflags','+faststart',out]
    subprocess.run(cmd,check=True); print('OK',out)
