"""Synthetic black-box tests. Pass the path to the compiled movement executable."""
from pathlib import Path
import subprocess
import sys
import unittest

EXE = Path(sys.argv.pop(1)).resolve()


def run(log, *args, label="--positions", status=0):
    p = subprocess.run([EXE, label, "-", *map(str, args)], input=log,
                       text=True, capture_output=True, check=False)
    if p.returncode != status:
        raise AssertionError((p.returncode, p.stdout, p.stderr))
    return p.stdout


def spans(output):
    return [dict(field.split("=") for field in line.split())
            for line in output.splitlines() if line.startswith("segment=")]


HEADER = "segment\tcallback\tuptime_ms\tx\ty\tz\n"


def positions(rows, start=1, end=2, status=0):
    return spans(run(HEADER + rows, "--start", start, "--end", end,
                     label="--positions", status=status))


class Positions(unittest.TestCase):
    def test_marked_arc(self):
        for hz in (30, 60, 120):
            times = [round(i*1000/hz) for i in range(hz+1)]
            rows = "1\t1\t0\t0\t0\t99\n"
            for n, ms in enumerate(times, 2):
                t = ms/1000
                rows += f"1\t{n}\t{100+ms}\t{3*t}\t{-4*t}\t{7+4*t*(1-t)}\n"
            rows += f"1\t{hz+3}\t1200\t0\t0\t99\n"
            s, = positions(rows, 2, hz+2)
            for key, value in dict(dx=3, dy=-4, dz=0, sampled_rise=1,
                                   sampled_peak_s=.5, elapsed_s=1).items():
                self.assertAlmostEqual(float(s[key]), value)
            self.assertNotIn("takeoff_vz", s)
            self.assertNotIn("xy_retention", s)

    def test_summary(self):
        rows = "1\t1\t10\t0\t0\t0\n1\t2\t60\t0\t0\t1\n2\t4\t360\t0\t0\t0\n2\t5\t400\t0\t0\t0\n"
        self.assertEqual(run(HEADER + rows, label="--summary"),
                         "missing=3-3\nrows=4 last_callback=5 segments=2 elapsed_ms=390 median_ms=45\n")

    def test_jitter(self):
        rows = ("1\t1\t0\t0\t0\t0\n1\t2\t100\t.3\t.4\t0\n"
                "1\t3\t150\t.3\t.4\t0\n1\t4\t400\t.3\t.4\t-1\n")
        s, = positions(rows, end=4)
        self.assertEqual(s["repeats"], "1")
        self.assertEqual(float(s["inferred_mean_speed"]), 3.75)
        self.assertEqual(float(s["inferred_max_step_speed"]), 5)

    def test_boundaries(self):
        first = "1\t1\t100\t0\t0\t0\n"
        for prefix in ("2\t2\t110", "1\t2\t100", "1\t2\t99", "1\t2\t351"):
            self.assertFalse(positions(first + prefix + "\t0\t0\t1\n", status=1))
        self.assertFalse(positions(first+"1\t3\t110\t0\t0\t1\n", end=3, status=1))
        self.assertFalse(positions(first*2, status=2))
        self.assertFalse(positions(first, status=1))
        for bad in ("broken\n", "1\t2\t110\t0\t0\tNaN\n", "1 2 110 0 0 1\n",
                    "1\t2\t110\t0\t0\t1\t2\n", "1\t2\t110\t0\t\t1\n"):
            self.assertFalse(positions(first+bad+"1\t2\t120\t0\t0\t1\n", status=1))
        self.assertFalse(positions("", status=1))
        run("", "--start", 1, "--end", 2, label="--positions", status=2)
        run(HEADER, "--takeoff", 1, label="--positions", status=2)
        run(HEADER, label="--positions", status=2)
        positions(first, 2, 1, status=2)


if __name__ == "__main__":
    unittest.main()
