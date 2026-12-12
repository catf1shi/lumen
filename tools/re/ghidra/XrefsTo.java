// Print every reference to one or more addresses: who points here and from
// which function.  This is the "who reads this table / who calls this
// function" query that drives most of the firmware RE.
//
// Usage:
//   XrefsTo.java <addr> [addr ...]
//
// For each hit it prints:  target <- from  [type]  in <function>  : <insn>
//
// @category lumix
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.ReferenceIterator;

public class XrefsTo extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 1) {
            println("usage: XrefsTo.java <addr> [addr ...]");
            return;
        }
        for (String a : args) {
            Address target = toAddr(Long.decode(a));
            println(String.format("== xrefs to %s ==", target));
            ReferenceIterator it = currentProgram.getReferenceManager().getReferencesTo(target);
            int n = 0;
            while (it.hasNext()) {
                Reference r = it.next();
                Address from = r.getFromAddress();
                Function f = getFunctionContaining(from);
                String fname = f == null ? "<no function>" : f.getName() + "@" + f.getEntryPoint();
                Instruction insn = currentProgram.getListing().getInstructionAt(from);
                String text = insn == null ? "" : insn.toString();
                println(String.format("  %s <- %s [%s] in %s : %s",
                    target, from, r.getReferenceType(), fname, text));
                n++;
            }
            println(String.format("  (%d refs)", n));
        }
    }
}
