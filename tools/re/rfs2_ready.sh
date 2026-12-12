#!/bin/bash
# rfs2 dump 完成后的一键处理：校验 → 列目录 → 导出 /usr/pvc/bin 与 /lib/modules 清单
set -e
cd "$(dirname "$0")/../.."
echo "=== ① 校验镜像 ==="
python3 - <<'PY'
import struct
img=open('research/artifacts/ram/rfs2.image','rb').read()
F=struct.unpack_from('<IIIIIHHHHHHQQQQQQQQ', img, 0)
print(f"  大小 {len(img)} B  bytes_used {F[12]} B  {'✅ 相等' if len(img)==F[12] else '❌ 不等，dump 未完成'}")
print(f"  magic {img[:4]!r}  inodes {F[1]}  frags {F[4]}")
PY
echo "=== ② 列目录 ==="
python3 tools/re/rfs2_image.py list > research/artifacts/rfs2_listing.txt 2>/dev/null && wc -l < research/artifacts/rfs2_listing.txt
echo "=== ③ 导出 /usr/pvc/bin ==="
mkdir -p research/artifacts/rfs2/bin
python3 - <<'PY'
from PySquashfsImage import SquashFsImage
img=SquashFsImage.from_file('research/artifacts/ram/rfs2.image')
n=0
for f in img:
    if f.is_dir: continue
    if f.path.startswith('/usr/pvc/bin/') or f.path.startswith('/usr/pvc/sbin/'):
        dest='research/artifacts/rfs2/bin/'+f.path.split('/')[-1]
        open(dest,'wb').write(f.read_bytes()); n+=1
print(f"  导出 {n} 个程序 → research/artifacts/rfs2/bin/")
PY
ls -lS research/artifacts/rfs2/bin | head -12
