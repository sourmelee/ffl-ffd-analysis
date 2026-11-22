import bridge.midi.MidiBridgeExporter;
import container.MldFile;
import container.MldParser;
import container.TrackChunk;
import event.TrackDecodeResult;
import event.TrackDecoder;
import normalize.MdNormalizer;
import timeline.PlaybackTimeline;
import timeline.TimelineCompiler;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/** Run the player's decoder and exporter in one JVM, without opening audio devices. */
class MldMidiBatch {
    public static void main(String[] args) throws Exception {
        List<String> inputs = Files.readAllLines(Path.of(args[0]));
        Path scratch = Path.of(args[1]);
        MldParser parser = new MldParser();
        TrackDecoder decoder = new TrackDecoder();
        MdNormalizer normalizer = new MdNormalizer();
        TimelineCompiler compiler = new TimelineCompiler();
        MidiBridgeExporter exporter = new MidiBridgeExporter();

        for (int index = 0; index < inputs.size(); index++) {
            Path input = Path.of(inputs.get(index));
            try {
                MldFile file = parser.parse(input);
                List<TrackDecodeResult> tracks = new ArrayList<>();
                for (TrackChunk track : file.tracks) {
                    tracks.add(decoder.decode(file, track));
                }
                PlaybackTimeline timeline = compiler.compile(file, tracks, normalizer.normalize(tracks));
                Path staging = Files.createDirectory(scratch.resolve(Integer.toString(index)));
                MidiBridgeExporter.BridgeArtifacts artifacts = exporter.export(timeline, input, staging);
                // The exporter's primary file can contain only the intro of a looped melody.
                Path midi = artifacts.loopMidiPath != null ? artifacts.fullMidiPath : artifacts.primaryMidiPath;
                if (midi == null) {
                    throw new IllegalArgumentException("The decoder found no MIDI-exportable events");
                }
                String name = input.getFileName().toString();
                Files.move(midi, input.resolveSibling(name.substring(0, name.length() - 4) + ".mid"));
            } catch (Exception error) {
                System.out.println(index + "\t" + error.toString().replace('\n', ' ').replace('\r', ' '));
            }
        }
    }
}
