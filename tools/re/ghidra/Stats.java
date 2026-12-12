// Print basic coverage numbers for the current program: how many functions
// the analyzer recovered, how many bytes they cover, how much is still
// undefined.  Useful to judge whether a decompilation run is meaningful.
//
// Usage:  Stats.java
//
// @category lumix
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.AddressSetView;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;

public class Stats extends GhidraScript {

    @Override
    public void run() throws Exception {
        long funcs = 0;
        long bodyBytes = 0;
        long minA = Long.MAX_VALUE, maxA = 0;
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
        while (it.hasNext()) {
            Function f = it.next();
            funcs++;
            long n = f.getBody().getNumAddresses();
            bodyBytes += n;
            long a = f.getEntryPoint().getOffset();
            if (a < minA) minA = a;
            if (a > maxA) maxA = a;
        }
        AddressSetView initialized = currentProgram.getMemory().getLoadedAndInitializedAddressSet();
        long memBytes = initialized.getNumAddresses();
        println(String.format("program   : %s", currentProgram.getName()));
        println(String.format("memory    : %d bytes loaded, range %s .. %s",
            memBytes, initialized.getMinAddress(), initialized.getMaxAddress()));
        println(String.format("functions : %d  (entry range %x .. %x)", funcs, minA, maxA));
        println(String.format("func bytes: %d  (%.1f%% of loaded memory)",
            bodyBytes, 100.0 * bodyBytes / memBytes));
        println(String.format("instructions: %d", currentProgram.getListing().getNumInstructions()));
    }
}
