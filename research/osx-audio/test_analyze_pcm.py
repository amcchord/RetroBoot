import importlib.util
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np

spec = importlib.util.spec_from_file_location("analyze_pcm", Path(__file__).with_name("analyze_pcm.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PCMAnalysis(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "synthetic.wav"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, data, channels=2, width=2):
        with wave.open(str(self.path), "wb") as stream:
            stream.setnchannels(channels)
            stream.setsampwidth(width)
            stream.setframerate(44100)
            stream.writeframes(data)

    def tone(self, seconds=1):
        time = np.arange(int(44100*seconds)) / 44100
        return (8000*np.column_stack([np.sin(2*np.pi*f*time) for f in [440, 880]])).astype("<i2")

    def test_natural_zero_crossings_are_measured_without_invented_gaps(self):
        self.write(self.tone().tobytes())
        segment = module.describe(self.path)["segments"][0]
        self.assertAlmostEqual(segment["active_s"], 1-1/44100)
        self.assertLessEqual(segment["max_quiet_s"], 1/44100)
        self.assertEqual(segment["quiet_runs_over_1ms"], [])
        np.testing.assert_allclose(segment["dominant_hz"], [440, 880], atol=.1)

    def test_inserted_silence_has_its_real_sample_duration(self):
        samples = self.tone()
        samples[20000:20441] = 0
        self.write(samples.tobytes())
        segment = module.describe(self.path)["segments"][0]
        self.assertAlmostEqual(segment["max_quiet_s"], .01)
        self.assertEqual(len(segment["quiet_runs_over_1ms"]), 1)

    def test_long_silent_separator_is_retained_in_whole_file_measurements(self):
        samples = np.vstack([self.tone(), np.zeros((44100, 2), dtype="<i2"), self.tone()])
        self.write(samples.tobytes())
        result = module.describe(self.path)
        self.assertEqual(len(result["segments"]), 2)
        self.assertAlmostEqual(result["all_channel_quiet_over_1ms"][0]["duration_s"], 1+1/44100)
        self.assertEqual(result["file_s"], 3)

    def test_silence_is_not_reported_as_an_active_play(self):
        self.write(np.zeros((44100, 2), dtype="<i2").tobytes())
        result = module.describe(self.path)
        self.assertEqual(result["segments"], [])
        self.assertEqual(result["all_channel_quiet_over_1ms"][0]["duration_s"], 1)

    def test_unsupported_format_fails_instead_of_reinterpreting_samples(self):
        self.write(bytes(200), channels=1)
        with self.assertRaises(ValueError):
            module.describe(self.path)


if __name__ == "__main__":
    unittest.main()
