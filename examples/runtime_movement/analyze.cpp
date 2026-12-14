// One labeled trial per input. No SDK, adapter, game or access to live processes.
#include <cstdint>
#include <algorithm>
#include <charconv>
#include <cmath>
#include <fstream>
#include <iostream>
#include <string>
#include <string_view>
#include <vector>

namespace {
using namespace std;

template<class T>
bool number(string_view text, T& out)
{
    const auto end = text.data() + text.size();
    const auto r = from_chars(text.data(), end, out);
    return r.ec == errc{} && r.ptr == end;
}

bool id(string_view text, uint64_t& out)
{
    return number(text, out) && out != 0;
}

struct Position {
    uint64_t segment{}, callback{}, ms{};
    double x{}, y{}, z{};
};

bool parse_position(string_view line, Position& p)
{
    string_view fields[5];
    for (auto& field : fields) {
        auto tab = line.find('\t');
        if (tab == string_view::npos) return false;
        field = line.substr(0, tab);
        line.remove_prefix(tab + 1);
    }
    return id(fields[0], p.segment) && id(fields[1], p.callback) && p.callback <= 1800 &&
           number(fields[2], p.ms) && number(fields[3], p.x) && isfinite(p.x) &&
           number(fields[4], p.y) && isfinite(p.y) && number(line, p.z) && isfinite(p.z);
}

int positions(istream& input, uint64_t start, uint64_t end)
{
    string line;
    auto read = [&] {
        if (!getline(input, line)) return false;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        return true;
    };
    if (!read() || line != "segment\tcallback\tuptime_ms\tx\ty\tz") {
        cerr << "Expected positions.tsv header\n";
        return 2;
    }

    vector<Position> trial;
    Position prev{};
    vector<uint64_t> intervals;
    size_t segments = 0;
    bool valid = true;
    size_t lineno = 1;
    while (read()) {
        ++lineno;
        Position p;
        if (!parse_position(line, p)) {
            cerr << "Invalid position line " << lineno << '\n';
            valid = false;
            continue;
        }
        if (p.callback <= prev.callback) {
            cerr << "Ambiguous callback order at line " << lineno << '\n';
            return 2;
        }
        if (!start) {
            if (p.callback > prev.callback + 1)
                cout << "missing=" << prev.callback + 1 << "-" << p.callback - 1 << '\n';
            if (p.segment != prev.segment) ++segments;
            else if (p.callback == prev.callback + 1 && p.ms > prev.ms && p.ms - prev.ms <= 250)
                intervals.push_back(p.ms - prev.ms);
            else valid = false;
            trial.push_back(p);
            prev = p;
            continue;
        }
        if (prev.callback) {
            auto warn = [&](const char* reason) {
                cerr << "Boundary at callback " << p.callback << ": " << reason << '\n';
                if (prev.callback >= start && p.callback <= end) valid = false;
            };
            if (p.segment != prev.segment) warn("segment change");
            if (p.callback != prev.callback + 1) warn("missing callback");
            if (p.ms <= prev.ms) warn("non-increasing uptime");
            else if (p.ms - prev.ms > 250) warn("uptime gap");
        }
        if (p.callback >= start && p.callback <= end) trial.push_back(p);
        prev = p;
    }
    if (input.bad()) { cerr << "TSV read failed\n"; return 2; }
    if (!start) {
        if (!valid || intervals.empty() || prev.ms < trial.front().ms) {
            cerr << "Need valid segments, elapsed time and a continuous pair\n";
            return 1;
        }
        sort(intervals.begin(), intervals.end());
        const auto n = intervals.size();
        cout << "rows=" << trial.size() << " last_callback=" << prev.callback
             << " segments=" << segments << " elapsed_ms=" << prev.ms - trial.front().ms
             << " median_ms=" << (intervals[(n-1)/2] + intervals[n/2]) / 2.0 << '\n';
        return 0;
    }
    if (!valid || trial.empty() || trial.front().callback != start || trial.back().callback != end) {
        cerr << "Need both marks in one continuous trial and a well-formed file\n";
        return 1;
    }

    const auto& a = trial.front();
    const auto& b = trial.back();
    const auto* peak = &a;
    double distance = 0, fastest = 0;
    uint64_t longest = 0;
    size_t repeats = 0;
    for (size_t i = 1; i < trial.size(); ++i) {
        const auto& u = trial[i - 1];
        const auto& v = trial[i];
        const auto dt = v.ms - u.ms;
        const double step = hypot(v.x - u.x, v.y - u.y, v.z - u.z);
        const double rate = step / (static_cast<double>(dt) / 1000);
        distance += step;
        if (!isfinite(rate) || !isfinite(distance)) {
            cerr << "Unrepresentable position difference\n";
            return 2;
        }
        fastest = max(fastest, rate);
        longest = max(longest, dt);
        if (!step) ++repeats;
        if (v.z > peak->z) peak = &v;
    }
    const double seconds = static_cast<double>(b.ms - a.ms) / 1000;
    if (repeats) cerr << "Repeated positions within trial\n";
    if (peak->z == a.z || peak->z == b.z) cerr << "Maximum at trial boundary\n";
    cout.precision(10);
    cout << "segment=" << a.segment << " seq=" << start << "-" << end
         << " clock=windows_uptime rows=" << trial.size() << " repeats=" << repeats
         << " elapsed_s=" << seconds << " max_dt_ms=" << longest
         << " dx=" << b.x-a.x << " dy=" << b.y-a.y << " dz=" << b.z-a.z
         << " sampled_rise=" << peak->z-a.z << " sampled_peak_s="
         << static_cast<double>(peak->ms-a.ms)/1000
         << " inferred_mean_speed=" << distance/seconds
         << " inferred_max_step_speed=" << fastest << '\n';
    return 0;
}

int usage()
{
    cerr << "movement --summary FILE|-\n"
            "movement --positions FILE|- --start CALLBACK --end CALLBACK\n";
    return 2;
}
} // namespace

int main(int argc, char** argv)
{
    if (argc == 2 && string_view(argv[1]) == "--help") { usage(); return 0; }
    if (argc != 3 && argc != 7) return usage();
    const bool summary = string_view(argv[1]) == "--summary";
    if (summary ? argc != 3 : string_view(argv[1]) != "--positions" || argc != 7)
        return usage();
    uint64_t start{}, end{};
    for (int i = 3; i < argc; i += 2) {
        const string_view flag = argv[i];
        auto* mark = flag == "--start" ? &start : flag == "--end" ? &end : nullptr;
        if (!mark || *mark || !id(argv[i + 1], *mark)) return usage();
    }
    if (!summary && (start >= end || end > 1800)) return usage();

    ifstream file;
    if (string_view(argv[2]) != "-") {
        file.open(argv[2]);
        if (!file) { cerr << "Cannot open TSV\n"; return 2; }
    }
    return positions(file.is_open() ? file : cin, start, end);
}
