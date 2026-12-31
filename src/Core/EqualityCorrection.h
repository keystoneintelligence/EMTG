// One linearized feasibility step for a small set of exact equalities.
// The caller must evaluate the proposed physical point against the full mission.
#pragma once

#include "problem.h"
#include <algorithm>
#include <cmath>
#include <numeric>
#include <optional>
#include <vector>

namespace EMTG
{
    inline std::optional<std::vector<doubleType>> equality_correction(
        const problem& mission, const std::vector<doubleType>& x,
        const std::vector<doubleType>& f, const std::vector<double>& g)
    {
        // Bound both the dense workspace and the size of a step in solver coordinates.
        constexpr size_t maxRows = 32;
        constexpr double radius = 1.0e-6;
        const auto n = x.size();
        if (!n || n > 4096 || n != mission.X_scale_factors.size()
            || n != mission.Xlowerbounds.size() || n != mission.Xupperbounds.size()
            || f.size() != mission.Flowerbounds.size() || f.size() != mission.Fupperbounds.size())
            return std::nullopt;

        std::vector<bool> frozen(n);
        for (size_t j = 0; j < n; ++j)
        {
            const double scale = mission.X_scale_factors[j];
            const double value = x[j] _GETVALUE;
            const double slack = std::min(value - mission.Xlowerbounds[j], mission.Xupperbounds[j] - value);
            if (!std::isfinite(scale) || scale <= 0 || slack < 0)
                return std::nullopt;
            frozen[j] = slack <= radius * scale;
        }

        std::vector<size_t> rows;
        std::vector<size_t> index(f.size(), maxRows);
        std::vector<bool> active(f.size());
        for (size_t i = 1; i < f.size(); ++i)
        {
            const double lower = mission.Flowerbounds[i], upper = mission.Fupperbounds[i];
            if (lower == upper)
            {
                if (rows.size() == maxRows)
                    return std::nullopt;
                index[i] = rows.size();
                rows.push_back(i);
            }
            else
            {
                const double value = f[i] _GETVALUE;
                const double slack = std::min(value - lower, upper - value);
                if (slack < 0)
                    return std::nullopt;
                active[i] = slack <= radius;
            }
        }
        if (rows.empty())
            return std::nullopt;

        // A and G already differentiate with respect to scaled variables.
        // Hold every column touching a nearly active inequality fixed.
        std::vector<std::vector<double>> jac(rows.size(), std::vector<double>(n));
        auto assemble = [&](const auto& values, const auto& row, const auto& col)
        {
            if (values.size() != row.size() || values.size() != col.size())
                return false;
            for (size_t k = 0; k < values.size(); ++k)
            {
                if (row[k] >= index.size() || col[k] >= n || !std::isfinite(values[k]))
                    return false;
                if (active[row[k]])
                    frozen[col[k]] = true;
                if (index[row[k]] != maxRows)
                    jac[index[row[k]]][col[k]] += values[k];
            }
            return true;
        };
        if (!assemble(mission.A, mission.iAfun, mission.jAvar)
            || !assemble(g, mission.iGfun, mission.jGvar))
            return std::nullopt;

        // Modified Gram-Schmidt on J transpose. Satisfy each linearized row
        // in the null space of the preceding ones, without forming J J^T.
        auto dot = [](const auto& a, const auto& b)
        {
            return std::inner_product(a.begin(), a.end(), b.begin(), 0.0);
        };
        std::vector<double> step(n);
        for (size_t i = 0; i < rows.size(); ++i)
        {
            auto& row = jac[i];
            for (size_t j = 0; j < n; ++j)
                if (frozen[j]) row[j] = 0;
            const double residual = mission.Flowerbounds[rows[i]] - (f[rows[i]] _GETVALUE) - dot(row, step);
            const double original = dot(row, row);
            if (original == 0 && residual == 0)
                continue;
            for (size_t k = 0; k < i; ++k)
            {
                const double projection = dot(row, jac[k]);
                for (size_t j = 0; j < n; ++j)
                    row[j] -= projection * jac[k][j];
            }
            const double norm = std::sqrt(dot(row, row));
            if (!std::isfinite(norm) || norm <= 1.0e-10 * std::sqrt(original))
                return std::nullopt;
            for (size_t j = 0; j < n; ++j)
            {
                row[j] /= norm;
                step[j] += (residual / norm) * row[j];
            }
        }

        auto trial = x;
        for (size_t j = 0; j < n; ++j)
        {
            if (!std::isfinite(step[j]) || std::abs(step[j]) > radius)
                return std::nullopt;
            trial[j] += step[j] * mission.X_scale_factors[j];
            if (!std::isfinite(trial[j] _GETVALUE))
                return std::nullopt;
        }
        return trial;
    }
}
