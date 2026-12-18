# Генерирует переопределения для тёмной темы из основного <style> index.html.
import re, colorsys, sys
import os
P=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'frontend', 'index.html')
s=open(P).read()
a=s.index('  <style>\n')+len('  <style>\n'); b=s.index('  </style>',a)
css=s[a:b]
css=re.sub(r'/\* dark:start \*/.*?/\* dark:end \*/\n?','',css,flags=re.S)
css_nc=re.sub(r'/\*.*?\*/','',css,flags=re.S)

def hex2rgb(h):
    h=h.lstrip('#')
    if len(h)==3: h=''.join(c*2 for c in h)
    return tuple(int(h[i:i+2],16)/255 for i in (0,2,4))
def rgb2hex(r,g,b): return '#%02x%02x%02x'%tuple(max(0,min(255,round(x*255))) for x in (r,g,b))
def lum(r,g,b): return 0.2126*r+0.7152*g+0.0722*b

def map_color(tok, prop):
    m=re.fullmatch(r'rgba?\(([^)]*)\)',tok)
    if m:
        parts=[x.strip() for x in m.group(1).replace('/',',').split(',')]
        r,g,bb=[float(x)/255 for x in parts[:3]]; al=float(parts[3]) if len(parts)>3 else 1
        L=lum(r,g,bb)
        if prop in ('box-shadow','text-shadow') or L<0.3:
            if prop in ('box-shadow','text-shadow'): return 'rgba(0,0,0,%.2f)'%min(.7,al*2.2)
            return 'rgba(0,0,0,%.2f)'%min(.8,al*1.6) if prop.startswith('background') else tok
        if L>0.8 and prop.startswith('background'): return 'rgba(30,26,46,%.2f)'%al
        return tok
    if tok.lower() in ('#fff','#ffffff','white'):
        return '#1e1a2c' if prop.startswith('background') or prop=='fill' else ('#3a3450' if prop.startswith('border') else tok)
    r,g,bb=hex2rgb(tok); h,l,sat=colorsys.rgb_to_hls(r,g,bb); L=lum(r,g,bb)
    if prop.startswith('background') or prop in ('fill',):
        if L>0.78:   # светлая подложка → тёмная, оттенок сохраняем
            return rgb2hex(*colorsys.hls_to_rgb(h, 0.15+(1-l)*0.55, min(sat,0.45)*0.9))
        if L>0.45 and sat<0.25: # серые середины (неактивные полоски)
            return rgb2hex(*colorsys.hls_to_rgb(h, 0.34, sat))
        return tok
    if prop=='color' or prop=='stroke':
        if L<0.45: return rgb2hex(*colorsys.hls_to_rgb(h, 0.8 if sat>0.2 else 0.86, min(1,sat*1.1)))
        if 0.6<L<0.9 and sat>0.3 and prop=='color': return tok
        return tok
    if prop.startswith('border') or prop.startswith('outline'):
        if L>0.7: return rgb2hex(*colorsys.hls_to_rgb(h, 0.28, min(sat,0.4)))
        return tok
    return tok

COLOR=re.compile(r'#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\)|\bwhite\b')
PROPS=('background','background-color','background-image','color','border','border-color','border-top','border-bottom','border-left','border-right','box-shadow','outline','fill','stroke','text-shadow','border-top-color','border-left-color')

out=[]
def prefix(sel):
    res=[]
    for x in sel.split(','):
        x=x.strip()
        if not x or x.startswith(':root') or x.startswith('@') : continue
        if x.startswith('html'): res.append(':where(html[data-theme="dark"])'+x[4:])
        else: res.append(':where(html[data-theme="dark"]) '+x)
    return ', '.join(res)

def walk(text, media=None):
    i=0
    while i<len(text):
        j=text.find('{',i)
        if j<0: break
        head=text[i:j].strip()
        # найти соответствующую закрывающую скобку
        d=0;k=j
        while k<len(text):
            if text[k]=='{': d+=1
            elif text[k]=='}':
                d-=1
                if d==0: break
            k+=1
        body=text[j+1:k]
        if head.startswith('@media') or head.startswith('@supports'):
            walk(body, head)
        elif head.startswith('@'): pass
        elif re.search(r'\.sw\b|::view-transition', head): pass
        else:
            decls=[]
            ink_bg=False
            for dcl in body.split(';'):
                if ':' not in dcl: continue
                p,v=dcl.split(':',1); p=p.strip(); v=v.strip()
                if p not in PROPS: continue
                if p.startswith('background') and re.search(r'var\(--ink\)',v) and 'gradient' not in v:
                    ink_bg=True; decls.append(p+': '+v.replace('var(--ink)','var(--solid)')); continue
                if p.startswith('border') and 'var(--ink)' in v:
                    decls.append(p+': '+v.replace('var(--ink)','var(--solid-b)')); continue
                nv=COLOR.sub(lambda m: map_color(m.group(0), p), v)
                if nv!=v: decls.append(p+': '+nv)
            if ink_bg and not any(x.startswith('color:') for x in decls):
                # текст на «чернильной» подложке остаётся белым
                if re.search(r'color:\s*var\(--(card|bg)\)',body): decls.append('color: #fff')
            sel=prefix(head)
            if decls and sel:
                rule=sel+' { '+'; '.join(decls)+'; }'
                out.append((media,rule))
        i=k+1
walk(css_nc)
lines=['    /* dark:start */','    /* тёмная тема: сгенерировано из правил выше (gendark.py), правьте исходные правила и перегенерируйте */']
for media,rule in out:
    lines.append('    '+(media+' { '+rule+' }' if media else rule))
lines.append('    /* dark:end */')
block='\n'.join(lines)+'\n'
css2=re.sub(r'    /\* dark:start \*/.*?/\* dark:end \*/\n','',s[a:b],flags=re.S)
s=s[:a]+css2+block+s[b:]
open(P,'w').write(s)
print(len(out),'rules')
