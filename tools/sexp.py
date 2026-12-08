"""Tiny S-expression parser/serializer for KiCad files."""
import re
_tok = re.compile(r'\s*(?:(\()|(\))|("(?:[^"\\]|\\.)*")|([^\s()"]+))')
class Sym(str):
    """Unquoted atom."""
    pass
def parse(text):
    stack=[[]]; pos=0; n=len(text)
    while pos<n:
        m=_tok.match(text,pos)
        if not m:
            if text[pos:].strip()=="" : break
            raise ValueError("parse error at %d: %r"%(pos,text[pos:pos+40]))
        pos=m.end()
        if m.group(1): stack.append([])
        elif m.group(2):
            lst=stack.pop(); stack[-1].append(lst)
        elif m.group(3) is not None:
            s=m.group(3)[1:-1]
            s=s.replace('\\"','"').replace('\\\\','\\')
            stack[-1].append(s)  # quoted -> plain str
        else:
            stack[-1].append(Sym(m.group(4)))
    return stack[0]
def q(s):
    return '"'+str(s).replace('\\','\\\\').replace('"','\\"').replace('\n','\\n')+'"'
def dump(e, indent=0):
    t="\t"*indent
    if isinstance(e,list):
        if not e: return t+"()"
        simple=all(not isinstance(x,list) for x in e)
        head=fmt_atom(e[0])
        if simple:
            return t+"("+" ".join(fmt_atom(x) for x in e)+")"
        out=t+"("+head
        rest=e[1:]
        # keep leading atoms on same line
        i=0
        while i<len(rest) and not isinstance(rest[i],list):
            out+=" "+fmt_atom(rest[i]); i+=1
        for x in rest[i:]:
            if isinstance(x,list): out+="\n"+dump(x,indent+1)
            else: out+="\n"+t+"\t"+fmt_atom(x)
        out+="\n"+t+")"
        return out
    return t+fmt_atom(e)
def fmt_atom(x):
    if isinstance(x,Sym): return str(x)
    if isinstance(x,bool): return "yes" if x else "no"
    if isinstance(x,(int,)): return str(x)
    if isinstance(x,float):
        s=("%.4f"%x).rstrip("0").rstrip(".")
        return s if s not in ("-0","") else "0"
    return q(x)
def find(e, key):
    for x in e:
        if isinstance(x,list) and x and x[0]==key: return x
    return None
def findall(e, key):
    return [x for x in e if isinstance(x,list) and x and x[0]==key]
