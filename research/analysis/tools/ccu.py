import re, struct
SRC='vendor/local/lumix-s1m2-research/analysis/sources/kernel_selected/linux-4.19.124/drivers/clk/clk-milbeaut.c'
d=open('research/artifacts/periph/clock_ctrl_0d152000.bin','rb').read()
# parse gate table: {"name", parent, flags, M20V_CLKSTOP(n), ID, shift}
gates=[]
for m in re.finditer(r'\{"([\w]+)",\s*(\w+),\s*([\w_ |]+),\s*M20V_CLKSTOP\((\d+)\),\s*([\w_]+|-1),\s*(\d+)\}', open(SRC).read()):
    gates.append(dict(name=m.group(1), reg=0xa0+(int(m.group(4))-1)*4, clk=m.group(5), bit=int(m.group(6))))
print(f"parsed {len(gates)} M20V gates")
for n in sorted({g['reg'] for g in gates}):
    v=struct.unpack_from('<I',d,n)[0]
    print(f"\nCLKSTOP({(n-0xa0)//4+1}) @+0x{n:03x} = 0x{v:08X}")
    for g in sorted([g for g in gates if g['reg']==n], key=lambda g:-g['bit']):
        st = 'STOPPED' if (v>>g['bit'])&1 else 'running'
        print(f"   bit{g['bit']:2d} {g['name']:16s} id={g['clk']:26s} {st}")
