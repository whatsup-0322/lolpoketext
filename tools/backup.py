"""Local release archive. Run from the project root, or --verify SNAPSHOT."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib, re, shutil, sqlite3, subprocess, sys

ROOT = Path(__file__).resolve().parents[1]


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(folder):
    return "".join(f"{digest(p)}  {p.relative_to(folder).as_posix()}\n"
                   for p in sorted(folder.rglob("*")) if p.is_file() and p != folder/"SHA256SUMS")


def verify(folder):
    if manifest(folder) != (folder/"SHA256SUMS").read_text(encoding="utf8"):
        raise ValueError("SHA-256 file list or content mismatch")
    for p in folder.rglob("*.zip"):
        with ZipFile(p) as z:
            if z.testzip() or any(n.endswith((".db",".db-wal",".db-shm")) for n in z.namelist()):
                raise ValueError(p)
    for p in folder.rglob("*.db"):
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            if db.execute("pragma integrity_check").fetchall()!=[("ok",)]:
                raise ValueError(p)
    print("Verified",folder,len(list(folder.rglob("*.zip"))),"ZIP",len(list(folder.rglob("*.db"))),"DB")


def backup():
    target=ROOT/"backups"/datetime.now().strftime("%Y-%m-%d_%H%M%S")
    folder=target.with_suffix(".partial")
    dev=folder/"development"
    dev.mkdir(parents=True)
    def copy(p,dest):
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,dest)
        if digest(p)!=digest(dest):
            raise IOError(p)
    def pack(dest,files):
        dest.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(dest,"w",ZIP_DEFLATED) as z:
            for p in sorted(set(files)):
                if p.is_file():
                    z.write(p,p.relative_to(ROOT).as_posix())
    def write(p,text):
        p.write_text(text+"\n",encoding="utf8")
    for p in [ROOT/"CHANGELOG.md",ROOT/"docs/backup.md"]:
        copy(p,folder/p.name)
    version=re.search(r"filevers=\((\d+),(\d+),(\d+),",(ROOT/"version.txt").read_text(encoding="utf8"))
    current="v"+".".join(version.groups())
    versions=folder/"versions"
    for p in (ROOT/"dist").glob("loltext-*.zip"):
        m=re.fullmatch(r"loltext-(windows|source)-(\d+\.\d+\.\d+(?:-test)?)\.zip",p.name)
        if m:
            copy(p,versions/("v"+m[2])/p.name)
        elif not any(digest(p)==digest(x) for x in versions.rglob("*.zip")):
            copy(p,dev/p.name)
    source=[p for p in ROOT.iterdir() if p.suffix in (".py",".pyw",".spec",".bat",".svg",".ico") or p.name in (".gitignore","README.md","CHANGELOG.md","version.txt","requirements.txt")]
    source+=list((ROOT/"portraits").glob("*"))+[ROOT/"tools/backup.py"]
    pack(versions/current/"workspace-source.zip",source)
    pack(dev/"documentation.zip",list(ROOT.glob("*.md"))+list((ROOT/"docs").rglob("*")))
    b=ROOT/"build"
    scripts=list(b.glob("*.py"))+list(b.glob("*.pyw"))+list(b.glob("*.bat"))+[b/"orig_tracker.txt"]
    for name in ("diagnostic-runtime","pyke-r1"):
        scripts.extend(p for p in (b/name).glob("*") if p.suffix in (".py",".pyw",".bat",".txt",".spec"))
    pack(dev/"experiments.zip",scripts)
    for p in (b/"diagnostic-runtime").glob("*.zip"):
        copy(p,dev/p.name)
    git=b/"publish-v1.1.0"
    if (git/".git").exists():
        subprocess.run(["git","-C",git,"bundle","create",dev/"publication.bundle","--all"],check=True)
    index=["# lolpoketext · "+target.name,"","[更新日志](CHANGELOG.md) · [恢复说明](backup.md)","","## 版本文件",""]
    notes=(ROOT/"CHANGELOG.md").read_text(encoding="utf8").splitlines()
    for v in sorted(versions.iterdir(),reverse=True):
        note=next((line.split("|")[3].strip() for line in notes if line.startswith("| "+v.name+" |")),"待补充版本说明")
        files=sorted(v.iterdir())
        write(v/"README.md",f"# {v.name}\n\n{note}\n\n"+"\n".join(f"- [{f.name}]({f.name})" for f in files))
        index.append(f"- [{v.name}](versions/{v.name}/README.md) · {note}")
    index+=["","## 数据快照","","shared 为升级后的统一库，其余为历史原件。空白计数表示原库中无该表或视图。","","| 原位置与备份链接 | 全部对局 | 排位 | 点名 |","|---|---:|---:|---:|"]
    sys.path.insert(0,str(ROOT))
    from storage import default_db
    shared=default_db()
    dbs=[shared,ROOT/"match_data.db",*(ROOT/"dist").rglob("*.db"),*b.rglob("*.db")]
    for p in sorted(dbs):
        if not p.is_file(): continue
        rel="shared/match_data.db" if p==shared else p.relative_to(ROOT).as_posix()
        dest=folder/"private"/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as src,closing(sqlite3.connect(dest)) as out:
            src.backup(out)
            out.execute("pragma journal_mode=delete")
            tables={r[0] for r in out.execute("select name from sqlite_master")}
            counts=[str(out.execute("select count(*) from "+t).fetchone()[0]) if t in tables else "—" for t in ("matches","ranked_matches","pyke_choices")]
        index.append(f"| [{rel}](private/{rel}) | "+" | ".join(counts)+" |")
    index+=["","开发参考见 development。源码快照为备份当时的工作区状态，未标注为原始发布源码。"]
    write(folder/"INDEX.md","\n".join(index))
    (folder/"SHA256SUMS").write_text(manifest(folder),encoding="utf8")
    verify(folder)
    folder.rename(target)
    print(target)


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--verify":
        verify(Path(sys.argv[2]).resolve())
    elif len(sys.argv)==1:
        backup()
    else:
        raise SystemExit("usage: backup.py [--verify SNAPSHOT]")
