#pragma once

#include "missionoptions.h"
#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <optional>
#include <sstream>
#include <string>
#include <vector>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <unistd.h>
#endif

namespace EMTG::runtime
{
    inline double spline_end_seconds(const missionoptions& options)
    {
        // Epoch limits are MJD. The parser already converted launch, wait and flight times to seconds.
        const double end = options.latestPossibleEpoch * 86400.0;
        if (!options.SplineEphem_truncate_ephemeris_at_maximum_mission_epoch || options.Journeys.empty())
            return end;
        return std::max(end, options.launch_window_open_date + options.Journeys.front().wait_time_bounds[1]
                            + options.total_flight_time_bounds[1]);
    }

    inline std::filesystem::path executable_directory(char* argv0)
    {
#ifdef _WIN32
        std::vector<char> buffer(32768, '\0');
        const DWORD length = GetModuleFileNameA(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
        if (length > 0 && length < buffer.size())
            return std::filesystem::path(std::string(buffer.data(), length)).parent_path();
#else
        std::vector<char> buffer(4096, '\0');
        const ssize_t length = readlink("/proc/self/exe", buffer.data(), buffer.size() - 1);
        if (length > 0)
            return std::filesystem::path(std::string(buffer.data(), static_cast<std::size_t>(length))).parent_path();
#endif
        return std::filesystem::absolute(argv0).parent_path();
    }

    inline bool is_data_root(const std::filesystem::path& root)
    {
        return std::filesystem::is_directory(root / "Universe")
            && std::filesystem::is_directory(root / "HardwareModels");
    }

    inline std::optional<std::filesystem::path> discover_data_root(
        const std::optional<std::filesystem::path>& dataDirectory,
        const std::filesystem::path& executableDirectory)
    {
        if (dataDirectory)
        {
            const auto candidate = std::filesystem::absolute(*dataDirectory);
            if (is_data_root(candidate))
                return candidate;
            return std::nullopt;
        }

        std::vector<std::filesystem::path> candidates;
        if (const char* environmentRoot = std::getenv("EMTG_DATA_DIR"))
            candidates.emplace_back(environmentRoot);
        candidates.push_back(executableDirectory / "data");
        candidates.push_back(executableDirectory / ".." / "share" / "emtg");
        candidates.push_back(executableDirectory / "..");
        candidates.push_back(std::filesystem::current_path());
#ifdef _WIN32
        candidates.emplace_back("C:/emtg");
#endif

        for (const auto& candidate : candidates)
        {
            std::error_code error;
            const auto normalized = std::filesystem::weakly_canonical(candidate, error);
            if (!error && is_data_root(normalized))
                return normalized;
        }
        return std::nullopt;
    }

    inline bool options_file_sets(const std::string& filename, const std::string& key)
    {
        std::ifstream stream(filename);
        std::string line;
        while (std::getline(stream, line))
        {
            std::istringstream tokens(line);
            std::string first;
            tokens >> first;
            if (!first.empty() && first.front() != '#' && first == key)
                return true;
        }
        return false;
    }
}
