"""Asset identity suggestions. Never use a publication date as a vehicle year."""
import re
import unicodedata
from pathlib import Path

FIELDS=("manufacturer","modelName","variant","modelYear","name","model","author","license","description")
ALIASES={
    "manufacturer":("manufacturer","make","brand","vehiclemake"),
    "modelName":("modelname","vehiclemodel","model"),
    "variant":("variant","trim","modelvariant"),
    "modelYear":("modelyear","vehicleyear","productionyear"),
    "name":("displayname","vehiclename","fulldisplayname"),
    "model":("modelid","internalidentifier"),
    "description":("description",),"author":("author","creator"),"license":("license",)
}

def compact(value):
    return " ".join(value.split())

def full_name(d):
    make=compact(d.get("manufacturer",""))
    part=compact(d.get("modelName",""))
    trim=compact(d.get("variant",""))
    if trim and not (" "+part.lower()).endswith(" "+trim.lower()):
        part=compact(part+" "+trim)
    return compact(make+" "+part) if make and not (part+" ").lower().startswith(make.lower()+" ") else part

def valid_year(s):
    if s and not re.fullmatch(r"[1-9][0-9]{3}",s):
        raise ValueError("Enter a four-digit model year or leave it empty.")

def detect(doc,src):
    values={}
    provenance={}
    def add(k,v,source):
        if isinstance(v,(str,int)) and not isinstance(v,bool) and compact(str(v)) and k not in values:
            values[k]=compact(str(v))
            provenance[k]=source
    def extract(obj,origin):
        if not isinstance(obj,dict):return
        normalized={re.sub("[^a-z0-9]","",k.lower()):v for k,v in obj.items()}
        for field,aliases in ALIASES.items():
            for a in aliases:
                v=normalized.get(a)
                if field=="modelYear" and not re.fullmatch(r"[1-9][0-9]{3}",str(v)):continue
                if field=="model" and not re.fullmatch("[a-z][a-z0-9_]{1,47}",str(v or "")):continue
                add(field,v,"Imported / "+origin)
        for k in ("vehicle","metadata","customproperties","properties","identity"):
            if k in normalized:extract(normalized[k],origin+"."+k)
    asset=doc.get("asset",{})
    for tag,obj in [("asset",asset),("document",doc)]+[(tag+str(i),item) for tag in ("scenes","nodes") for i,item in enumerate(doc.get(tag,[]))]:
        extract(obj.get("extras"),tag+".extras")
        for key,data in obj.get("extensions",{}).items():
            if "vehicle" in key.lower() or "metadata" in key.lower():extract(data,tag+"."+key)
    description=values.get("description","")
    for line in re.split(r"[\n;,]|(?=\b(?:manufacturer|make|model year|model|trim|variant)\s*[:=])",description,flags=re.I):
        match=re.fullmatch(r"\s*(manufacturer|make|model year|model|trim|variant)\s*[:=]\s*([^:;]{1,80})",line,re.I)
        if match:extract({match[1]:match[2]},"description")
    extra=asset.get("extras",{})
    extra=extra if isinstance(extra,dict) else {}
    title=extra.get("title")
    if not isinstance(title,str) or not title.strip():
        title=next((v.get("name") for v in doc.get("scenes",[]) if isinstance(v.get("name"),str) and len(v["name"].split())>1),None)
    label=values.get("name") or title or Path(src).stem
    label=compact(re.sub(r"[_]+"," ",label))
    label=re.sub(r"^(?:free|download|3d model)\s+","",label,flags=re.I)
    reason="Inferred / "+("source title" if title else "filename")
    if not values.get("modelName"):
        make=values.get("manufacturer")
        if not make and len(label.split())>=2 and not label.split()[0].isdigit():
            make=label.split()[0]
            add("manufacturer",make.capitalize() if make.islower() else make,reason)
        if make and label.casefold().startswith(make.casefold()+" "):label=label[len(make):].strip()
        add("modelName",label.capitalize() if label.islower() else label,reason)
    add("name",full_name(values),"Inferred / vehicle fields")
    ascii_name=unicodedata.normalize("NFKD",values.get("name","")).encode("ascii","ignore").decode()
    slug=re.sub("[^a-z0-9]+","_",ascii_name.lower()).strip("_")
    if slug and not slug[0].isalpha():slug="vehicle_"+slug
    add("model",slug[:48],"Inferred / display name")
    return values,provenance

def migrate(p):
    for k in ("modelYear","variant","modelName"):p.setdefault(k,"")
    if not p["modelName"]:
        label=p["name"]
        prefix=p["manufacturer"].strip()+" "
        p["modelName"]=label[len(prefix):] if label.casefold().startswith(prefix.casefold()) else label
    p.setdefault("identityOrigins",{})

