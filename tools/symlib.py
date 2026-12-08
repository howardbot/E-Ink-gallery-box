import copy, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from sexp import parse, find, findall, Sym
SYMDIR="/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/"
_cache={}
def load_lib(lib):
    if lib not in _cache:
        with open(SYMDIR+lib+".kicad_sym") as f: _cache[lib]=parse(f.read())[0]
    return _cache[lib]
def get_symbol(lib, name):
    """Return flattened symbol definition (list) named 'lib:name'."""
    L=load_lib(lib)
    syms={s[1]:s for s in findall(L,"symbol")}
    s=copy.deepcopy(syms[name])
    ext=find(s,"extends")
    if ext:
        parent=get_symbol(lib, ext[1])
        # parent properties overridden by child properties
        props_child={p[1]:p for p in findall(s,"property")}
        newsym=[Sym("symbol"), name]
        for item in parent[2:]:
            if isinstance(item,list) and item[0]=="property" and item[1] in props_child:
                newsym.append(props_child.pop(item[1]))
            elif isinstance(item,list) and item[0]=="symbol":
                sub=copy.deepcopy(item); sub[1]=sub[1].replace(ext[1], name, 1); newsym.append(sub)
            else:
                newsym.append(copy.deepcopy(item))
        for p in props_child.values(): newsym.append(p)
        s=newsym
    return s
def pins(sym):
    """List of dicts: number, name, x, y, angle, length, type, unit"""
    out=[]
    for sub in findall(sym,"symbol"):
        nm=sub[1]; parts=nm.rsplit("_",2); unit=int(parts[-2]) if len(parts)>=3 and parts[-2].isdigit() else 0
        for p in findall(sub,"pin"):
            at=find(p,"at"); ln=find(p,"length"); name=find(p,"name"); num=find(p,"number")
            hidden = any(isinstance(x,list) and x and x[0]=="hide" and (len(x)<2 or x[1]=="yes") for x in p) or (Sym("hide") in p)
            out.append(dict(number=num[1], name=name[1], x=float(at[1]), y=float(at[2]), angle=float(at[3]) if len(at)>3 else 0.0, length=float(ln[1]), type=str(p[1]), shape=str(p[2]), unit=unit, hidden=hidden))
    return out
if __name__=="__main__":
    for arg in sys.argv[1:]:
        lib,name=arg.split(":")
        s=get_symbol(lib,name)
        props={p[1]:p[2] for p in findall(s,"property")}
        print("==",arg, "| fp:",props.get("Footprint",""), "| ref:",props.get("Reference"))
        for p in sorted(pins(s), key=lambda p:(p['unit'], (len(p['number']),p['number']))):
            print("   %-4s %-14s (%7.2f,%7.2f) ang %3d len %.2f %-12s unit %d%s"%(p['number'],p['name'],p['x'],p['y'],p['angle'],p['length'],p['type'],p['unit'], " HIDDEN" if p['hidden'] else ""))
