// Bounded phase-duration sampling for direct Optimize. The sampler works in
// days like scripts/flight_time_starts.py. Native inputs and outputs use seconds.
#pragma once

#include <algorithm>
#include <cmath>
#include <set>
#include <sstream>
#include <utility>
#include <stdexcept>
#include <string>
#include <vector>

namespace EMTG
{
    constexpr int XF_PRECISION = 13;

    class FlightTimeStarts
    {
        struct Phase
        {
            size_t index;
            double lower;
            double upper;
            double lowerSeconds;
            double upperSeconds;
        };

        std::vector<Phase> phases;
        std::vector<size_t> freePhases;
        std::set<std::vector<double>> seen;
        size_t count;
        double total;
        bool preserveTotal = false;
        double minimum = 0.0;
        double maximum = 0.0;

        static bool ends_with(const std::string& name, const std::string& suffix)
        {
            return name.size() >= suffix.size()
                && name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0;
        }

        // The standalone driver samples the box published in XFfile.csv.
        // Use its decimal precision only for sampling. A sub-microsecond
        // difference in a start can lead to a different local optimum.
        static double published_days(double seconds)
        {
            std::stringstream value;
            value.precision(XF_PRECISION);
            value << seconds;
            double rounded = seconds;
            value >> rounded;
            return rounded / 86400.0;
        }

        bool distinct(const std::vector<double>& x)
        {
            // Match the driver's ten decimal day places for duplicate detection.
            std::vector<double> key;
            for (const auto& p : phases)
                key.push_back(std::round(x[p.index] / 86400.0 * 1e10));
            return seen.insert(std::move(key)).second;
        }

    public:
        FlightTimeStarts(const std::vector<std::string>& descriptions,
                         const std::vector<double>& lower,
                         const std::vector<double>& upper,
                         const std::vector<double>& original,
                         size_t additional, double totalDays)
            : count(additional), total(totalDays)
        {
            if (!count)
                return;
            long double originalSum = 0.0;
            for (size_t i = 0; i < descriptions.size(); ++i)
            {
                if (!ends_with(descriptions[i], ": phase flight time"))
                    continue;
                if (!std::isfinite(original.at(i)) || !std::isfinite(lower.at(i))
                    || !std::isfinite(upper.at(i)) || lower[i] > upper[i])
                    throw std::invalid_argument("Invalid phase duration or bounds for " + descriptions[i]);
                const auto lo = published_days(lower[i]);
                const auto hi = published_days(upper[i]);
                if (hi > lo)
                    freePhases.push_back(phases.size());
                phases.push_back({i, lo, hi, lower[i], upper[i]});
                originalSum += original[i] / 86400.0;
                minimum += lo;
                maximum += hi;
            }
            if (phases.empty())
                throw std::invalid_argument("Flight-time diversification requires phase flight time variables.");
            preserveTotal = total > 0 || freePhases.size() > 1;
            if (preserveTotal && !total)
                total = static_cast<double>(originalSum);
            if (preserveTotal && (total < minimum || total > maximum))
                throw std::invalid_argument("Requested phase total is outside the combined phase bounds.");
            distinct(original);
        }

        size_t samples() const
        {
            if (freePhases.empty())
                return 0;
            if (preserveTotal && (freePhases.size() == 1 || total == minimum || total == maximum))
                return 1;
            return count;
        }

        // sample is one-based. Always begin with a fresh copy of the original
        // vector, leaving launch epoch, waits, controls and all other values alone.
        bool generate(size_t sample, std::vector<double>& x)
        {
            const size_t n = freePhases.size();
            if (!n || !sample || sample > count)
                return false;
            double remaining = total - minimum;
            double capacity = 0;
            for (const auto& phase : phases)
                capacity += phase.upper - phase.lower;
            const size_t shift = n > 2 ? (sample - 1) % n : 0;
            for (const auto& p : phases)
                x[p.index] = p.lowerSeconds;
            for (size_t j = 0; j < n; ++j)
            {
                const auto& p = phases[freePhases[(shift + j) % n]];
                const double width = p.upper - p.lower;
                capacity -= width;
                double fraction = static_cast<double>(sample) / (count + 1.0);
                if (j)
                    fraction = std::fmod(fraction + j * (std::sqrt(5.0) - 1.0) / 2.0, 1.0);

                // Reserve enough capacity for every unassigned free phase.
                double delta = fraction * width;
                if (preserveTotal)
                {
                    const double low = std::max(0.0, remaining - std::max(0.0, capacity));
                    const double high = std::min(width, remaining);
                    delta = j + 1 == n ? remaining : low + fraction * (high - low);
                    remaining -= delta;
                }
                x[p.index] = std::clamp((p.lower + delta) * 86400.0, p.lowerSeconds, p.upperSeconds);
            }
            return distinct(x);
        }

        static bool timing_row(const std::string& name)
        {
            return ends_with(name, "Mission flight time bounds")
                || ends_with(name, "journey flight time bounds")
                || ends_with(name, "journey arrival date bounds")
                || ends_with(name, "journey departure date bounds");
        }
    };
}
