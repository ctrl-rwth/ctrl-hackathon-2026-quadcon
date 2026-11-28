package quadcon.protocol.rules;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import quadcon.protocol.input.InputReader;
import quadcon.protocol.input.LadderInput;

/**
 * Runs the whole batch: read every file, assign IDs, inspect.
 * Every input file produces exactly one result, also if it is broken.
 */
public final class ProtocolRun {

    private final InputReader reader = new InputReader();
    private final Inspector inspector;
    private final Config config;

    public ProtocolRun(Config config) {
        this.config = config;
        this.inspector = new Inspector(config);
    }

    public List<LadderResult> run(List<Path> files) {
        List<Path> sorted = new ArrayList<>(files);
        sorted.sort(null); // deterministic numbering of UNIDENTIFIED-n

        List<LadderInput> inputs = new ArrayList<>();
        List<String> ids = new ArrayList<>();
        List<List<String>> idIssues = new ArrayList<>();
        int unidentified = 0;

        for (Path file : sorted) {
            LadderInput in = reader.read(file);
            Identity.Result id = Identity.resolve(in.label(), config);
            List<String> issues = new ArrayList<>(id.issues());
            String ladderId = id.id();
            if (ladderId == null) {
                unidentified++;
                ladderId = Identity.UNIDENTIFIED_PREFIX + unidentified;
                issues.add("keine eindeutige Leiter-ID lesbar, Zuordnung vor Ort prüfen (Datei "
                        + file.getFileName() + ")");
            }
            inputs.add(in);
            ids.add(ladderId);
            idIssues.add(issues);
        }

        // Same ID in several files: same ladder seen twice, or two ladders. Keep both, never merge.
        Map<String, Integer> count = new HashMap<>();
        for (String id : ids) {
            count.merge(id, 1, Integer::sum);
        }
        Map<String, Integer> seen = new HashMap<>();
        for (int i = 0; i < ids.size(); i++) {
            String id = ids.get(i);
            int n = count.get(id);
            if (n > 1) {
                int k = seen.merge(id, 1, Integer::sum);
                idIssues.get(i).add("Leiter-ID " + id + " kommt in " + n + " Dateien vor, bitte prüfen");
                if (k > 1) {
                    ids.set(i, id + "#" + k);
                }
            }
        }

        List<LadderResult> results = new ArrayList<>();
        for (int i = 0; i < inputs.size(); i++) {
            results.add(inspector.inspect(inputs.get(i), ids.get(i), idIssues.get(i)));
        }
        return results;
    }
}
