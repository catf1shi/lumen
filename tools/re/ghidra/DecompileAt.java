// Decompile functions at given addresses into C files.
//
// Usage (analyzeHeadless -postScript):
//   DecompileAt.java <outdir> <addr> [addr ...]
//   DecompileAt.java <outdir> @all          // every function in the program
//   DecompileAt.java <outdir> @range:0x1000-0x2000
//
// <outdir> == "-" prints to the script log instead of writing files.
// Each address is resolved to the function that contains it; if none exists
// the address is disassembled and a function is created there first.
//
// @category lumix
import java.io.File;
import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.List;

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.Listing;

public class DecompileAt extends GhidraScript {

    private DecompInterface ifc;

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 2) {
            println("usage: DecompileAt.java <outdir|-> <addr|@all|@range:lo-hi> [...]");
            return;
        }
        String outdir = args[0];
        File dir = null;
        if (!"-".equals(outdir)) {
            dir = new File(outdir);
            if (!dir.isDirectory() && !dir.mkdirs()) {
                println("cannot create " + outdir);
                return;
            }
        }

        ifc = new DecompInterface();
        ifc.toggleCCode(true);
        ifc.toggleSyntaxTree(true);
        ifc.setSimplificationStyle("decompile");
        if (!ifc.openProgram(currentProgram)) {
            println("decompiler open failed: " + ifc.getLastMessage());
            return;
        }

        for (int i = 1; i < args.length; i++) {
            String a = args[i];
            if ("@all".equals(a)) {
                decompileAll(dir);
            }
            else if (a.startsWith("@range:")) {
                String[] se = a.substring(7).split("-");
                Address lo = toAddr(Long.decode(se[0]));
                Address hi = toAddr(Long.decode(se[1]));
                decompileRange(dir, lo, hi);
            }
            else {
                Address addr = toAddr(Long.decode(a));
                decompileOne(dir, addr);
            }
        }
        ifc.dispose();
    }

    private void decompileRange(File dir, Address lo, Address hi) throws Exception {
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(lo, true);
        while (it.hasNext()) {
            Function f = it.next();
            if (f.getEntryPoint().compareTo(hi) > 0) {
                break;
            }
            emit(dir, f);
        }
    }

    private void decompileAll(File dir) throws Exception {
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
        while (it.hasNext()) {
            emit(dir, it.next());
        }
    }

    private void decompileOne(File dir, Address addr) throws Exception {
        Function f = getFunctionContaining(addr);
        if (f == null) {
            f = getFunctionAt(addr);
        }
        if (f == null) {
            Listing listing = currentProgram.getListing();
            Instruction insn = listing.getInstructionAt(addr);
            if (insn == null) {
                disassemble(addr);
                insn = listing.getInstructionAt(addr);
            }
            if (insn == null) {
                println("no instruction at " + addr);
                return;
            }
            f = createFunction(addr, null);
            if (f == null) {
                println("createFunction failed at " + addr);
                return;
            }
        }
        emit(dir, f);
    }

    private void emit(File dir, Function f) throws Exception {
        DecompileResults res = ifc.decompileFunction(f, 120, monitor);
        if (res == null || !res.decompileCompleted()) {
            println(String.format("FAIL %s %s : %s", f.getEntryPoint(), f.getName(),
                res == null ? "null" : res.getErrorMessage()));
            return;
        }
        String c = res.getDecompiledFunction().getC();
        String header = String.format(
            "// %s @ %s  （body %d bytes, %d params）\n",
            f.getName(), f.getEntryPoint(), f.getBody().getNumAddresses(),
            f.getParameterCount());
        String text = header + c;
        if (dir == null) {
            println(text);
            return;
        }
        String safe = f.getName().replaceAll("[^A-Za-z0-9_.-]", "_");
        File out = new File(dir, String.format("%s_%s.c", safe, f.getEntryPoint()));
        try (PrintWriter pw = new PrintWriter(out, "UTF-8")) {
            pw.print(text);
        }
        println("wrote " + out.getAbsolutePath());
    }
}
